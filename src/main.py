"""終端機版原型：建立角色後和韓吉對話。執行方式：python -m src.main"""
from __future__ import annotations

from .engine import GameState, load_json, save_log, talk
from .llm import LLMClient, load_config
from .memory import load_embedder
from .player import (PERSONALITIES, create_player, describe, load_saved_player,
                     save_player)

TALK_TURNS = 5  # 一次對話行動最多說 5 句
HELP = "（/end 離開｜/tone 換語氣｜/memory 看韓吉記得什麼）"


def pick_player() -> dict:
    saved = load_saved_player()
    print("\n1 建立新角色")
    if saved:
        print(f"2 使用上次的角色：{describe(saved)}")
    print("3 使用範例角色（快速測試）")
    choice = input("> ").strip()
    if choice == "2" and saved:
        return saved
    if choice == "3":
        return load_json("data/player_example.json")
    player = create_player()
    save_player(player)
    print(f"\n✅ 角色已建立並存檔：{describe(player)}")
    return player


def show_status(state: GameState):
    npc = state.npcs["hange"]
    print(f"\n⏰ {state.clock()}｜剩餘行動 {state.actions_left} 次｜韓吉好感度 {npc.affinity}/100"
          f"（秘密門檻 {npc.card['secret_threshold']}）｜韓吉的記憶 {len(npc.memory.items)} 則")
    if state.clues:
        print("🔎 已取得線索：")
        for cid, text in state.clues.items():
            print(f"   {cid} {text}")


def show_memory(state: GameState):
    items = state.npcs["hange"].memory.items
    if not items:
        print("（韓吉目前還沒有記住任何事）")
    for m in items:
        print(f"   {m.time} {'★' * m.importance} {m.text}")


def conversation(state: GameState, llm):
    if not state.spend_action():
        print("時間已經不夠了，飛艇就要出發。")
        return
    tone = state.player["personality"]
    print(f"\n—— 你走進醫療帳篷，韓吉正盯著被撬開的藥品箱。最多 {TALK_TURNS} 句 {HELP}")
    turns = 0
    while turns < TALK_TURNS:
        text = input(f"\n{state.player['name']}〔{tone}〕> ").strip()
        if not text:
            continue
        if text == "/end":
            break
        if text == "/memory":
            show_memory(state)
            continue
        if text == "/tone":
            print("可選語氣：" + "、".join(PERSONALITIES))
            choice = input("換成：").strip()
            tone = choice if choice in PERSONALITIES else tone
            continue
        r = talk(state, llm, "hange", text, tone)
        sign = f"+{r['affinity_change']}" if r["affinity_change"] >= 0 else str(r["affinity_change"])
        print(f"韓吉（{r['emotion']}）：{r['reply']}")
        print(f"   好感度 {r['affinity_before']} → {r['affinity_after']}（{sign}）", end="")
        if r["recalled"]:
            print(f"｜想起 {len(r['recalled'])} 則記憶", end="")
        print()
        for cid in r["new_clues"]:
            print(f"🔎 取得新線索 {cid}：{state.clues[cid]}")
        if r["leak_flag"]:
            print("⚠️ [測試] 秘密還沒解鎖，回覆卻出現秘密關鍵字")
        turns += 1
    print("—— 你離開了醫療帳篷。")


def main():
    config = load_config()
    llm = LLMClient(config)
    world = load_json("data/world.json")

    print("=== 出擊前夜 ===")
    print(world["setting"])
    player = pick_player()

    print("\n載入長期記憶模型中……")
    state = GameState(world=world, player=player, embedder=load_embedder())
    state.add_npc(load_json("data/characters/hange.json"))
    mode = "模擬模式（不連 AI）" if config.mock else config.model
    print(f"對話模型：{mode}｜記憶模型：{state.embedder.name}")

    try:
        while True:
            show_status(state)
            choice = input("\n1 找韓吉談話（消耗 30 分鐘）  2 結束\n> ").strip()
            if choice == "1":
                conversation(state, llm)
            elif choice == "2":
                break
    except (KeyboardInterrupt, EOFError):
        print()
    path = save_log(state)
    if path:
        print(f"\n對話紀錄已存到 {path}")


if __name__ == "__main__":
    main()
