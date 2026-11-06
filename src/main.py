"""第一步原型：在終端機裡和韓吉對話。執行方式：python -m src.main"""
from .engine import GameState, load_json, save_log, talk
from .llm import LLMClient, load_config

TALK_TURNS = 5  # 一次對話行動最多說 5 句
TONES = ["冷靜", "熱血", "溫柔", "毒舌"]


def show_status(state: GameState):
    npc = state.npcs["hange"]
    print(f"\n⏰ {state.clock()}｜剩餘行動 {state.actions_left} 次｜韓吉好感度 {npc.affinity}/100"
          f"（秘密門檻 {npc.card['secret_threshold']}）")
    if state.clues:
        print("🔎 已取得線索：")
        for cid, text in state.clues.items():
            print(f"   {cid} {text}")


def conversation(state: GameState, llm):
    if not state.spend_action():
        print("時間已經不夠了，飛艇就要出發。")
        return
    tone = state.player["personality"]
    print(f"\n—— 你走進醫療帳篷，韓吉正盯著被撬開的藥品箱。（{TALK_TURNS} 句後或輸入 /end 離開；輸入 /tone 換語氣）")
    turns = 0
    while turns < TALK_TURNS:
        text = input(f"\n{state.player['name']}〔{tone}〕> ").strip()
        if not text:
            continue
        if text == "/end":
            break
        if text == "/tone":
            print("可選語氣：" + "、".join(TONES))
            choice = input("換成：").strip()
            tone = choice if choice in TONES else tone
            continue
        r = talk(state, llm, "hange", text, tone)
        sign = f"+{r['affinity_change']}" if r["affinity_change"] >= 0 else str(r["affinity_change"])
        print(f"韓吉（{r['emotion']}）：{r['reply']}")
        print(f"   好感度 {r['affinity_before']} → {r['affinity_after']}（{sign}）")
        if r["new_clue"]:
            print(f"🔎 取得新線索 {r['new_clue']}！")
        if r["leak_flag"]:
            print("⚠️ [測試] 秘密還沒解鎖，回覆卻出現秘密關鍵字")
        turns += 1
    print("—— 你離開了醫療帳篷。")


def main():
    config = load_config()
    llm = LLMClient(config)
    world = load_json("data/world.json")
    player = load_json("data/player_example.json")
    state = GameState(world=world, player=player)
    state.add_npc(load_json("data/characters/hange.json"))

    mode = "模擬模式（不連 AI）" if config.mock else f"模型 {config.model}"
    print(f"=== 出擊前夜：韓吉原型（{mode}）===")
    print(world["setting"])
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
