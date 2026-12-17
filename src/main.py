"""終端機版遊戲：建立角色、在營地調查、指認犯人。執行方式：python -m src.main"""
from __future__ import annotations

from .engine import ACTION_MINUTES, TALK_TURNS, GameState, load_json, save_log, talk
from .game import (accuse, deadline_warning, faction_intro, accuse_block, decide_fate, fate_options, fate_scene_lines, give_items, new_game, main_quest, npcs_at, quest_list,
                   search, suspect_ids, time_up)
from .llm import LLMClient, load_config
from .memory import load_embedder
from .player import create_player, describe, load_recruits, load_saved_player, normalize_saved, save_player
from .volunteers import classmates

HELP = "（/end 離開｜/memory 看對方記得什麼）"


def ask(prompt: str, options: list[str]) -> int | None:
    """列出選項，回傳選到的索引；直接按 Enter 或輸入無效時回傳 None。"""
    for i, opt in enumerate(options, 1):
        print(f"  {i}. {opt}")
    raw = input(f"{prompt} > ").strip()
    if raw.isdigit() and 1 <= int(raw) <= len(options):
        return int(raw) - 1
    return None


def pick_player() -> dict:
    saved = normalize_saved(load_saved_player())    # 不是預設志願兵的舊存檔不能用
    if saved:
        print("\n1 選擇新的志願兵")
        print(f"2 使用上次的角色：{describe(saved)}")
        if input("> ").strip() == "2":
            return saved
    player = create_player()
    save_player(player)
    print(f"\n✅ 角色已建立並存檔：{describe(player)}")
    return player


def show_status(state: GameState):
    print(f"\n⏰ {state.clock()}｜剩餘時間 {state.time_left()}｜線索 {len(state.clues)} 條"
          + (f"｜道具：{'、'.join(state.items)}" if state.items else "")
          + ("｜✅ 已找回脊髓液" if "fluid_found" in state.flags else ""))
    main = main_quest(state)
    if main:
        print(f"📌 主線「{main['title']}」：{main['text']}")
    for q in quest_list(state):
        if q["status"] == "active":
            print(f"📋 支線「{q['title']}」（{q['who']}｜{q['where']}）：{q['text']}")


def show_clues(state: GameState):
    print("\n🔎 已取得的線索：")
    for cid, text in sorted(state.clues.items()):
        print(f"   {cid} {text}")
    print("\n💗 好感度：" + "、".join(f"{n.card['name']} {n.affinity}"
                                   for nid, n in state.npcs.items() if nid in _met))


_met: set = set()   # 見過面的角色，查看好感度時才列出


def conversation(state: GameState, llm, npc_id: str):
    npc = state.npcs[npc_id]
    _met.add(npc_id)
    for msg in give_items(state, npc_id):
        print(f"🎁 {msg}")
    tone = state.player["personality"]   # 說話的語氣一律是角色建立時選的性格
    print(f"\n—— 你走向{npc.card['name']}。最多 {TALK_TURNS} 句 {HELP}")
    if npc.card.get("topics"):
        print("   可以問問看：" + "／".join(npc.card["topics"]))
    turns = 0
    while turns < TALK_TURNS:
        text = input(f"\n{state.player['name']}〔{tone}〕> ").strip()
        if not text:
            continue
        if text == "/end":
            break
        if text == "/memory":
            items = npc.memory.items
            print("（還沒有記住任何事）" if not items else "")
            for m in items:
                print(f"   {m.time} {'★' * m.importance} {m.text}")
            continue
        r = talk(state, llm, npc_id, text, tone)
        sign = f"+{r['affinity_change']}" if r["affinity_change"] >= 0 else str(r["affinity_change"])
        print(f"{npc.card['name']}（{r['emotion']}）：{r['reply']}")
        print(f"   好感度 {r['affinity_before']} → {r['affinity_after']}（{sign}）"
              + (f"｜想起 {len(r['recalled'])} 則記憶" if r["recalled"] else ""))
        for cid in r["new_clues"]:
            print(f"🔎 取得新線索 {cid}：{state.clues[cid]}")
        if r["leak_flag"]:
            print("⚠️ [測試] 秘密還沒解鎖，回覆卻出現秘密關鍵字")
        turns += 1
    print(f"—— 你離開了{npc.card['name']}身邊。")


def visit(state: GameState, llm, loc_id: str):
    loc = state.locations[loc_id]
    while True:
        print(f"\n📍 {loc['name']}：{loc['description']}")
        here = npcs_at(state, loc_id)
        options = [f"和{state.npcs[n].card['name']}談話（{state.talk_minutes(n)} 分鐘）" for n in here] + ["搜索這裡（30 分鐘）", "離開"]
        idx = ask("要做什麼", options)
        if idx is None or idx == len(options) - 1:
            return
        if not state.spend_action(state.talk_minutes(here[idx]) if idx < len(here) else ACTION_MINUTES):
            print("時間已經不夠了，飛艇就要出發。")
            return
        if idx < len(here):
            conversation(state, llm, here[idx])
        else:
            for line in search(state, loc_id):
                print(line)
        if state.time_over:
            return


def accuse_flow(state: GameState) -> bool:
    """指認犯人。回傳 True 代表遊戲進入結局。"""
    blocked = accuse_block(state)
    if blocked:
        print(f"\n{blocked}")
        return False
    suspects = suspect_ids(state)
    print("\n⚖️ 你認為誰是犯人？（直接按 Enter 取消）")
    idx = ask("嫌疑人", [state.npcs[n].card["name"] for n in suspects])
    if idx is None:
        return False
    print("\n選出你的證據（輸入線索編號，用逗號分隔，例如 C02,C05）：")
    for cid, text in sorted(state.clues.items()):
        print(f"   {cid} {text}")
    evidence = [x.strip().upper() for x in input("證據 > ").replace("，", ",").split(",") if x.strip()]
    if not state.spend_action():
        print("時間已經不夠了。")
        return False
    result = accuse(state, suspects[idx], evidence)
    print(f"\n{result['text']}")
    if result["status"] == "wrong":
        return True
    if result["status"] == "correct":
        fate_flow(state)
        return True
    return False


def fate_flow(state: GameState):
    print("\n💉 脊髓液找回來了。")
    for line in fate_scene_lines(state):          # 找回脊髓液的小劇場，用文字逐句印出
        who = line.get("speaker", "")
        name = state.npcs[who].card["name"] if who in state.npcs and not line.get("narration") else ""
        print(f"  {name}：「{line['text']}」" if name else f"  （{line['text']}）")
    print("\n飛艇出發前，你要怎麼處置它？")
    options = fate_options(state)
    idx = None
    while idx is None:
        idx = ask("你的決定", [label for _, label in options])
    decide_fate(state, options[idx][0])


def show_ending(state: GameState):
    e = state.ending
    print(f"\n{'=' * 40}\n【{e['title']}】\n{e['text']}\n{'=' * 40}")
    print(f"取得線索 {len(state.clues)} 條：{'、'.join(sorted(state.clues))}")


def main():
    config = load_config()
    llm = LLMClient(config)
    world = load_json("data/world.json")

    print("=== 出擊前夜 ===")
    for slide in world.get("prologue", []):          # 和網頁版首頁一樣的前情提要
        print(f"\n【{slide['title']}】")
        for line in slide["lines"]:
            print(line)
    if not world.get("prologue"):
        print(world["setting"])
    factions = faction_intro(world, load_recruits())
    if factions:                                       # 和網頁版一樣，選角前先介紹營地裡的派系
        print("\n=== 營地裡的人 ===")
        for f in factions:
            names = "、".join(m["name"] for m in f["members"])
            print(f"\n【{f['name']}】{'（' + f['tag'] + '）' if f['tag'] else ''}")
            print(f["text"])
            if names:
                print(f"成員：{names}")
    print()
    player = pick_player()

    print("\n載入長期記憶模型中……")
    state = new_game(world, player, embedder=load_embedder(), volunteers=classmates(player, load_recruits()))
    mode = "模擬模式（不連 AI）" if config.mock else config.model
    print(f"對話模型：{mode}｜記憶模型：{state.embedder.name}")
    print("\n韓吉把你叫到醫療帳篷：「脊髓液全被偷了。拜託你，在 05:00 飛艇出發前查出真相。」")
    print("🔎 線索 C01：被撬開的藥品箱，旁邊畫有耶格爾派的標記")
    vols = [n for n in state.npcs.values() if n.card.get("volunteer")]
    if vols:
        print("🤝 同梯的志願兵也在營地裡值勤，各自注意到了一件小事，熟起來就會告訴你："
              + "、".join(f"{n.card['name']}（{state.locations[n.card['location']]['name']}）" for n in vols))

    loc_ids = list(state.locations)
    try:
        while state.ending is None:
            if state.time_over:
                print("\n⏰ 05:00，飛艇的引擎聲響起……")
                if time_up(state) is None:
                    fate_flow(state)
                break
            warn = deadline_warning(state)       # 只剩最後一件事的時間：提醒去指認
            if warn:
                print("\n" + warn)
            show_status(state)
            options = [f"前往{state.locations[l]['name']}" for l in loc_ids] + ["查看線索與好感度", "⚖️ 指認犯人", "結束遊戲"]
            idx = ask("你要去哪裡", options)
            if idx is None:
                continue
            if idx < len(loc_ids):
                visit(state, llm, loc_ids[idx])
            elif idx == len(loc_ids):
                show_clues(state)
            elif idx == len(loc_ids) + 1:
                if accuse_flow(state):
                    break
            else:
                break
    except (KeyboardInterrupt, EOFError):
        print()
    if state.ending:
        show_ending(state)
    path = save_log(state)
    if path:
        print(f"\n遊戲紀錄已存到 {path}")


if __name__ == "__main__":
    main()
