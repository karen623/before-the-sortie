"""遊戲流程：地點、搜索、道具、指認犯人與結局。全部由程式規則決定，不交給 LLM。"""
from __future__ import annotations

import os
import re

from .engine import (ACTION_MINUTES, END_MINUTE, START_MINUTE, TALK_MINUTES, TALK_TURNS, VOLUNTEER_TALK_MINUTES,
                     GameState, append_log, load_json)
from .volunteers import build_cards, people_entry

DATA = "data"
OPENING_CLUE = ("C01", "被撬開的藥品箱，旁邊畫有耶格爾派的標記")
OPENING_PLACE = "medical"   # 開場線索是在醫療帳篷看到的
SCOUT_BONUS = 1   # 偵查兵多一次行動


def new_game(world: dict, player: dict, embedder=None, data_dir: str = DATA,
             volunteers: list[dict] | None = None) -> GameState:
    """開新的一局。volunteers 是同梯志願兵（玩家沒選的預設志願兵，見 volunteers.classmates），會變成額外的 NPC。"""
    state = GameState(world=world, player=player, embedder=embedder)
    for loc in load_json(os.path.join(data_dir, "locations.json")):
        state.locations[loc["id"]] = loc
    char_dir = os.path.join(data_dir, "characters")
    for name in sorted(os.listdir(char_dir)):
        if name.endswith(".json"):
            state.add_npc(load_json(os.path.join(char_dir, name)))
    add_volunteers(state, volunteers or [], data_dir)
    state.endings = load_json(os.path.join(data_dir, "endings.json"))
    quests_path = os.path.join(data_dir, "quests.json")
    if os.path.exists(quests_path):
        qdata = load_json(quests_path)
        state.quests = qdata.get("quests", [])
        state.main_quest = qdata.get("main")
    state.clues[OPENING_CLUE[0]] = OPENING_CLUE[1]
    state.clue_from[OPENING_CLUE[0]] = state.locations.get(OPENING_PLACE, {}).get("name", "")
    if player.get("class") == "偵查":
        state.bonus_actions = SCOUT_BONUS
    return state


def add_volunteers(state: GameState, volunteers: list[dict], data_dir: str = DATA):
    """把同梯志願兵加進這一局，並加進營地名單，讓其他角色也認得他們。已經在這一局的人會略過。"""
    if not volunteers:
        return
    cards = build_cards(volunteers, state.player, state.locations,
                        load_json(os.path.join(data_dir, "volunteers.json")))
    people = dict(state.world.get("people", {}))
    for card in cards:
        if card["id"] in state.npcs:
            continue
        state.add_npc(card)
        name, desc = people_entry(card)
        people[name] = desc
    state.world = dict(state.world, people=people)   # 複製一份，不改到原本的世界設定


def suspect_ids(state: GameState) -> list[str]:
    """可以被指認的人：韓吉是委託人、志願兵是玩家的好友，都不列入。"""
    return [nid for nid, npc in state.npcs.items() if nid != "hange" and not npc.card.get("volunteer")]


def npcs_at(state: GameState, loc_id: str) -> list[str]:
    """目前在這個地點、而且已經出現的角色。"""
    return [nid for nid, npc in state.npcs.items()
            if npc.card.get("location") == loc_id
            and (not npc.card.get("requires_flag") or npc.card["requires_flag"] in state.flags)]


def give_items(state: GameState, npc_id: str) -> list[str]:
    """開始對話時，如果玩家帶著對方想要的東西，就自動交給他。"""
    npc = state.npcs[npc_id]
    messages = []
    for item, effect in npc.card.get("item_reactions", {}).items():
        if item in state.items and item not in npc.items_received:
            state.items.remove(item)
            npc.items_received.add(item)
            npc.affinity = max(0, min(100, npc.affinity + effect.get("affinity", 0)))
            if effect.get("flag"):
                state.flags.add(effect["flag"])
            if effect.get("memory") and npc.memory:
                npc.memory.add(state.clock(), effect["memory"], 2)
            messages.append(f"{effect.get('message', f'你把{item}交給了對方。')}（好感度 +{effect.get('affinity', 0)}）")
            append_log(state, {"type": "item", "time": state.clock(), "npc": npc_id, "item": item})
    return messages + quest_updates(state)


# ---- 支線任務：進度完全由旗標判定（搜索、交道具時設下的 flag），不交給 LLM ----
def quest_list(state: GameState) -> list[dict]:
    """目前已經出現的支線任務（依 data/quests.json 的順序），附上已經走到的步驟、下一步提示或完成後的獎勵說明。"""
    out = []
    for q in state.quests:
        status = state.quest_status.get(q["id"])
        if not status:
            continue
        shown = [s["hint"] for s in q.get("steps", []) if s["after"] in state.flags]
        steps = [{"text": t, "done": status == "done" or i < len(shown) - 1} for i, t in enumerate(shown)]
        out.append({"id": q["id"], "kind": "side", "title": q["title"], "status": status,
                    "who": q.get("who", ""), "where": q.get("where", ""), "desc": q.get("desc", ""), "steps": steps,
                    "reward": q.get("reward", "") if status == "done" else "",
                    "text": q.get("reward", "") if status == "done" else (shown[-1] if shown else "")})
    return out


def hidden_quest_count(state: GameState) -> int:
    """還沒發現的支線任務數量（只給數字，不透露內容）。"""
    return sum(1 for q in state.quests if q["id"] not in state.quest_status)


def main_quest(state: GameState) -> dict | None:
    """主線任務的進度：data/quests.json 的 main，條件符合的最後一步就是目前要做的事；結局出現就算完成。"""
    q = state.main_quest
    if not q:
        return None
    need, have = state.endings.get("min_clues_to_accuse", 0), len(state.clues)
    shown = [s["hint"].format(need=need, have=have) for s in q.get("steps", [])
             if not s.get("if") or _check(state, s["if"])]
    status = "done" if state.ending else "active"
    steps = [{"text": t, "done": status == "done" or i < len(shown) - 1} for i, t in enumerate(shown)]
    return {"id": q["id"], "kind": "main", "title": q["title"], "status": status,
            "who": q.get("who", ""), "where": q.get("where", ""), "desc": q.get("desc", ""), "steps": steps,
            "reward": f"結局：{state.ending.get('title', '')}" if state.ending else "",
            "text": steps[-1]["text"] if steps else ""}


def quest_updates(state: GameState) -> list[str]:
    """檢查有沒有新出現或剛完成的支線任務，回傳要告訴玩家的訊息，並寫進紀錄。"""
    messages = []
    for q in state.quests:
        before = state.quest_status.get(q["id"])
        if before == "done":
            continue
        if q["done"] in state.flags:
            state.quest_status[q["id"]] = "done"
            messages.append(f"✅ 支線任務完成「{q['title']}」：{q.get('reward', '')}")
        elif not before and q["start"] in state.flags:
            state.quest_status[q["id"]] = "active"
            hint = next((s["hint"] for s in reversed(q.get("steps", [])) if s["after"] in state.flags), "")
            messages.append(f"📋 新的支線任務「{q['title']}」：{hint}")
        else:
            continue
        append_log(state, {"type": "quest", "time": state.clock(), "quest": q["id"], "status": state.quest_status[q["id"]]})
    return messages


def _check(state: GameState, cond: dict) -> bool:
    if "class" in cond and state.player.get("class") != cond["class"]:
        return False
    if "flag" in cond and cond["flag"] not in state.flags:
        return False
    if "searched" in cond and state.searches.get(cond["_loc"], 0) < cond["searched"]:
        return False
    if cond.get("enough_clues") and accuse_block(state) is not None:
        return False
    if "any_clue" in cond and not any(c in state.clues for c in cond["any_clue"]):
        return False
    if "clues_at_least" in cond:
        have = sum(1 for c in cond["of"] if c in state.clues)
        if have < cond["clues_at_least"]:
            return False
    return True


def _rule_met(state: GameState, rule: dict, loc_id: str) -> bool:
    conds = rule.get("if_any")
    if not conds:
        return True
    return any(_check(state, dict(c, _loc=loc_id)) for c in conds)


def search(state: GameState, loc_id: str) -> list[str]:
    """搜索一個地點，回傳這次的發現。搜索規則寫在 data/locations.json。"""
    loc = state.locations[loc_id]
    found = []
    for rule in loc.get("search", []):
        if rule.get("clue") and rule["clue"] in state.clues:
            continue
        if rule.get("item") and (rule["item"] in state.items or f"got:{rule['item']}" in state.flags):
            continue
        if rule.get("flag") and not rule.get("clue") and rule["flag"] in state.flags:
            continue
        if not _rule_met(state, rule, loc_id):
            continue
        if rule.get("clue"):
            state.clues[rule["clue"]] = rule["text"]
            state.clue_from[rule["clue"]] = loc["name"]
        if rule.get("item"):
            state.items.append(rule["item"])
            state.flags.add(f"got:{rule['item']}")
        if rule.get("flag"):
            state.flags.add(rule["flag"])
        found.append(rule)
    state.searches[loc_id] = state.searches.get(loc_id, 0) + 1
    append_log(state, {"type": "search", "time": state.clock(), "location": loc_id,
                       "found": [r.get("clue") or r.get("item") or r.get("flag") for r in found]})
    if not found:
        return [loc.get("nothing", "沒有新發現。")]
    return ([(f"🔎 新線索（{loc['name']}）：" if r.get("clue") else "🎒 " if r.get("item") else "") + r["text"] for r in found]
            + quest_updates(state))


def accuse_block(state: GameState) -> str | None:
    """線索太少時不能指認（data/endings.json 的 min_clues_to_accuse）；可以指認時回傳 None。"""
    need, have = state.endings.get("min_clues_to_accuse", 0), len(state.clues)
    if have < need:
        return f"線索還不夠，現在還不能指認犯人：至少要有 {need} 條線索（目前 {have} 條）。"
    return None


def accuse(state: GameState, suspect_id: str, evidence: list[str]) -> dict:
    """指認犯人。線索太少 → 不能指認；正確且證據足夠 → 找回脊髓液；證據不足 → 被反駁；指錯人 → 內鬨結局。"""
    cfg = state.endings
    blocked = accuse_block(state)
    if blocked:
        return {"status": "locked", "text": blocked}
    valid = [c for c in evidence if c in state.clues and c in cfg["evidence_clues"]]
    row = {"type": "accuse", "time": state.clock(), "suspect": suspect_id, "evidence": evidence, "valid": valid}
    if suspect_id != cfg["culprit"]:
        name = state.npcs[suspect_id].card["name"] if suspect_id in state.npcs else suspect_id
        state.ending = _ending(state, "infighting", suspect=name)
        state.ending["suspect_id"] = suspect_id       # 結局小劇場要讓被指認的人登場
        row["result"] = "wrong"
        append_log(state, row)
        return {"status": "wrong", "text": state.ending["text"]}
    if len(valid) < cfg["min_evidence"]:
        row["result"] = "not_enough"
        append_log(state, row)
        return {"status": "not_enough", "text": cfg["not_enough"]}
    state.flags.update({"culprit_found", "fluid_found"})
    row["result"] = "correct"
    append_log(state, row)
    return {"status": "correct", "text": cfg["confession"]}


def fate_options(state: GameState) -> list[tuple[str, str]]:
    """找回脊髓液後的處置選項；知道韓吉的秘密（C08）才會想到要銷毀。"""
    options = [("inject", "照原計畫讓大家注射"), ("volunteers", "只留給自願的人")]
    if "C08" in state.clues:
        options.append(("destroy", "銷毀脊髓液"))
    return options


def decide_fate(state: GameState, choice: str) -> dict:
    if choice == "inject":
        state.ending = _ending(state, "controlled")
    elif choice == "destroy" and "C08" in state.clues:
        state.ending = _ending(state, "human")
    else:
        avg = ally_average(state)   # 志願兵不影響結局平衡
        state.ending = _ending(state, "bitter", volunteer_text=_bitter_text(avg))
        state.ending["avg_affinity"] = round(avg, 1)
    append_log(state, {"type": "ending", "time": state.clock(), "choice": choice, **state.ending})
    return state.ending


def time_up(state: GameState) -> dict | None:
    """時間用完：沒找回脊髓液就是空手出擊；有找回就進入處置抉擇（回傳 None）。"""
    if "fluid_found" in state.flags:
        return None
    state.ending = _ending(state, "empty_handed")
    append_log(state, {"type": "ending", "time": state.clock(), "choice": "time_up", **state.ending})
    return state.ending


def ally_average(state: GameState) -> float:
    """同盟（犯人和志願兵以外）的平均好感度。"""
    allies = [n.affinity for nid, n in state.npcs.items()
              if nid != state.endings["culprit"] and not n.card.get("volunteer")]
    return sum(allies) / len(allies)


def ending_scene_lines(state: GameState) -> list[dict]:
    """這一局結局小劇場要播的台詞：依旗標、線索和平均好感度挑出符合的句子（規則由程式判定）。"""
    if not state.ending:
        return []
    return _scene_lines(state, state.endings.get("scenes", {}).get(state.ending["key"]), state.ending.get("suspect_id", ""))


def fate_scene_lines(state: GameState) -> list[dict]:
    """找回脊髓液之後、選擇處置之前播的小劇場（endings.json 的 fate_scene），條件寫法和結局小劇場一樣。"""
    return _scene_lines(state, state.endings.get("fate_scene"), "")


def _scene_lines(state: GameState, scene: dict | None, suspect: str) -> list[dict]:
    if not scene:
        return []
    avg = ally_average(state)

    def ok(line: dict) -> bool:
        return (("if" not in line or line["if"] in state.flags)
                and ("if_not" not in line or line["if_not"] not in state.flags)
                and ("if_clue" not in line or line["if_clue"] in state.clues)
                and ("if_not_clue" not in line or line["if_not_clue"] not in state.clues)
                and ("min_avg" not in line or avg >= line["min_avg"])
                and ("max_avg" not in line or avg <= line["max_avg"]))

    name = state.npcs[suspect].card["name"] if suspect in state.npcs else ""
    out = []
    for line in scene["lines"]:
        if not ok(line):
            continue
        line = dict(line, text=line["text"].replace("{suspect}", name))
        if line.get("speaker") == "@suspect":
            line["speaker"] = suspect
        if "stage" in line:
            line["stage"] = [suspect if x == "@suspect" else x for x in line["stage"]]
        out.append(line)
    if out and "bg" not in out[0]:
        out[0] = dict(out[0], bg=scene.get("bg"))
    return out


def _bitter_text(avg: float) -> str:
    if avg >= 55:
        return "大家都信任你的判斷，只有少數知道風險的人自願注射，撐住了最危險的前線；其他人以凡人之身並肩作戰。代價很沉重，但兵團沒有失去自己。"
    return "願意承擔風險的人很少，大家彼此還不夠信任。前線很快就被突破，你們帶著遺憾出擊了。"


def preview_endings(state: GameState) -> list[tuple[dict, list[dict]]]:
    """結局預覽：每個結局的結局畫面和小劇場台詞，不用玩完也能看。
    用一份假的狀態來組，不改動這一局（不寫旗標、不寫紀錄）。台詞取「支線全部完成、知道韓吉的秘密、大家都信任你」的版本；
    內鬨結局假設指認了第一位同盟角色。"""
    from types import SimpleNamespace
    scenes = state.endings.get("scenes", {})
    flags = {line["if"] for sc in scenes.values() if isinstance(sc, dict) for line in sc.get("lines", []) if "if" in line}
    allies = [nid for nid, n in state.npcs.items()
              if nid != state.endings["culprit"] and not n.card.get("volunteer") and nid != "hange"]
    fake_npcs = {nid: SimpleNamespace(card=n.card, affinity=80) for nid, n in state.npcs.items()}
    out = []
    for key in state.endings["endings"]:
        fake = SimpleNamespace(endings=state.endings, npcs=fake_npcs, flags=flags, clues={"C08"}, ending=None)
        suspect = allies[0] if allies else ""
        name = state.npcs[suspect].card["name"] if suspect else ""
        fake.ending = _ending(fake, key, suspect=name, volunteer_text=_bitter_text(80))
        if key == "infighting":
            fake.ending["suspect_id"] = suspect
        out.append((fake.ending, ending_scene_lines(fake)))
    return out


def _ending(state: GameState, key: str, **fmt) -> dict:
    e = state.endings["endings"][key]
    return {"key": key, "title": e["title"], "text": e["text"].format(**fmt)}


def faction_intro(world: dict, recruits: list[dict], data_dir: str = DATA) -> list[dict]:
    """建立角色前的派系介紹（data/world.json 的 factions）。成員換成角色卡上的名字，只用公開資料。"""
    out = []
    for f in world.get("factions", []):
        members = []
        for cid in f.get("members", []):
            path = os.path.join(data_dir, "characters", f"{cid}.json")
            if re.fullmatch(r"\w+", str(cid)) and os.path.exists(path):
                members.append({"id": cid, "name": load_json(path)["name"]})
        if f.get("recruits"):
            members += [{"id": "recruit-" + r["id"], "name": r["name"]} for r in recruits]
        tone = f.get("tone") if f.get("tone") in ("mine", "ally", "other") else "ally"
        out.append({"name": str(f.get("name", "")), "tag": str(f.get("tag", "")), "tone": tone, "text": str(f.get("text", "")),
                    "members": members})
    return out


def guide_steps(world: dict, endings: dict) -> list[dict]:
    """遊戲畫面的導覽（data/world.json 的 guide），每一步對應一個分頁。文字裡的 {talk} 等換成程式實際的規則數值，改規則時說明跟著變。"""
    nums = {"talk": TALK_MINUTES, "volunteer_talk": VOLUNTEER_TALK_MINUTES, "action": ACTION_MINUTES, "turns": TALK_TURNS,
            "min_clues": endings["min_clues_to_accuse"], "min_evidence": endings["min_evidence"],
            "hours": (END_MINUTE - START_MINUTE) // 60, "scout": SCOUT_BONUS * ACTION_MINUTES}
    return [{"target": str(x.get("target", "")), "title": str(x.get("title", "")), "text": str(x.get("text", "")).format(**nums)}
            for x in world.get("guide", [])]


def deadline_warning(state: GameState) -> str | None:
    """時間只夠再做最後一件事時提醒玩家去指認，一局只提醒一次。還沒找回脊髓液才需要提醒。"""
    if not state.last_chance or state.ending or "fluid_found" in state.flags or "deadline_warned" in state.flags:
        return None
    state.flags.add("deadline_warned")
    texts = state.endings.get("deadline_warning", {})
    key = "not_ready" if accuse_block(state) else "ready"
    text = texts.get(key, "")
    if not text:
        return None
    have, need = len(state.clues), state.endings["min_clues_to_accuse"]
    append_log(state, {"type": "deadline_warning", "time": state.clock(), "minutes_left": state.minutes_left, "ready": key == "ready"})
    return text.format(left=state.minutes_left, action=ACTION_MINUTES, have=have, need=need)
