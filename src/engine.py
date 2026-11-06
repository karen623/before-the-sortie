"""遊戲引擎（harness）：管時間、好感度、秘密門檻與線索。LLM 只負責說話。"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import datetime

from .prompts import build_system_prompt

START_MINUTE = 21 * 60          # 21:00
END_MINUTE = 29 * 60            # 隔天 05:00
ACTION_MINUTES = 30             # 每次行動消耗 30 分鐘
MAX_HISTORY = 8                 # 短期記憶：保留最近 8 則訊息
NEGOTIATOR_BONUS = 1.5          # 交涉兵的好感度上升加成


def load_json(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


@dataclass
class NPCState:
    card: dict
    affinity: int
    history: list = field(default_factory=list)
    secret_revealed: bool = False

    @property
    def secret_unlocked(self) -> bool:
        return self.affinity >= self.card["secret_threshold"]


@dataclass
class GameState:
    world: dict
    player: dict
    npcs: dict = field(default_factory=dict)
    minutes_used: int = 0
    clues: dict = field(default_factory=dict)
    log: list = field(default_factory=list)

    @property
    def actions_left(self) -> int:
        return (END_MINUTE - START_MINUTE - self.minutes_used) // ACTION_MINUTES

    def clock(self) -> str:
        m = (START_MINUTE + self.minutes_used) % (24 * 60)
        return f"{m // 60:02d}:{m % 60:02d}"

    def add_npc(self, card: dict):
        bonus = card.get("origin_modifiers", {}).get(self.player["origin"], 0)
        affinity = max(0, min(100, card["base_affinity"] + bonus))
        self.npcs[card["id"]] = NPCState(card=card, affinity=affinity)

    def spend_action(self) -> bool:
        """開始一次行動。時間不夠就回傳 False。"""
        if self.actions_left <= 0:
            return False
        self.minutes_used += ACTION_MINUTES
        return True


def apply_affinity(state: GameState, npc: NPCState, change: int) -> int:
    if change > 0 and state.player.get("class") == "交涉":
        change = round(change * NEGOTIATOR_BONUS)
    npc.affinity = max(0, min(100, npc.affinity + change))
    return change


def talk(state: GameState, llm, npc_id: str, text: str, tone: str | None = None) -> dict:
    """處理玩家對某個角色說的一句話，回傳這一輪的結果。"""
    npc = state.npcs[npc_id]
    card = npc.card
    tone = tone or state.player.get("personality", "冷靜")
    unlocked = npc.secret_unlocked
    before = npc.affinity

    system = build_system_prompt(state.world, card, state.player, npc.affinity, unlocked)
    user_msg = f"〔語氣：{tone}〕{text}"
    messages = [{"role": "system", "content": system}] + npc.history[-MAX_HISTORY:] + [
        {"role": "user", "content": user_msg}]

    data, raw, info = llm.chat_json(messages)
    if data is None:  # 重試後仍失敗：用預設回應，遊戲不中斷
        data = {"reply": f"（{card['name']}似乎在想別的事，沒有回答。）", "emotion": "平靜",
                "affinity_change": 0, "revealed_secret": False}
        info["fallback"] = True

    applied = apply_affinity(state, npc, data["affinity_change"])

    new_clue = None
    if data["revealed_secret"] and unlocked and not npc.secret_revealed:
        npc.secret_revealed = True
        clue = card["secret_clue"]
        state.clues[clue["id"]] = clue["text"]
        new_clue = clue

    # 防爆雷檢查：秘密還沒解鎖，回覆卻出現秘密的關鍵字
    leak = (not unlocked) and any(k in data["reply"] for k in card.get("secret_keywords", []))

    npc.history += [{"role": "user", "content": user_msg},
                    {"role": "assistant", "content": data["reply"]}]

    result = {
        "time": state.clock(), "npc": npc_id, "player_text": text, "tone": tone,
        "reply": data["reply"], "emotion": data["emotion"],
        "affinity_before": before, "affinity_after": npc.affinity, "affinity_change": applied,
        "secret_unlocked": unlocked, "revealed_secret": data["revealed_secret"],
        "new_clue": new_clue["id"] if new_clue else None, "leak_flag": leak,
        "model": llm.config.model, "temperature": llm.config.temperature,
        "raw": raw, **info,
    }
    state.log.append(result)
    return result


def save_log(state: GameState, folder: str = "logs") -> str | None:
    """把這一局的對話紀錄存成 JSONL，之後做實驗分析用。"""
    if not state.log:
        return None
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"session_{datetime.now():%Y%m%d_%H%M%S}.jsonl")
    with open(path, "w", encoding="utf-8") as f:
        for row in state.log:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return path
