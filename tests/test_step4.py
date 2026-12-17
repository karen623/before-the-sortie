"""第四步測試：志願兵團與圖像生成（模擬 AI、假的生圖服務，不需要任何金鑰）。
執行方式：python -m tests.test_step4"""
import os
import shutil
import tempfile

from src.engine import load_json, talk
from src.game import decide_fate, new_game, npcs_at, suspect_ids
from src.images import (ImageError, ImageWorker, find, load_art, person_name, person_prompt, run_job,
                        static_jobs, translate_appearance, Job)
from src.llm import LLMClient, LLMConfig
from src.prompts import build_system_prompt
from src.player import load_recruits, player_from_recruit
from src.volunteers import VolunteerError, build_cards, classmates, clean, load_config, volunteer_id

FRIEND = {"name": "小悠", "pronoun": "她", "appearance": "短髮、戴圓眼鏡", "origin": "馬萊",
          "class": "技術", "personality": "毒舌", "reason": "想看看海的另一邊"}
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20


def player():
    return load_json("data/player_example.json")


def tmpdir():
    d = tempfile.mkdtemp()
    return d


# ---------- 志願兵團（同梯志願兵） ----------

def me():
    return player_from_recruit("courier")


def setup_me():
    p = me()
    state = new_game(load_json("data/world.json"), p, volunteers=classmates(p, load_recruits()))
    state.log_path = os.devnull
    return state, LLMClient(LLMConfig(mock=True))


def test_classmates_are_the_other_five_recruits():
    """玩家沒選的五位預設志願兵自動成為 NPC；玩家自己不會重複出現。"""
    state, _ = setup_me()
    vols = {nid for nid, n in state.npcs.items() if n.card.get("volunteer")}
    assert vols == {f"vol_{r['id']}" for r in load_recruits() if r["id"] != "courier"} and len(vols) == 5
    assert "vol_courier" not in state.npcs


def test_volunteer_place_and_clue_are_fixed():
    """每位同梯的地點和公開線索照 data/volunteers.json 的 assign，不管玩家選誰都一樣；五個人分在不同地點。"""
    cfg = load_config()
    locs = {l["id"]: l for l in load_json("data/locations.json")}
    a = {c["id"]: c for c in build_cards(classmates(me(), load_recruits()), me(), locs)}
    b = {c["id"]: c for c in build_cards(classmates(player_from_recruit("veteran"), load_recruits()),
                                         player_from_recruit("veteran"), locs)}
    for vid in set(a) & set(b):
        assert a[vid]["location"] == b[vid]["location"] and a[vid]["clues"] == b[vid]["clues"]
    assert len({c["location"] for c in a.values()}) == len(a)
    for rid, plan in cfg["assign"].items():
        assert plan["spot"] in locs and plan["clue"] in {c["id"] for c in cfg["clue_pool"]}, rid


def test_volunteer_becomes_npc_with_public_clue():
    state, llm = setup_me()
    v = state.npcs["vol_scout"]
    assert "vol_scout" in npcs_at(state, v.card["location"])
    same = state.npcs["vol_veteran"].affinity                             # 葛倫和艾瑪同是帕拉迪島出身
    assert same > state.npcs["vol_mechanic"].affinity
    assert "提歐·貝克" in state.world["people"] and "提歐·貝克" not in load_json("data/world.json")["people"]
    clue = v.card["clues"][0]["id"]
    pool = {c["id"] for c in load_config()["clue_pool"]}
    assert clue in pool and clue not in state.endings["evidence_clues"]    # 公開線索，不能當指認證據
    need = load_config()["clue_affinity"]
    v.affinity = need - 10                                                # 還不夠熟：不說
    r = talk(state, llm, "vol_scout", "你今晚有看到什麼奇怪的事嗎？")
    assert r["new_clues"] == []
    v.affinity = need                                                     # 聊熟了才說
    r = talk(state, llm, "vol_scout", "你今晚有看到什麼奇怪的事嗎？")
    assert r["new_clues"] == [clue]


def test_volunteer_never_knows_the_truth():
    locs = {l["id"]: l for l in load_json("data/locations.json")}
    for card in build_cards(classmates(me(), load_recruits()), me(), locs):
        prompt = build_system_prompt(load_json("data/world.json"), card, me(), 90, True)
        for word in ["馬加特偷", "軍糧", "貨艙最深處", "C07"]:
            assert word not in prompt, (card["id"], word)
        assert "同一梯" in prompt and "不是原作人物" in prompt


def test_volunteers_not_suspects_and_dont_change_ending():
    state, _ = setup_me()
    assert "vol_scout" not in suspect_ids(state) and "magath" in suspect_ids(state)
    base = new_game(load_json("data/world.json"), me())
    base.log_path = os.devnull
    for n in state.npcs.values():
        if n.card.get("volunteer"):
            n.affinity = 0                                                # 同梯好感再低也不影響結局
    assert decide_fate(state, "volunteers")["text"] == decide_fate(base, "volunteers")["text"]


def test_other_npcs_know_volunteer_names():
    state, _ = setup_me()
    prompt = build_system_prompt(state.world, state.npcs["jean"].card, state.player, 50, False)
    assert "提歐·貝克" in prompt and "艾瑪·林德" not in state.world["people"]


def test_share_code_feature_is_gone():
    """分享碼與匯入好友已經拿掉：伺服器沒有那些 API，畫面也沒有那些按鈕。"""
    import src.web as web
    html = open("web/index.html", encoding="utf-8").read()
    assert "share_code" not in html and "/api/volunteers" not in html and "匯入好友" not in html
    assert "/api/volunteers" not in open("src/web.py", encoding="utf-8").read()
    assert not hasattr(web.Session, "import_volunteer")


# ---------- 圖像生成 ----------

class FakeImages:
    def __init__(self, data=PNG, error=None):
        self.data, self.error, self.prompts = data, error, []

    def generate(self, prompt, size):
        self.prompts.append(prompt)
        if self.error:
            raise self.error
        return self.data


def test_static_jobs_cover_everything():
    art = load_art()
    names = {(os.path.basename(j.folder), j.name) for j in static_jobs(art)}
    for cid in ["hange", "levi", "armin", "jean", "annie", "pieck", "gabi_falco", "magath", "onyankopon"]:
        assert ("characters", cid) in names, cid
    for loc in load_json("data/locations.json"):
        assert ("locations", loc["id"]) in names, loc["id"]
    for key in load_json("data/endings.json")["endings"]:
        assert ("endings", key) in names, key
    assert all("3D" in j.prompt for j in static_jobs(art))


def test_person_prompt_and_cache_key():
    art = load_art()
    p = person_prompt(FRIEND, art, "short hair, round glasses")
    assert "young woman" in p and "tool belt" in p and "round glasses" in p and "3D" in p
    assert person_name("player", FRIEND) == person_name("player", dict(FRIEND))
    assert person_name("player", FRIEND) != person_name("player", FRIEND | {"appearance": "長髮"})
    assert translate_appearance(LLMClient(LLMConfig(mock=True)), "短髮") == ""   # 模擬模式不翻譯


def test_run_job_saves_and_skips():
    folder = tmpdir()
    try:
        fake = FakeImages()
        job = Job(folder, "x", "prompt", (64, 64), "測試")
        path = run_job(fake, job)
        assert path.endswith("x.png") and find(folder, "x") == path
        run_job(fake, job)
        assert len(fake.prompts) == 1                                     # 已經有圖就不再生
        try:
            run_job(FakeImages(data=b"<html>"), Job(folder, "y", "p", (64, 64), "測試"))
            raise AssertionError("不是圖片應該報錯")
        except ImageError:
            pass
    finally:
        shutil.rmtree(folder)


def test_worker_stops_on_quota():
    folder = tmpdir()
    try:
        worker = ImageWorker(FakeImages(error=ImageError("額度用完", quota=True)))
        worker.submit([Job(folder, f"n{i}", "p", (64, 64), "測試") for i in range(3)])
        worker.thread.join(5)
        assert worker.status() == {"pending": 0, "message": "額度用完"}
        assert ImageWorker(None).status()["message"]                       # 沒有 token 也不會出錯
    finally:
        shutil.rmtree(folder)



def test_web_requires_player_before_game():
    """首頁：沒有角色時不開局；建立角色要經過同樣的檢查，存檔後才開局。"""
    import src.web as web
    folder = tmpdir()
    path = os.path.join(folder, "player.json")
    old = (web.load_saved_player, web.save_player)
    web.load_saved_player = lambda: web_load(path)
    web.save_player = lambda p: web_save(p, path)
    try:
        session = web.Session()
        assert session.state is None
        snap = session.snapshot()
        assert snap["player"] is None and snap["options"]["origins"]
        try:
            session.create_player(FRIEND)                    # 自訂角色（沒有選預設志願兵）不接受
            raise AssertionError("沒選志願兵應該被拒絕")
        except VolunteerError:
            pass
        assert session.state is None and not os.path.exists(path)
        # 只能改性格：送來的名字、出身等一律忽略，以設定檔為準
        session.create_player({"recruit": "medic", "name": "小悠<script>", "origin": "火星", "class": "偵查", "personality": "熱血"})
        assert session.state is not None and session.player["name"] == "娜拉" and session.player["personality"] == "熱血"
        assert session.snapshot()["player"]["origin"] == "馬萊" and session.player["class"] == "醫療"
        # 線索不夠時不能指認，也不花時間
        clock = session.state.clock()
        events = session.do_accuse("magath", ["C01"])
        assert events[0]["kind"] == "error" and session.state.clock() == clock and not session.state.ending
        assert session.snapshot()["accuse_block"]
        # 沒選人（還停在「請選擇……」）也不能指認、不花時間
        events = session.do_accuse("", [])
        assert events[0]["kind"] == "error" and "選擇" in events[0]["text"] and session.state.clock() == clock
    finally:
        web.load_saved_player, web.save_player = old
        shutil.rmtree(folder)


def test_recruits_are_valid_and_selectable():
    """預設志願兵：選項都要是遊戲裡的選項；選了就用他的圖，亂填的編號不算。"""
    import src.web as web
    from src.player import CLASSES, recruit_fields, load_recruits
    recruits = load_recruits()
    assert len(recruits) == 6 and len({r["id"] for r in recruits}) == 6
    for r in recruits:
        assert clean(recruit_fields(r)) == recruit_fields(r), r["id"]   # 通過檢查、不被過濾掉任何字
        assert r["background"] and r["trait"] and r["class"] in CLASSES
    folder = tmpdir()
    path = os.path.join(folder, "player.json")
    old = (web.load_saved_player, web.save_player)
    web.load_saved_player = lambda: web_load(path)
    web.save_player = lambda p: web_save(p, path)
    try:
        session = web.Session()
        opts = session.snapshot()["options"]["recruits"]
        assert all(r["ability"] for r in opts)
        r = recruits[1]
        session.create_player(recruit_fields(r) | {"recruit": r["id"]})
        snap = session.snapshot()
        assert snap["player"]["recruit"] == r["id"] and snap["player"]["class"] == r["class"]
        if opts[1]["figure"]:
            assert snap["player_figure"] == opts[1]["figure"]
        try:
            session.create_player(FRIEND | {"recruit": "../../etc"})
            raise AssertionError("亂填的編號應該被拒絕")
        except VolunteerError:
            pass
        assert session.player["recruit"] == r["id"]
        # 性格不是選項時用他本來的性格
        session.create_player({"recruit": r["id"], "personality": "邪惡"})
        assert session.player["personality"] == r["personality"]
    finally:
        web.load_saved_player, web.save_player = old
        shutil.rmtree(folder)


def test_portrait_shift_is_clamped():
    """立繪左右微調：讀 art.json，超出範圍或亂填時不會讓畫面壞掉。"""
    import src.web as web
    session = web.Session()
    session.art = dict(session.art, portrait_shift={"a": 99, "b": "x", "c": -3})
    assert session.shift("a") == 15 and session.shift("b") == 0 and session.shift("c") == -3 and session.shift("zzz") == 0


def test_every_portrait_has_measured_center():
    """遊戲畫面的立繪都要量過頭的位置（portrait_center），才能置中；超出範圍或亂填時退回正中間。"""
    import src.web as web
    session = web.Session()
    centers = session.art["portrait_center"]
    for n in session.state.npcs:
        assert session.art_id(n) in centers, n
    for r in load_recruits():
        assert f"recruit-{r['id']}" in centers, r["id"]
    session.art = dict(session.art, portrait_center={"a": 7, "b": "x"})
    assert session.center("a") == 1.0 and session.center("b") == 0.5 and session.center("zzz") == 0.5


def test_saved_player_follows_recruit_settings():
    """讀存檔：以 recruits.json 為準（只保留性格）；以前的自訂角色存檔視為沒有角色。"""
    from src.player import load_recruits, normalize_saved
    recruits = load_recruits()
    r = recruits[4]
    old = {"name": "凜", "appearance": "舊的外觀描述", "origin": "希茲尼", "personality": "溫柔", "recruit": r["id"]}
    p = normalize_saved(old)
    assert p["appearance"] == r["appearance"] and p["personality"] == "溫柔" and p["name"] == r["name"]
    assert normalize_saved(load_json("data/player_example.json")) is None       # 自訂角色
    assert normalize_saved({"recruit": "../x"}) is None and normalize_saved(None) is None


def test_home_scene_layers_fit_the_picture():
    """首頁動態背景：巨人圖層要落在背景圖裡；有空背景才會走動；設定壞掉或沒有圖時就不放，首頁照常能用。"""
    import src.web as web
    session = web.Session()
    scene = session.home_scene()
    for t in scene["titans"]:
        assert t["src"].startswith("/img/locations/home-titan-")
        assert 0 <= t["x"] and 0 <= t["y"] and t["x"] + t["w"] <= 100 and t["y"] + t["h"] <= 100, t
        assert (t["walk"] is not None) == bool(scene["base"])
    art = session.art
    session.art = {**art, "home_scene": {**art["home_scene"], "enabled": False}}
    assert session.home_scene() == {"base": None, "titans": []}     # 關掉：巨人留在 home.jpg 上不動
    art = {**art, "home_scene": {**art["home_scene"], "enabled": True}}
    session.art = art
    if session.scene_image("locations", "home"):
        assert session.home_scene()["titans"]                     # 打開：有巨人圖層
    session.art = {**art, "home_scene": {"titans": [{"img": "home-titan-1", "box": [0, 0, 1, 1]}]}}
    assert session.home_scene()["titans"] == []                     # 缺 image_size
    session.art = {**art, "home_scene": {"image_size": [10, 10], "titans": [{"img": "不存在", "box": [0, 0, 1, 1]},
                                                                           {"img": "home-titan-1", "box": "壞掉"}]}}
    assert session.home_scene()["titans"] == []
    session.art = {**art, "home_scene": {"image_size": [10, 10], "titans": [{"img": "home-titan-1", "box": [0, 0, 1, 1],
                                                                            "walk": {"dx": 999, "secs": 1}}]}}
    walk = session.home_scene()["titans"][0]["walk"]
    assert walk is None                                              # 沒有空背景：只能原地搖晃
    session.art = {**art, "home_scene": {**art["home_scene"], "titans": [{"img": "home-titan-1", "box": [0, 0, 1, 1],
                                                                        "walk": {"dx": 999, "secs": 1}}]}}
    walk = session.home_scene()["titans"][0]["walk"]
    if session.home_scene()["base"]:
        assert walk["dx"] == 20 and walk["secs"] == 10                 # 數值會被限制在合理範圍


def test_opening_scene_is_public_and_shown_on_home():
    """開場小劇場：登場角色都要存在、台詞不能透露真相；旁白沒有名字；說話的人一定站在畫面上。"""
    import src.web as web
    scene = load_json("data/world.json")["opening_scene"]
    ids = {x.get("speaker") for x in scene["lines"]} | {i for x in scene["lines"] for i in x.get("stage", [])}
    ids.discard(None)
    for cid in ids:
        assert os.path.exists(f"data/characters/{cid}.json"), cid
    assert "magath" not in ids                                  # 犯人不在開場登場，避免說溜嘴
    for line in scene["lines"]:
        assert line["text"] and not any(w in line["text"] for w in ("馬加特", "貨艙", "犯人是", "補給船")), line
    snap = web.Session().snapshot()["opening"]
    assert len(snap["lines"]) == len(scene["lines"]) and set(snap["cast"]) == ids
    for x, y in zip(snap["lines"], scene["lines"]):
        assert bool(x["who"]) != bool(y.get("narration"))
        assert not x["speaker"] or x["speaker"] in x["stage"]
    assert snap["lines"][1]["stage"] == snap["lines"][0]["stage"]    # 沒寫 stage 就沿用上一句
    # 表情立繪：寫了 look 就換圖並沿用；圖不存在的 look 一律忽略；寫 normal 換回原圖
    for x, y in zip(snap["lines"], scene["lines"]):
        if y.get("look") and y["look"] != "normal":
            assert x["looks"].get(y["speaker"]) == y["look"], y
            assert y["look"] in snap["cast"][y["speaker"]]["looks"]
    session = web.Session()
    sc = session.vn_scene([{"speaker": "armin", "text": "甲"}, {"speaker": "armin", "look": "think", "text": "乙"},
                           {"speaker": "hange", "text": "丙"}, {"speaker": "armin", "look": "normal", "text": "丁"},
                           {"speaker": "armin", "look": "no_such_face", "text": "戊"}, {"speaker": "armin", "look": "../x", "text": "己"}])
    assert [x["looks"] for x in sc["lines"]] == [{}, {"armin": "think"}, {"armin": "think"}, {}, {}, {}]
    assert set(sc["cast"]["armin"]["looks"]) == {"think"}
    # 有小劇場專用立繪（<id>-scene）時優先使用
    if session.figure("hange-scene"):
        assert "hange-scene" in snap["cast"]["hange"]["figure"]


def test_prologue_is_public_and_shown_on_home():
    """前情提要：每頁都有標題和內容、背景是存在的地點；只寫大家都知道的事，不能出現犯人或藏匿處。"""
    import src.web as web
    world = load_json("data/world.json")
    places = {loc["id"] for loc in load_json("data/locations.json")} | {"home"}
    slides = world["prologue"]
    assert 3 <= len(slides) <= 8
    for x in slides:
        assert x["title"] and x["lines"] and x["bg"] in places, x
        text = x["title"] + "".join(x["lines"])
        assert not any(w in text for w in ("馬加特", "貨艙", "犯人是")), text
    snap = web.Session().snapshot()
    assert [x["title"] for x in snap["prologue"]] == [x["title"] for x in slides]
    assert all(x["image"] is None or x["image"].startswith("/img/locations/") for x in snap["prologue"])


def web_load(path):
    from src.player import load_saved_player
    return load_saved_player(path)


def web_save(player, path):
    from src.player import save_player
    save_player(player, path)



if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"✅ {name}")
    print("全部通過")
