"""用模擬 AI 測試整局遊戲流程，不需要金鑰。執行方式：python -m tests.test_game"""
import os

from src.engine import load_json, talk
from src.game import (accuse, accuse_block, decide_fate, fate_options, give_items, new_game, npcs_at,
                      search, time_up)
from src.llm import LLMClient, LLMConfig


def setup(player_class="醫療", origin="帕拉迪島"):
    player = load_json("data/player_example.json") | {"class": player_class, "origin": origin}
    state = new_game(load_json("data/world.json"), player)
    state.log_path = os.devnull
    return state, LLMClient(LLMConfig(mock=True))


def test_all_characters_loaded():
    state, _ = setup()
    assert set(state.npcs) >= {"hange", "levi", "jean", "pieck", "gabi_falco", "onyankopon",
                               "magath", "annie", "armin"}
    for nid, npc in state.npcs.items():
        assert npc.card.get("location") in state.locations, nid
    assert "C01" in state.clues


def test_medic_sees_paint_immediately():
    state, _ = setup("醫療")
    search(state, "medical")
    assert "C02" in state.clues and state.clue_from["C02"] == "醫療帳篷"


def test_others_need_second_look():
    state, _ = setup("偵查")
    search(state, "medical")
    assert "C02" not in state.clues
    search(state, "medical")
    assert "C02" in state.clues


def test_scout_bonus_action():
    assert setup("偵查")[0].actions_left == 17
    assert setup("醫療")[0].actions_left == 16


def test_kids_appear_after_forest_search():
    state, _ = setup()
    assert "gabi_falco" not in npcs_at(state, "forest")
    search(state, "forest")
    assert "gabi_falco" in npcs_at(state, "forest")


def test_tea_unlocks_levi_clue():
    state, llm = setup()
    search(state, "port")
    assert "紅茶茶葉" in state.items
    r = talk(state, llm, "levi", "你知道補給船的事嗎？")
    assert r["new_clues"] == []                    # 還沒送茶，不會說
    msgs = give_items(state, "levi")
    assert msgs and "紅茶茶葉" not in state.items and "levi_got_tea" in state.flags
    r = talk(state, llm, "levi", "你知道補給船的事嗎？")
    assert r["new_clues"] == ["C03"]


def test_affinity_gated_clue():
    state, llm = setup()
    state.npcs["jean"].affinity = 46
    r = talk(state, llm, "jean", "你站哨時有看到什麼嗎？")
    assert r["new_clues"] == []                    # 好感度未達 48
    talk(state, llm, "jean", "辛苦了，謝謝你")
    r = talk(state, llm, "jean", "你站哨時有看到什麼嗎？")
    assert r["new_clues"] == ["C04"]


def test_locked_clue_only_hints():
    """線索還沒解鎖時，prompt 只說「有件事還沒說」，看不到內容；解鎖後才有內容。沒有線索的角色（犯人）不會有這段。"""
    from src.prompts import build_system_prompt
    world, state = load_json("data/world.json"), setup()[0]
    jean, player = state.npcs["jean"].card, state.player
    clue = jean["clues"][0]["text"]
    locked = build_system_prompt(world, jean, player, 30, False)
    assert "【你還沒說出口的事】" in locked and clue not in locked
    opened = build_system_prompt(world, jean, player, 90, False)
    assert "【你還沒說出口的事】" not in opened and clue in opened
    assert "【你還沒說出口的事】" not in build_system_prompt(world, state.npcs["magath"].card, player, 0, False)


def test_supply_ship_needs_leads():
    state, _ = setup()
    search(state, "port")
    assert "C07" not in state.clues
    state.clues.update({"C11": "x", "C10": "x"})
    search(state, "port")
    assert "C07" not in state.clues   # 兩條還不夠
    state.clues["C04"] = "x"
    lines = search(state, "port")
    assert "C07" in state.clues and state.clue_from["C07"] == state.locations["port"]["name"]
    assert any(state.locations["port"]["name"] in line for line in lines)
    assert "fluid_found" in state.flags


def test_engineer_needs_one_lead():
    state, _ = setup("技術")
    state.clues.update({"C11": "x", "C10": "x"})
    lines = search(state, "port")
    assert "C07" in state.clues and state.clue_from["C07"] == state.locations["port"]["name"]
    assert any(state.locations["port"]["name"] in line for line in lines)


def test_every_character_has_public_faction():
    """資料卡顯示的陣營：每個角色都要有，而且只是公開的所屬，不能透露案情。"""
    state, _ = setup()
    for npc in state.npcs.values():
        if npc.card.get("volunteer"):
            continue
        faction = npc.card.get("faction", "")
        assert faction and len(faction) <= 10, npc.card["id"]
        assert not any(w in faction for w in ("犯人", "偷", "脊髓液")), npc.card["id"]
        rank = npc.card.get("rank", "")   # 資料卡的「身分」：公開職稱
        assert rank and len(rank) <= 6, npc.card["id"]
        assert not any(w in rank for w in ("犯人", "偷", "脊髓液")), npc.card["id"]
    assert state.npcs["magath"].card["faction"].startswith("馬萊")
    assert state.npcs["armin"].card["faction"] == "調查兵團"


def test_accuse_needs_enough_clues():
    """線索少於 min_clues_to_accuse 時不能指認：不算對也不算錯，不會進結局。"""
    state, _ = setup()
    need = state.endings["min_clues_to_accuse"]
    assert need == 6 and len(state.clues) == 1
    for suspect in ("magath", "annie"):
        result = accuse(state, suspect, ["C01"])
        assert result["status"] == "locked" and "6" in result["text"]
    assert state.ending is None and "fluid_found" not in state.flags
    state.clues.update({c: "x" for c in ("C02", "C03", "C04", "C21")})   # 5 條：還差 1 條
    assert accuse_block(state)
    state.clues["C05"] = "x"                                              # 6 條：可以指認
    assert accuse_block(state) is None


def test_accuse_paths():
    state, _ = setup()
    state.clues.update({c: "x" for c in ("C03", "C04", "C08", "C21", "C10")})   # 先湊滿 6 條線索
    assert accuse(state, "magath", ["C01"])["status"] == "not_enough"
    state.clues.update({"C02": "x", "C11": "x"})
    need = state.endings["min_evidence"]
    assert need == 3, "指認要 3 條證據：只靠一開始就拿得到的 C02、C11 不夠"
    assert accuse(state, "magath", ["C02", "C11"])["status"] == "not_enough"
    assert accuse(state, "magath", ["C02", "C11", "C04"])["status"] == "correct"
    assert "fluid_found" in state.flags

    state, _ = setup()
    state.clues.update({c: "x" for c in ("C03", "C04", "C08", "C21", "C10")})
    assert accuse(state, "annie", [])["status"] == "wrong"
    assert state.ending["key"] == "infighting" and "亞妮" in state.ending["text"]


def test_fate_and_endings():
    state, _ = setup()
    assert [k for k, _ in fate_options(state)] == ["inject", "volunteers"]
    state.clues["C08"] = "x"
    assert "destroy" in [k for k, _ in fate_options(state)]
    assert decide_fate(state, "destroy")["key"] == "human"
    assert decide_fate(state, "inject")["key"] == "controlled"
    assert decide_fate(state, "volunteers")["key"] == "bitter"


def test_time_up():
    state, _ = setup()
    assert time_up(state)["key"] == "empty_handed"
    state, _ = setup()
    state.flags.add("fluid_found")
    assert time_up(state) is None                  # 有脊髓液就進入處置抉擇


def test_side_quests_flow_and_rewards():
    """支線任務：依搜索和交道具的旗標推進；完成後加好感度；不直接給案件線索。"""
    from src.game import give_items, quest_list, search
    state, _ = setup()
    clues_before = set(state.clues)
    # 受傷的馬：馬廄 → 醫療帳篷拿藥 → 交給亞妮
    msgs = search(state, "stable")
    assert any("新的支線任務「受傷的馬」" in m for m in msgs)
    assert quest_list(state)[0]["status"] == "active" and "醫療帳篷" in quest_list(state)[0]["text"]
    search(state, "medical")
    assert "馬用藥膏" in state.items and "馬廄" in quest_list(state)[0]["text"]
    before = state.npcs["annie"].affinity
    msgs = give_items(state, "annie")
    assert state.npcs["annie"].affinity == before + 15 and "馬用藥膏" not in state.items
    assert any("支線任務完成「受傷的馬」" in m for m in msgs)
    assert quest_list(state)[0]["status"] == "done"
    assert not give_items(state, "annie")                      # 完成後不會重複觸發
    # 餓肚子的孩子們：先找到孩子，營火區才會有馬鈴薯
    search(state, "campfire")
    assert "烤馬鈴薯" not in state.items
    search(state, "forest")
    assert "found_kids" in state.flags and "沒寄出的家書" not in state.items   # 家書要第二次搜索才找得到
    search(state, "campfire")
    assert "烤馬鈴薯" in state.items
    give_items(state, "gabi_falco")
    assert "kids_fed" in state.flags
    # 沒寄出的家書、瞭望塔的夜風
    search(state, "forest")
    give_items(state, "jean")
    search(state, "tower"); search(state, "rest")
    give_items(state, "pieck")
    done = {q["id"] for q in quest_list(state) if q["status"] == "done"}
    assert {"horse", "kids", "letter", "blanket"} <= done
    # 支線本身不給案件線索（只多了搜索原本就會找到的：醫療兵看標記的 C02）
    assert set(state.clues) - clues_before <= {"C02"}


def test_main_quest_follows_progress():
    """主線任務：線索不夠時提示收集（含目前數量），夠了提示去指認，找回脊髓液後提示處置；結局出現就完成。"""
    from src.game import _ending, main_quest
    state, _ = setup()
    q = main_quest(state)
    assert q["kind"] == "main" and q["status"] == "active" and q["who"] == "韓吉" and len(q["steps"]) == 1
    assert f"目前 {len(state.clues)} 條" in q["text"]
    for i in range(6):
        state.clues[f"X{i}"] = "測試"
    q = main_quest(state)
    assert "指認" in q["text"] and [s["done"] for s in q["steps"]] == [True, False]
    state.flags.add("fluid_found")
    assert "處置" in main_quest(state)["text"]
    state.ending = _ending(state, "empty_handed")
    q = main_quest(state)
    assert q["status"] == "done" and all(s["done"] for s in q["steps"]) and q["reward"].startswith("結局：")


def test_side_quest_shows_steps_and_who():
    """支線任務的清單資料：對象、地點、說明，走過的步驟打勾，交道具的提示要說明「找對方談話」。"""
    from src.game import hidden_quest_count, quest_list
    state, _ = setup()
    assert hidden_quest_count(state) == len(state.quests)
    search(state, "stable")
    q = quest_list(state)[0]
    assert q["who"] == "亞妮" and q["where"] == "馬廄" and q["desc"] and [s["done"] for s in q["steps"]] == [False]
    search(state, "medical")
    q = quest_list(state)[0]
    assert [s["done"] for s in q["steps"]] == [True, False] and "談話" in q["text"]
    assert hidden_quest_count(state) == len(state.quests) - 1
    for quest in state.quests:
        assert quest.get("who") and quest.get("where") and quest.get("desc"), quest["id"]
        assert "談話" in quest["steps"][-1]["hint"], quest["id"]


def test_quests_data_is_consistent():
    """任務設定裡的旗標都要有地方設下；道具都要有人收。"""
    import json
    state, _ = setup()
    flags = {r["flag"] for loc in state.locations.values() for r in loc.get("search", []) if r.get("flag")}
    flags |= {f"got:{r['item']}" for loc in state.locations.values() for r in loc.get("search", []) if r.get("item")}
    flags |= {e["flag"] for n in state.npcs.values() for e in n.card.get("item_reactions", {}).values() if e.get("flag")}
    for q in state.quests:
        assert q["start"] in flags and q["done"] in flags, q["id"]
        assert all(s["after"] in flags for s in q["steps"]), q["id"]
        text = json.dumps(q, ensure_ascii=False)
        assert not any(w in text for w in ("馬加特", "貨艙", "軍糧", "犯人")), q["id"]
    wanted = {i for n in state.npcs.values() for i in n.card.get("item_reactions", {})}
    items = {r["item"] for loc in state.locations.values() for r in loc.get("search", []) if r.get("item")}
    assert items <= wanted, items - wanted


def test_ending_scenes_follow_this_playthrough():
    """結局小劇場：每種結局都有一幕；道別的台詞只有做過那條支線才出現；內鬨結局讓被指認的人登場、不透露真兇。"""
    from src.game import _ending, ending_scene_lines
    import src.web as web
    state, _ = setup()
    scenes = state.endings["scenes"]
    assert set(state.endings["endings"]) <= set(scenes)
    for key in state.endings["endings"]:
        state.ending = _ending(state, key, suspect="", volunteer_text="")
        lines = ending_scene_lines(state)
        assert lines and lines[0].get("bg"), key
        assert not any("葛比：" in x["text"] for x in lines)              # 沒做支線：沒人來道別
    state.flags |= {"kids_fed", "levi_got_tea"}
    state.ending = _ending(state, "empty_handed")
    speakers = [x.get("speaker") for x in ending_scene_lines(state)]
    assert "gabi_falco" in speakers and "levi" in speakers and "jean" not in speakers
    # 苦澀結局：依平均好感度二選一
    state.ending = _ending(state, "bitter", volunteer_text="")
    texts = " ".join(x["text"] for x in ending_scene_lines(state))
    assert ("每個人都是自己選的" in texts) != ("還不夠信任彼此" in texts)
    # 被控制結局：知道韓吉的秘密才會提到筆記
    state.ending = _ending(state, "controlled")
    assert "筆記" not in " ".join(x["text"] for x in ending_scene_lines(state))
    state.clues["C08"] = "（測試）"
    assert "筆記" in " ".join(x["text"] for x in ending_scene_lines(state))
    # 內鬨：被指認的人登場，名字代入，不提到真兇
    state.ending = _ending(state, "infighting", suspect="皮克")
    state.ending["suspect_id"] = "pieck"
    lines = ending_scene_lines(state)
    assert "皮克" in lines[0]["text"] and lines[1]["speaker"] == "pieck" and "pieck" in lines[0]["stage"]
    assert not any("馬加特" in x["text"] for x in lines)
    # 伺服器整理後：說話的人都在畫面上
    session = web.Session()
    session.state = state
    sc = session.ending_scene()
    assert "pieck" in sc["cast"] and all(not x["speaker"] or x["speaker"] in x["stage"] for x in sc["lines"])


def test_magath_prompt_hides_truth():
    from src.prompts import build_system_prompt
    state, _ = setup()
    npc = state.npcs["magath"]
    prompt = build_system_prompt(state.world, npc.card, state.player, 100, npc.secret_unlocked)
    assert "絕不承認" in prompt and "貨艙" not in prompt


def test_ending_preview_does_not_touch_the_game():
    """結局預覽：五個結局都看得到（含支線道別台詞），但不改這一局的結局、旗標、線索和時間。"""
    from src.game import preview_endings
    state, _ = setup()
    before = (state.ending, set(state.flags), set(state.clues), state.minutes_used)
    previews = preview_endings(state)
    assert [e["key"] for e, _ in previews] == list(state.endings["endings"])
    assert all(lines for _, lines in previews)
    human = dict((e["key"], lines) for e, lines in previews)["human"]
    assert any(l.get("speaker") == "levi" for l in human)
    infight = dict((e["key"], (e, lines)) for e, lines in previews)["infighting"]
    assert infight[0]["suspect_id"] != state.endings["culprit"] and "{" not in infight[0]["text"]
    assert (state.ending, set(state.flags), set(state.clues), state.minutes_used) == before


def test_ending_preview_without_a_game():
    """還沒開始任何一局也能預覽五個結局（伺服器每次從 data/ 重新組）。"""
    import src.web as web
    session = web.Session()
    session.state = None
    previews = session.ending_previews()
    assert len(previews) == 5 and all(p["scene"] and p["scene"]["lines"] for p in previews)
    assert session.state is None


def test_fate_scene_before_choice():
    """找回脊髓液後先有小劇場；知道韓吉的秘密（C08）才會多出風險的台詞；伺服器只在等待處置時給小劇場和選項。"""
    from src.game import fate_scene_lines
    import src.web as web
    state, _ = setup()
    lines = fate_scene_lines(state)
    assert lines and lines[0]["bg"] and lines[-1]["speaker"] == "hange"
    assert not any("風險" in l["text"] for l in lines)
    state.clues["C08"] = "測試"
    assert any("風險" in l["text"] for l in fate_scene_lines(state))
    session = web.Session()
    assert session.snapshot()["fate_scene"] is None
    session.awaiting_fate = True
    snap = session.snapshot()
    assert snap["fate_scene"]["lines"] and [o["id"] for o in snap["fate_options"]][:2] == ["inject", "volunteers"]
    assert "magath" in snap["fate_scene"]["cast"]


def test_faction_intro_is_public():
    """選角前的派系介紹：每個成員都對得上角色卡，志願兵列出六位預設志願兵，而且不寫案情。"""
    import json
    from src.game import faction_intro
    from src.player import load_recruits
    world, recruits = load_json("data/world.json"), load_recruits()
    intro = faction_intro(world, recruits)
    assert intro and len(intro) == len(world["factions"])
    for raw, f in zip(world["factions"], intro):
        assert f["name"] and f["text"], raw
        assert len([m for m in f["members"] if not m["id"].startswith("recruit-")]) == len(raw.get("members", [])), raw["name"]
    vol = next(f for f in intro if any(m["id"].startswith("recruit-") for m in f["members"]))
    assert [m["name"] for m in vol["members"]] == [r["name"] for r in recruits]
    text = json.dumps(world["factions"], ensure_ascii=False)
    assert not any(w in text for w in ("犯人", "偷", "貨艙", "藏")), "派系介紹不能透露案情"
    ids = {m["id"] for f in intro for m in f["members"]}
    assert "gabi_falco" not in ids, "葛比和法爾克要等找到才出現，介紹裡不列頭像"


def test_guide_uses_real_rules():
    """遊戲指南的數字由程式填入，和實際規則一致。"""
    from src.engine import ACTION_MINUTES, TALK_MINUTES, TALK_TURNS, VOLUNTEER_TALK_MINUTES
    from src.game import guide_steps
    endings = load_json("data/endings.json")
    steps = guide_steps(load_json("data/world.json"), endings)
    assert [x["target"] for x in steps] == ["talk", "move", "clues", "quests", "vol", "accuse"], "導覽依序介紹六個分頁"
    assert all(x["title"] and x["text"] for x in steps)
    assert "05:00" in steps[0]["text"], "第一步就要講時間限制"
    html = open("web/index.html", encoding="utf-8").read()
    assert all(f'data-tab="{x["target"]}"' in html for x in steps), "導覽要框的分頁按鈕都要存在"
    text = "".join(x["text"] for x in steps)
    assert "{" not in text and "}" not in text
    for n in (TALK_MINUTES, VOLUNTEER_TALK_MINUTES, ACTION_MINUTES, TALK_TURNS, endings["min_clues_to_accuse"]):
        assert f"{n} " in text, n
    from src import web
    snap = web.Session().snapshot()
    assert snap["guide"] == steps and snap["factions"]


def test_deadline_warning_once_before_time_runs_out():
    """只剩最後一件 30 分鐘的事時提醒一次去指認；線索夠不夠用不同的話；找回脊髓液後不提醒。"""
    from src.engine import ACTION_MINUTES
    from src.game import deadline_warning
    state, _ = setup()
    assert deadline_warning(state) is None                      # 21:00 還早
    state.minutes_used = state.minutes_left + state.minutes_used - (2 * ACTION_MINUTES - 10)   # 剩 50 分鐘
    assert state.last_chance and not state.time_over
    text = deadline_warning(state)
    assert text and "50" in text and "還不夠" in text, text        # 開局只有 1 條線索
    assert deadline_warning(state) is None                      # 只提醒一次
    state2, _ = setup()
    need = state2.endings["min_clues_to_accuse"]
    for i in range(need):
        state2.clues[f"X{i}"] = "測試線索"
    state2.minutes_used += state2.minutes_left - ACTION_MINUTES  # 剛好剩 30 分鐘
    text2 = deadline_warning(state2)
    assert text2 and "指認" in text2 and "還不夠" not in text2, text2
    state3, _ = setup()
    state3.flags.add("fluid_found")
    state3.minutes_used += state3.minutes_left - ACTION_MINUTES
    assert deadline_warning(state3) is None


def test_deadline_warning_waits_until_talk_ends():
    """網頁版：對話進行中不跳提醒，對話結束才送出 deadline 事件。"""
    from src import web
    from src.engine import ACTION_MINUTES
    session = web.Session()
    if session.state is None:                                    # 沒有存檔角色：用第一位預設志願兵開一局（不存檔）
        session.player = web.player_from_recruit(web.RECRUITS[0]["id"], None, web.RECRUITS)
        session.state = web.new_game(load_json("data/world.json"), session.player)
        session.awaiting_fate = False
    s = session.state
    s.log_path = os.devnull
    s.minutes_used += s.minutes_left - (2 * ACTION_MINUTES - 10)
    session.talking, session.turns_left = "hange", 3
    events = []
    session._after_action(events)
    assert not events
    kinds = [e["kind"] for e in session.end_talk()]
    assert kinds.count("deadline") == 1, kinds
    assert session.snapshot()["last_chance"] is True


def test_public_mode_gives_each_browser_its_own_game():
    """雲端模式：不同局編號各自一局、角色不寫進存檔；編號格式不對就開新的一局；局數有上限。"""
    from src import web
    saved = web.load_saved_player()
    old = (web.PUBLIC, web.MAX_SESSIONS, dict(web.SESSIONS))
    web.PUBLIC, web.MAX_SESSIONS = True, 3
    web.SESSIONS.clear()
    try:
        a, b = "a" * 32, "b" * 32
        sa, sb = web.session_for(a), web.session_for(b)
        assert sa is not sb and web.session_for(a) is sa
        assert sa.state is None, "雲端的新局不能讀到本機存檔的角色"
        assert sa.snapshot()["preview"] is False, "雲端版不能有結局預覽（會看到犯人）"
        sa.create_player({"recruit": web.RECRUITS[0]["id"]})
        sa.state.log_path = os.devnull
        assert sa.state and sb.state is None, "一個人建立角色不影響別人"
        assert web.load_saved_player() == saved, "雲端模式不能寫進 saves/player.json"
        sa.move("port")
        assert sa.location == "port"
        assert web.session_for("../etc") is not sa and len(web.SESSIONS) == 3
        web.session_for("c" * 32)                     # 超過上限：丟掉最久沒動的
        assert len(web.SESSIONS) == 3
    finally:
        web.PUBLIC, web.MAX_SESSIONS = old[0], old[1]
        web.SESSIONS.clear(); web.SESSIONS.update(old[2])
    assert web.HOST == "127.0.0.1" or web.PUBLIC, "本機模式只能綁 127.0.0.1"
    assert web.Handler._cache("image/png").startswith("public") and web.Handler._cache("audio/mpeg").startswith("public")
    assert web.Handler._cache("application/json; charset=utf-8") == "no-cache", "API 不能被快取"
    pkgs = [l.split(">")[0].split("=")[0].strip().lower() for l in open("requirements-cloud.txt", encoding="utf-8")
            if l.strip() and not l.startswith("#")]
    assert pkgs and not {"sentence-transformers", "torch"} & set(pkgs), "雲端套件不能裝 PyTorch（512MB 跑不動）"


def test_prompt_marks_people_player_cannot_find():
    """名單上沒有角色卡的人（萊納、米卡莎、柯尼）要標註找不到，角色才不會叫玩家去問他們；
    找得到的人不標註；葛比和法爾克要等被找到之後才算找得到。"""
    from src.engine import reachable_names
    from src.prompts import build_system_prompt
    from src.volunteers import classmates
    from src.player import load_recruits, player_from_recruit
    recruits = load_recruits()
    player = player_from_recruit(recruits[0]["id"], None, recruits)
    state = new_game(load_json("data/world.json"), player, volunteers=classmates(player, recruits))
    state.log_path = os.devnull
    mark = "對方找不到的地方"

    def line(prompt, name):
        return next(l for l in prompt.splitlines() if l.lstrip("- ・•").startswith(name))

    def prompt():
        return build_system_prompt(state.world, state.npcs["hange"].card, state.player, 50, False,
                                   flags=state.flags, reachable=reachable_names(state))
    p = prompt()
    for name in ("萊納·布朗", "米卡莎·阿卡曼", "柯尼·斯普林格", "葛比·布朗", "法爾克·格萊斯"):
        assert mark in line(p, name), name
    for name in ("皮克·芬格", "提奧·馬加特", "歐良果彭", "阿爾敏·亞魯雷特"):
        assert mark not in line(p, name), name
    vol = next(n for n in state.npcs.values() if n.card.get("volunteer"))
    assert mark not in line(p, vol.card["full_name"]), "同梯志願兵找得到"
    state.flags.add(state.npcs["gabi_falco"].card["requires_flag"])
    assert mark not in line(prompt(), "葛比·布朗"), "找到孩子之後就可以叫玩家去問他們"


def test_campfire_bottle_is_not_a_clue():
    """營火區的空酒瓶只是氣氛描述：顯示一次、不登記成線索、不算進指認門檻；之後再搜就是「沒什麼新發現」。"""
    state, _ = setup()
    before = dict(state.clues)
    first = search(state, "campfire")
    assert any("空酒瓶" in line for line in first) and not any("新線索" in line for line in first)
    assert state.clues == before
    again = search(state, "campfire")
    assert not any("空酒瓶" in line for line in again)


def test_volunteers_point_the_way():
    """同梯志願兵的線索是給玩家指路的（例如紅茶在補給船、孩子往森林去了），一開口就願意說。"""
    cfg = load_json("data/volunteers.json")
    assert cfg["clue_affinity"] <= cfg["base_affinity"]


def test_main_quest_points_the_way():
    """主線提示跟著拿到的線索指路：拿到 C11 → 去問港口附近的人；板車／箱子的線索 → 問港口的人；
    指向補給船的線索夠多 → 去搜貨艙；提示不能提到玩家找不到的人。"""
    from src.game import main_quest
    state, _ = setup()
    first = main_quest(state)["text"]
    assert "韓吉" in first
    state.clues["C11"] = "x"
    assert "港口附近" in main_quest(state)["text"]
    state.clues["C12"] = "x"
    assert "箱子" in main_quest(state)["text"]
    state.clues.update({"C04": "x", "C10": "x"})
    assert "貨艙" in main_quest(state)["text"]
    texts = [s["hint"] for s in load_json("data/quests.json")["main"]["steps"]]
    for name in ("萊納", "米卡莎", "柯尼"):
        assert not any(name in t for t in texts), name


def test_annie_tells_after_horse_is_treated():
    """亞妮有一條公開線索（聽到板車往港口去）：照顧好受傷的馬之後才說；說之前會一直提到受傷的馬（locked_hint）。
    這條線索不是指認證據，也不能說出是誰。"""
    from src.prompts import build_system_prompt
    state, _ = setup()
    annie = state.npcs["annie"].card
    clue = next(c for c in annie["clues"] if c["id"] == "C12")
    assert clue["requires_flag"] == "annie_horse" and "C12" not in state.endings["evidence_clues"]
    assert "馬加特" not in clue["text"]
    before = build_system_prompt(state.world, annie, state.player, 20, False, flags=state.flags)
    assert "C12" not in before and annie["locked_hint"] in before
    state.flags.add("annie_horse")
    after = build_system_prompt(state.world, annie, state.player, 20, False, flags=state.flags)
    assert "C12" in after and annie["locked_hint"] not in after


def test_every_character_gives_the_player_something():
    """每個主要角色（犯人除外）都有線索可以問；每個角色都有「可以問問看」的建議問題，
    還有沒解鎖線索的角色要寫 locked_hint，讓玩家知道怎樣對方才會開口。"""
    import glob
    for f in glob.glob("data/characters/*.json"):
        card = load_json(f)
        assert 2 <= len(card.get("topics", [])) <= 4, card["id"]
        assert all(len(t) <= 24 for t in card["topics"]), card["id"]
        if card["id"] == "magath":
            assert not card.get("clues")
            continue
        assert card.get("clues"), f"{card['id']} 什麼線索都沒有"
        locked = [c for c in card["clues"] if c.get("requires_flag") or c.get("requires_affinity", 0) > card["base_affinity"]]
        if locked:
            assert card.get("locked_hint"), f"{card['id']} 沒寫怎樣才會開口"
    for name in ("萊納", "米卡莎", "柯尼"):
        for f in glob.glob("data/characters/*.json"):
            assert not any(name in t for t in load_json(f)["topics"]), (f, name)


def test_talk_shows_suggested_questions():
    """對話中的快照帶有建議問題（主要角色和同梯志願兵都有），終端機版也會印出來。"""
    from src.volunteers import classmates
    from src.player import load_recruits, player_from_recruit
    recruits = load_recruits()
    player = player_from_recruit(recruits[0]["id"], None, recruits)
    state = new_game(load_json("data/world.json"), player, volunteers=classmates(player, recruits))
    vol = next(n for n in state.npcs.values() if n.card.get("volunteer"))
    assert vol.card["topics"] == load_json("data/volunteers.json")["topics"]
    import inspect
    from src import main, web
    assert "topics" in inspect.getsource(web) and "可以問問看" in inspect.getsource(main)


def test_fetch_quests_say_where_to_search():
    """要去別的地點拿道具的支線，提示要講清楚「到哪裡按搜索這裡」，也要說之前搜過可以再搜。"""
    for q in load_json("data/quests.json")["quests"]:
        for step in q["steps"]:
            if step["after"].startswith("got:"):
                continue                      # 已經拿到道具，提示是交給誰
            if len(q["steps"]) > 1:
                assert "搜索這裡" in step["hint"] and "再搜一次" in step["hint"], q["id"]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"✅ {name}")
    print("全部通過")
