"""志願兵團：把好友建立的角色匯入成 NPC。

好友在自己的遊戲裡建立角色後匯出「角色檔」或「分享碼」，你匯入後他就會出現在你的營地裡，
可以和他談話，他也會知道一條由程式指派的公開線索（不涉及案件真相，也不會是犯人）。

指令：
  python -m src.volunteers export [檔名]     把自己的角色匯出成角色檔與分享碼
  python -m src.volunteers import <檔案或分享碼>
  python -m src.volunteers list
  python -m src.volunteers remove <名字>
"""
from __future__ import annotations

import base64
import json
import os
import re
import sys
import time

from .player import CLASSES, ORIGINS, PERSONALITIES, PRONOUNS, SAVE_PATH, load_saved_player, sanitize

FORMAT = "before-the-sortie/volunteer"
CODE_PREFIX = "SORTIE-"
VOLUNTEER_DIR = "saves/volunteers"
CONFIG_PATH = "data/volunteers.json"
FIELDS = ("name", "pronoun", "appearance", "origin", "class", "personality", "reason")


class VolunteerError(ValueError):
    """匯入的角色檔有問題，訊息可以直接顯示給玩家看。"""


def load_config(path: str = CONFIG_PATH) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


# ---------- 匯出 ----------

def export_data(player: dict) -> dict:
    return {"format": FORMAT, "version": 1, **{k: player.get(k, "") for k in FIELDS}}


def export_code(player: dict) -> str:
    raw = json.dumps(export_data(player), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return CODE_PREFIX + base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


# ---------- 匯入 ----------

def parse(text: str) -> dict:
    """接受分享碼或角色檔（JSON）文字，回傳檢查、清理過的角色資料。"""
    text = (text or "").strip()
    if not text:
        raise VolunteerError("沒有收到任何內容。")
    if len(text) > 5000:
        raise VolunteerError("內容太長，這不像是角色檔。")
    if text.startswith(CODE_PREFIX):
        body = re.sub(r"\s+", "", text[len(CODE_PREFIX):])
        try:
            text = base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)).decode("utf-8")
        except Exception:
            raise VolunteerError("分享碼不完整，請確認有整串複製。") from None
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        raise VolunteerError("看不懂這個內容：請貼上 SORTIE- 開頭的分享碼，或角色檔的內容。") from None
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise VolunteerError("這不是《出擊前夜》的角色檔。")
    return clean(data)


def clean(data: dict) -> dict:
    """好友填的內容會被放進 prompt：一律過濾，選項類欄位必須是遊戲裡的選項。"""
    def text(key, limit):
        value = data.get(key, "")
        return sanitize(value, limit) if isinstance(value, str) else ""

    v = {"name": text("name", 10), "pronoun": text("pronoun", 2), "appearance": text("appearance", 80),
         "origin": text("origin", 10), "class": text("class", 4), "personality": text("personality", 4),
         "reason": text("reason", 30) or "想守護重要的人"}
    if not v["name"]:
        raise VolunteerError("角色沒有名字。")
    for key, options in (("pronoun", PRONOUNS), ("origin", ORIGINS), ("class", list(CLASSES)),
                         ("personality", PERSONALITIES)):
        if v[key] not in options:
            raise VolunteerError(f"角色的「{key}」不是遊戲裡的選項：{v[key] or '（空白）'}")
    return v


# ---------- 存檔 ----------

def load_volunteers(folder: str = VOLUNTEER_DIR) -> list[dict]:
    """依匯入順序讀出所有志願兵。壞掉的檔案略過，不讓遊戲開不起來。"""
    if not os.path.isdir(folder):
        return []
    result = []
    for name in sorted(os.listdir(folder)):
        if not name.endswith(".json"):
            continue
        try:
            with open(os.path.join(folder, name), encoding="utf-8") as f:
                raw = json.load(f)
            result.append(clean(raw) | {"file": name})
        except (OSError, ValueError):
            continue
    return result


def add_volunteer(data: dict, player: dict | None = None, world: dict | None = None,
                  folder: str = VOLUNTEER_DIR, config: dict | None = None) -> dict:
    """存下一位志願兵，回傳存好的資料。名字重複或人數已滿會丟出 VolunteerError。"""
    config = config or load_config()
    existing = load_volunteers(folder)
    if len(existing) >= config["max_volunteers"]:
        raise VolunteerError(f"志願兵團最多 {config['max_volunteers']} 人，請先移除一位。")
    taken = {v["name"] for v in existing}
    if player:
        taken.add(player.get("name", ""))
    if world:
        for full in world.get("people", {}):
            taken.update({full, full.split("·")[0]})
    if data["name"] in taken:
        raise VolunteerError(f"營地裡已經有叫「{data['name']}」的人了。")
    os.makedirs(folder, exist_ok=True)
    stamp = int(time.time() * 1000)       # 檔名依時間排序 = 匯入順序；同一毫秒就往後找空號
    while os.path.exists(os.path.join(folder, f"{stamp}.json")):
        stamp += 1
    filename = f"{stamp}.json"
    with open(os.path.join(folder, filename), "w", encoding="utf-8") as f:
        json.dump(export_data(data), f, ensure_ascii=False, indent=2)
    return data | {"file": filename}


def remove_volunteer(file: str, folder: str = VOLUNTEER_DIR) -> bool:
    path = os.path.join(folder, os.path.basename(file))
    if os.path.exists(path):
        os.remove(path)
        return True
    return False


# ---------- 變成 NPC ----------

def volunteer_id(v: dict) -> str:
    return "vol_" + os.path.splitext(v.get("file") or v["name"])[0]


def build_cards(volunteers: list[dict], player: dict, locations: dict, config: dict | None = None) -> list[dict]:
    """把志願兵轉成角色卡。地點與線索依匯入順序輪流分配，同一組好友每次開局都一樣。"""
    config = config or load_config()
    spots = [s for s in config["spots"] if s in locations] or list(locations)
    cards = []
    for i, v in enumerate(volunteers):
        loc = spots[i % len(spots)]
        loc_name = locations[loc]["name"]
        preset = config["personality_presets"][v["personality"]]
        clue = config["clue_pool"][i % len(config["clue_pool"])]
        affinity = config["base_affinity"] + (config["same_origin_bonus"] if v["origin"] == player.get("origin") else 0)
        cards.append({
            "id": volunteer_id(v),
            "volunteer": True,
            "name": v["name"],
            "full_name": v["name"],
            "identity": (f"調查兵團志願兵（{v['pronoun']}），出身{v['origin']}，兵科{v['class']}。"
                         f"和{player['name']}是一起加入兵團的好友。加入兵團的理由：{v['reason']}。"
                         + (f"外表：{v['appearance']}。" if v["appearance"] else "")),
            "location": loc,
            "personality": preset["personality"],
            "speech_style": preset["speech_style"],
            "knows": [
                f"你今晚 19:00 到 21:00 在{loc_name}附近值勤，沒有參加作戰會議",
                "你聽說脊髓液被偷了，很擔心明天的出擊",
                f"{player['name']}是你的好友，你願意幫{player['name']}",
            ],
            "does_not_know": [
                "你不知道犯人是誰，也不知道脊髓液被藏在哪裡",
                "你不知道其他人此刻在哪裡、在做什麼",
            ],
            "clues": [{"id": clue["id"], "text": clue["text"], "requires_affinity": config["clue_affinity"]}],
            "extra_rules": ["你是玩家好友建立的原創志願兵，不是原作人物，不要自稱和其他角色有特殊的過去。"],
            "base_affinity": affinity,
        })
    return cards


def people_entry(card: dict) -> tuple[str, str]:
    """給其他角色看的營地名單項目。"""
    return card["name"], card["identity"].split("。")[0]


# ---------- 指令 ----------

def _cli(argv: list[str]):
    cmd = argv[0] if argv else "list"
    if cmd == "export":
        player = load_saved_player()
        if not player:
            print(f"還沒有角色存檔（{SAVE_PATH}）。請先執行 python -m src.main 建立角色。")
            return
        path = argv[1] if len(argv) > 1 else f"{player['name']}_角色檔.json"
        with open(path, "w", encoding="utf-8") as f:
            json.dump(export_data(player), f, ensure_ascii=False, indent=2)
        print(f"✅ 已匯出角色檔：{path}\n\n也可以直接把這串分享碼傳給好友：\n{export_code(player)}")
    elif cmd == "import" and len(argv) > 1:
        arg = argv[1]
        text = open(arg, encoding="utf-8").read() if os.path.exists(arg) else arg
        try:
            v = add_volunteer(parse(text), load_saved_player(), _load_world())
        except VolunteerError as e:
            print(f"❌ {e}")
            return
        print(f"✅ {v['name']} 加入了志願兵團！下次開局就會出現在營地裡。")
    elif cmd == "remove" and len(argv) > 1:
        for v in load_volunteers():
            if v["name"] == argv[1]:
                remove_volunteer(v["file"])
                print(f"已移除 {v['name']}。")
                return
        print(f"找不到叫「{argv[1]}」的志願兵。")
    else:
        vols = load_volunteers()
        print("志願兵團：" + ("（還沒有人）" if not vols else ""))
        for v in vols:
            print(f"  {v['name']}（{v['pronoun']}）｜{v['origin']}｜{v['class']}｜{v['personality']}")


def _load_world() -> dict:
    with open("data/world.json", encoding="utf-8") as f:
        return json.load(f)


if __name__ == "__main__":
    _cli(sys.argv[1:])
