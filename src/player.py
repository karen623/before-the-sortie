"""玩家角色建立：選項、輸入檢查、存檔。"""
from __future__ import annotations

import json
import os
import re

ORIGINS = ["帕拉迪島", "馬萊", "希茲尼"]
CLASSES = {
    "偵查": "多一次行動機會",
    "醫療": "調查醫療帳篷時，能直接看出顏料是馬萊軍用油漆",
    "技術": "能直接檢查補給船貨艙",
    "交涉": "每次對話的好感度上升量 +50%",
}
PERSONALITIES = ["冷靜", "熱血", "溫柔", "毒舌"]
PRONOUNS = ["他", "她", "祂"]
SAVE_PATH = os.getenv("PLAYER_SAVE", "saves/player.json")   # 測試時可以換成別的檔案，不蓋掉真正的存檔
RECRUITS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "recruits.json")


def load_recruits(path: str = RECRUITS_PATH) -> list[dict]:
    """首頁可以選的預設志願兵（data/recruits.json）。檔案不在也能玩，只是沒有預設角色。"""
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return json.load(f).get("recruits", [])


def recruit_fields(recruit: dict) -> dict:
    """預設志願兵轉成玩家角色檔的欄位（之後一樣要經過檢查）。"""
    return {k: recruit[k] for k in ("name", "pronoun", "appearance", "origin", "class", "personality", "reason")}


def player_from_recruit(recruit_id, personality=None, recruits: list[dict] | None = None) -> dict | None:
    """玩家只能從預設志願兵裡選，唯一能改的是性格（說話語氣）。編號不對就回傳 None。"""
    recruits = load_recruits() if recruits is None else recruits
    r = next((x for x in recruits if isinstance(recruit_id, str) and x["id"] == recruit_id), None)
    if not r:
        return None
    player = recruit_fields(r) | {"recruit": r["id"]}
    if personality in PERSONALITIES:
        player["personality"] = personality
    return player


def normalize_saved(saved: dict | None, recruits: list[dict] | None = None) -> dict | None:
    """讀存檔時以 recruits.json 為準重新整理（外觀等設定更新後也會跟上），只保留玩家選的性格。
    不是預設志願兵的舊存檔（以前的自訂角色）視為沒有角色，回到首頁重新選。"""
    if not isinstance(saved, dict):
        return None
    return player_from_recruit(saved.get("recruit"), saved.get("personality"), recruits)


def sanitize(text: str, limit: int) -> str:
    """玩家自填內容會被放進 prompt：限制長度，並去掉可能用來改寫 prompt 結構的符號。"""
    text = re.sub(r"[\r\n\t]+", " ", text)
    text = re.sub(r"[{}<>【】〔〕\[\]#`]", "", text)
    return text.strip()[:limit]


def choose(title: str, options: list[str], default: int = 0) -> str:
    print(f"\n{title}")
    for i, opt in enumerate(options, 1):
        print(f"  {i}. {opt}")
    raw = input(f"請輸入編號（直接按 Enter = {options[default]}）> ").strip()
    if raw.isdigit() and 1 <= int(raw) <= len(options):
        return options[int(raw) - 1]
    return options[default]


def create_player() -> dict:
    """從預設志願兵裡選一位，最多改性格。"""
    print("\n=== 選擇你的志願兵 ===")
    recruits = load_recruits()
    labels = [f"{r['full_name']}（{r['origin']}／{r['class']}／{r['personality']}）：{r['background']}" for r in recruits]
    r = recruits[labels.index(choose("選一位志願兵", labels))]
    print(f"兵科能力：{CLASSES[r['class']]}")
    personality = choose("性格（決定你說話的語氣）", PERSONALITIES, PERSONALITIES.index(r["personality"]))
    return player_from_recruit(r["id"], personality, recruits)


def save_player(player: dict, path: str = SAVE_PATH):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(player, f, ensure_ascii=False, indent=2)


def load_saved_player(path: str = SAVE_PATH) -> dict | None:
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def describe(player: dict) -> str:
    return (f"{player['name']}（{player['pronoun']}）｜出身 {player['origin']}｜兵科 {player['class']}"
            f"｜性格 {player['personality']}｜理由：{player['reason']}")
