"""志願兵團：和玩家同一梯加入調查兵團的志願兵。

data/recruits.json 有六位預設志願兵，玩家選了其中一位，其他五位就是「同梯」，
開局時自動變成營地裡的 NPC。他們各自注意到一件小事（data/volunteers.json 的公開線索池），
熟起來就會告訴玩家；他們不知道案件真相、不會是犯人，也不列入結局的平均好感度。
"""
from __future__ import annotations

import json

from .player import CLASSES, ORIGINS, PERSONALITIES, PRONOUNS, sanitize

CONFIG_PATH = "data/volunteers.json"


class VolunteerError(ValueError):
    """角色資料有問題，訊息可以直接顯示給玩家看。"""


def load_config(path: str = CONFIG_PATH) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def clean(data: dict) -> dict:
    """會放進 prompt 的角色資料：一律過濾，選項類欄位必須是遊戲裡的選項。"""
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


def classmates(player: dict, recruits: list[dict]) -> list[dict]:
    """玩家沒選的其他預設志願兵（依 data/recruits.json 的順序）。"""
    return [r for r in recruits if r["id"] != player.get("recruit")]


def volunteer_id(r: dict) -> str:
    return "vol_" + r["id"]


def build_cards(recruits: list[dict], player: dict, locations: dict, config: dict | None = None) -> list[dict]:
    """把同梯志願兵轉成角色卡。每個人在哪裡、知道哪條公開線索寫在 data/volunteers.json 的 assign，
    不管玩家選誰都一樣；沒寫到的人依序輪流分配。"""
    config = config or load_config()
    spots = [s for s in config["spots"] if s in locations] or list(locations)
    pool = {c["id"]: c for c in config["clue_pool"]}
    cards = []
    for i, r in enumerate(recruits):
        v = clean(r)
        plan = config.get("assign", {}).get(r["id"], {})
        loc = plan.get("spot") if plan.get("spot") in locations else spots[i % len(spots)]
        clue = pool.get(plan.get("clue")) or config["clue_pool"][i % len(config["clue_pool"])]
        loc_name = locations[loc]["name"]
        preset = config["personality_presets"][v["personality"]]
        affinity = config["base_affinity"] + (config["same_origin_bonus"] if v["origin"] == player.get("origin") else 0)
        full = sanitize(r.get("full_name", ""), 20) or v["name"]
        cards.append({
            "id": volunteer_id(r),
            "volunteer": True,
            "recruit": r["id"],
            "name": v["name"],
            "full_name": full,
            "faction": "志願兵",
            "rank": f"{v['class']}兵",
            "identity": (f"調查兵團志願兵（{v['pronoun']}），出身{v['origin']}，兵科{v['class']}。"
                         f"和{player['name']}同一梯加入調查兵團。加入兵團的理由：{v['reason']}。"
                         + (f"經歷：{sanitize(r.get('background', ''), 120)}" if r.get("background") else "")),
            "location": loc,
            "personality": preset["personality"] + ([sanitize(r["trait"], 60)] if r.get("trait") else []),
            "speech_style": preset["speech_style"],
            "knows": [
                f"你今晚 19:00 到 21:00 在{loc_name}附近值勤，沒有參加作戰會議",
                "你聽說脊髓液被偷了，很擔心明天的出擊",
                f"{player['name']}是和你同一梯的志願兵，你願意幫忙",
            ],
            "does_not_know": [
                "你不知道犯人是誰，也不知道脊髓液被藏在哪裡",
                "你不知道其他人此刻在哪裡、在做什麼",
            ],
            "clues": [{"id": clue["id"], "text": clue["text"], "requires_affinity": config["clue_affinity"]}],
            "extra_rules": ["你是原創的志願兵，不是原作人物，不要自稱和其他角色有特殊的過去。"],
            "topics": list(config.get("topics", [])),
            "base_affinity": affinity,
        })
    return cards


def people_entry(card: dict) -> tuple[str, str]:
    """給其他角色看的營地名單項目。"""
    return card["full_name"], card["identity"].split("。")[0]
