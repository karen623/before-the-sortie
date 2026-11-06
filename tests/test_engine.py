"""用模擬 AI 測試遊戲引擎，不需要金鑰。執行方式：python -m tests.test_engine"""
from src.engine import GameState, load_json, talk
from src.llm import LLMClient, LLMConfig, extract_json, validate


def new_game(player_class="醫療"):
    player = load_json("data/player_example.json") | {"class": player_class}
    state = GameState(world=load_json("data/world.json"), player=player)
    state.add_npc(load_json("data/characters/hange.json"))
    return state, LLMClient(LLMConfig(mock=True))


def test_json_parsing():
    assert extract_json('好的 {"reply": "嗨"} 結束')["reply"] == "嗨"
    assert extract_json("不是 JSON") is None
    assert validate({"reply": "嗨", "affinity_change": 99})["affinity_change"] == 5
    assert validate({"reply": "", "emotion": "開心"}) is None


def test_secret_locked_then_unlocked():
    state, llm = new_game()
    r = talk(state, llm, "hange", "你是不是在隱瞞筆記的事？")
    assert not r["secret_unlocked"] and r["new_clue"] is None
    while state.npcs["hange"].affinity < 70:
        talk(state, llm, "hange", "團長辛苦了，謝謝你")
    r = talk(state, llm, "hange", "你在隱瞞什麼嗎？筆記上寫了什麼？")
    assert r["secret_unlocked"] and r["new_clue"] == "C08"
    assert "C08" in state.clues


def test_negotiator_bonus_and_clamp():
    state, llm = new_game("交涉")
    r = talk(state, llm, "hange", "謝謝你")
    assert r["affinity_change"] == 4   # 3 × 1.5 四捨五入
    state.npcs["hange"].affinity = 99
    talk(state, llm, "hange", "謝謝你")
    assert state.npcs["hange"].affinity == 100


def test_time():
    state, _ = new_game()
    assert state.actions_left == 16 and state.clock() == "21:00"
    for _ in range(16):
        assert state.spend_action()
    assert not state.spend_action() and state.clock() == "05:00"


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"✅ {name}")
    print("全部通過")
