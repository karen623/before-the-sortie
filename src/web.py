"""網頁版：一個畫面玩完整局。只用 Python 內建模組，不需另外安裝。

執行：python -m src.web    然後打開 http://localhost:8000
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .engine import TALK_TURNS, load_json, talk
from .game import (accuse, accuse_block, add_volunteers, deadline_warning, decide_fate, ending_scene_lines, faction_intro,
                   fate_options, fate_scene_lines, give_items, guide_steps, hidden_quest_count, main_quest, new_game, npcs_at,
                   preview_endings, quest_list, search, suspect_ids, time_up)
from .images import (PERSONAL_DIR, STATIC_DIR, ImageWorker, client_from_env, find, load_art,
                     person_name, static_jobs)
from .llm import LLMClient, load_config
from .memory import load_embedder
from .player import (CLASSES, ORIGINS, PERSONALITIES, PRONOUNS, load_recruits, load_saved_player, normalize_saved,
                     player_from_recruit, save_player)
from .volunteers import VolunteerError, classmates, clean, volunteer_id

PORT = int(os.getenv("PORT", "8000"))   # 預設 8000；同時開兩個時可以用 PORT=8001
# 雲端模式（PUBLIC=1，部署到 Render 時用）：每個瀏覽器各自一局、角色只存在記憶體、對外開放連線。
# 本機玩一律只綁 127.0.0.1，整台伺服器一局，角色存在 saves/player.json。
PUBLIC = os.getenv("PUBLIC") == "1"
HOST = (os.getenv("HOST") or "0.0.0.0") if PUBLIC else "127.0.0.1"   # 雲端模式在本機測試時可用 HOST=127.0.0.1
MAX_SESSIONS = int(os.getenv("MAX_SESSIONS", "60"))   # 雲端同時保留的局數，滿了就丟掉最久沒動的
SESSION_IDLE = 3 * 60 * 60                           # 雲端：一局超過 3 小時沒動就清掉
SESSION_ID = re.compile(r"^[0-9a-f]{32}$")            # 瀏覽器自己產生的局編號（存在 localStorage，用 X-Session 標頭送來）
MAX_BODY = 16 * 1024                                  # 一次請求最多 16KB
MAX_SAY = 200                                         # 玩家一句話最多 200 字
ROOT = Path(__file__).resolve().parent.parent
INDEX = ROOT / "web" / "index.html"
STATIC_IMG = re.compile(r"^/img/(characters|locations|endings|ui)/([\w-]+\.(?:png|jpg|webp|mp4))$")
PERSONAL_IMG = re.compile(r"^/myimg/([\w-]+\.(?:png|jpg|webp))$")
AUDIO = re.compile(r"^/audio/([\w-]+\.mp3)$")    # 背景音樂：web/audio/bgm.mp3、bgm-2.mp3 輪流播放
IMG_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".webp": "image/webp", ".mp4": "video/mp4", ".mp3": "audio/mpeg"}
CHARS = os.path.join(STATIC_DIR, "characters")
TURNAROUND = "-turnaround"     # 多角度設定圖（正面、側面、背面……排成一列），畫面上的立繪取第一格（正面）


def _url(path: str | None, prefix: str) -> str | None:
    """把圖檔路徑轉成網址；加上修改時間，重新生成後瀏覽器才會換圖。"""
    if not path:
        return None
    return f"{prefix}{os.path.basename(path)}?v={int(os.path.getmtime(path))}"


RECRUITS = load_recruits()
WORLD = load_json("data/world.json")
PLAYER_OPTIONS = {               # 首頁建立角色的選項（和終端機版相同）
    "pronouns": PRONOUNS, "origins": ORIGINS, "personalities": PERSONALITIES,
    "classes": [{"id": k, "desc": v} for k, v in CLASSES.items()],
}


_SHARED: dict = {}
_SHARED_LOCK = threading.Lock()


def shared() -> dict:
    """所有局共用、只載入一次的東西：LLM 連線、畫風設定、生圖工作、記憶模型（E5 約 470MB，不能每局各載一份）。"""
    with _SHARED_LOCK:
        if not _SHARED:
            art = load_art()
            images = ImageWorker(client_from_env())
            images.submit(static_jobs(art))
            print("載入長期記憶模型中……")
            _SHARED.update(llm=LLMClient(load_config()), art=art, images=images, embedder=load_embedder())   # LLMClient 也會讀入 .env
        return _SHARED


class Session:
    """一局遊戲。本機模式整個伺服器只有一局（角色存在 saves/player.json）；
    雲端模式每個瀏覽器各一局（persist=False：角色只放在記憶體，不寫進存檔）。按「重新開始」就重開。"""

    def __init__(self, persist: bool = True):
        self.lock = threading.Lock()
        self.persist = persist
        self.saved_player: dict | None = None     # 雲端模式的角色（不存檔）
        self.last_used = time.time()
        res = shared()
        self.llm, self.art, self.images, self.embedder = res["llm"], res["art"], res["images"], res["embedder"]
        self.reset()

    def reset(self):
        saved = load_saved_player() if self.persist else self.saved_player
        self.player = normalize_saved(saved, RECRUITS)   # 不是預設志願兵的舊存檔：回首頁重新選
        self.volunteers = classmates(self.player, RECRUITS) if self.player else []   # 同梯志願兵：玩家沒選的其他人
        self.talking = None
        if not self.player:          # 還沒建立角色：先停在首頁，不開局
            self.state = None
            return
        self.state = new_game(load_json("data/world.json"), self.player, embedder=self.embedder,
                              volunteers=self.volunteers)
        self.location = "medical"
        self.talking = None          # 正在對話的角色 id
        self.turns_left = 0
        self.awaiting_fate = False

    # ---- 圖片 ----
    def art_id(self, npc_id: str) -> str:
        """角色圖的檔名：同梯志願兵用預設志願兵的圖（recruit-<id>），其他角色用自己的 id。"""
        npc = self.state.npcs.get(npc_id) if self.state else None
        return f"recruit-{npc.card['recruit']}" if npc and npc.card.get("recruit") else npc_id

    def avatar(self, npc_id: str) -> str | None:
        # 頭像優先用裁好的臉（<id>-face.png，用 tools/portrait.swift 做），沒有才用整張角色圖
        art = self.art_id(npc_id)
        return _url(find(CHARS, art + "-face") or find(CHARS, art), "/img/characters/")

    def figure(self, char_id: str) -> str | None:
        """右邊大張立繪用的全身圖：優先用多角度設定圖，其次一般角色圖。"""
        turn = find(CHARS, char_id + TURNAROUND)
        url = _url(turn or find(CHARS, char_id), "/img/characters/")
        return url

    def scene_video(self, key: str) -> str | None:
        path = os.path.join(STATIC_DIR, "locations", key + ".mp4")
        return _url(path if os.path.exists(path) else None, "/img/locations/")

    def zoom(self, char_id: str) -> float:
        """立繪縮放倍數（data/art.json 的 portrait_zoom，以畫面高度為準）：
        大於 1 是全身圖放大後只露出上半身；小於 1 是本來就只有半身的小圖，貼齊畫面底部顯示。"""
        try:
            return max(0.5, min(3.0, float(self.art.get("portrait_zoom", {}).get(char_id, 1))))
        except (TypeError, ValueError):
            return 1.0

    def center(self, char_id: str) -> float:
        """立繪裡頭的水平位置（data/art.json 的 portrait_center，0～1），畫面用來把頭置中；沒量過就當正中間。"""
        try:
            return max(0.0, min(1.0, float(self.art.get("portrait_center", {}).get(char_id, 0.5))))
        except (TypeError, ValueError):
            return 0.5

    def shift(self, char_id: str) -> float:
        """遊戲畫面立繪的左右微調（data/art.json 的 portrait_shift，畫面寬的百分比，正數往右）。"""
        try:
            return max(-15.0, min(15.0, float(self.art.get("portrait_shift", {}).get(char_id, 0))))
        except (TypeError, ValueError):
            return 0.0

    def home_image(self) -> str | None:
        """首頁背景：web/img/locations/home.jpg（或 png／webp），沒有就用醫療帳篷。"""
        return self.scene_image("locations", "home") or self.scene_image("locations", "medical")

    def opening_scene(self) -> dict | None:
        """首頁的開場小劇場（data/world.json 的 opening_scene）。"""
        conf = WORLD.get("opening_scene")
        if not isinstance(conf, dict) or not conf.get("lines"):
            return None
        lines = list(conf["lines"])
        lines[0] = dict(lines[0], bg=lines[0].get("bg", conf.get("bg")))
        return self.vn_scene(lines)

    def ending_scene(self) -> dict | None:
        """結局小劇場：要播哪些句子由 game.ending_scene_lines 依這一局的狀態決定。"""
        lines = ending_scene_lines(self.state) if self.state else []
        return self.vn_scene(lines) if lines else None

    def ending_previews(self) -> list:
        """結局預覽（標題畫面的按鈕或網址加 #endings）：五個結局的結局畫面和小劇場。
        每次都從 data/ 重新讀角色卡、結局和圖像設定，另外開一局暫時的（不存檔、不寫紀錄），
        所以不用玩、不用重開伺服器，改完 JSON 重新整理就看得到；也不影響目前這一局。"""
        world = load_json("data/world.json")
        temp = new_game(world, self.player or player_from_recruit(RECRUITS[0]["id"], None, RECRUITS))
        art = self.art
        try:
            self.art = load_art()
            return [{"ending": dict(e, image=self.scene_image("endings", e["key"])), "scene": self.vn_scene(lines) if lines else None}
                    for e, lines in preview_endings(temp)]
        finally:
            self.art = art

    def vn_scene(self, raw: list) -> dict:
        """把劇本整理成畫面要的格式：登場角色的立繪和名字、每句的說話者、站位（stage 沒寫就沿用上一句）、背景。
        說話的人一定站在畫面上；角色卡不存在的 id 一律略過。"""
        cards: dict = {}

        def card(cid: str) -> dict:
            if cid not in cards:
                ok = re.fullmatch(r"\w+", cid) and os.path.exists(f"data/characters/{cid}.json")
                cards[cid] = load_json(f"data/characters/{cid}.json") if ok else {}
            return cards[cid]

        lines, stage, looks = [], [], {}
        variants: dict = {}      # 角色 id → {look: {figure, zoom}}，表情立繪
        for line in raw:
            if isinstance(line.get("stage"), list):
                stage = [str(x) for x in line["stage"] if card(str(x))]
            who = "" if line.get("narration") else str(line.get("speaker", ""))
            if who and not card(who):
                who = ""
            if who and who not in stage:
                stage = stage + [who]
            look = str(line.get("look", ""))
            if who and look == "normal":
                looks.pop(who, None)
            elif who and re.fullmatch(r"\w+", look) and self.figure(f"{who}-{look}"):
                looks[who] = look
                variants.setdefault(who, {})[look] = {"figure": self.figure(f"{who}-{look}"), "zoom": self.zoom(f"{who}-{look}"),
                                                         "center": self.center(f"{who}-{look}")}
            bg = self.scene_image("locations", str(line["bg"])) if line.get("bg") else None
            lines.append({"speaker": who, "who": card(who).get("name", "") if who else "", "stage": list(stage),
                          "text": str(line.get("text", "")), "fx": str(line.get("fx", "")),
                          "looks": {cid: looks[cid] for cid in stage if cid in looks},
                          "bg": bg if bg and not bg.endswith(".mp4") else None})
        def base(cid: str) -> str:   # 小劇場專用立繪 <id>-scene 優先，沒有就用遊戲畫面那張
            return cid + "-scene" if self.figure(cid + "-scene") else cid
        cast = {cid: {"name": c.get("name", ""), "figure": self.figure(base(cid)), "zoom": self.zoom(base(cid)),
                     "center": self.center(base(cid)), "looks": variants.get(cid, {})}
                for cid, c in cards.items() if c}
        return {"bg": lines[0]["bg"] if lines else None, "cast": cast, "lines": lines}

    def prologue(self) -> list:
        """首頁的前情提要（data/world.json 的 prologue），每頁附上地點背景圖；影片背景不適合當投影片，就不放圖。"""
        slides = []
        for slide in WORLD.get("prologue", []):
            url = self.scene_image("locations", str(slide.get("bg", "")))
            slides.append({"title": str(slide.get("title", "")), "lines": [str(x) for x in slide.get("lines", [])],
                           "image": url if url and not url.endswith(".mp4") else None})
        return slides

    def factions(self) -> list:
        """建立角色前的派系介紹，成員附上頭像（角色的臉；志願兵用預設志願兵的臉）。"""
        out = faction_intro(load_json("data/world.json"), RECRUITS)
        for f in out:
            for m in f["members"]:
                m["avatar"] = _url(find(CHARS, m["id"] + "-face") or find(CHARS, m["id"]), "/img/characters/")
        return out

    def guide(self) -> list:
        """遊戲畫面的遊戲指南，規則數值由程式填入。"""
        return guide_steps(load_json("data/world.json"), load_json("data/endings.json"))

    def home_scene(self) -> dict:
        """首頁動態背景：沒有巨人的底圖＋巨人圖層（位置換算成原圖的百分比）。只有用 home 背景、而且圖檔都在時才有。
        有底圖時巨人沿 walk 路線走動；沒有底圖時只能原地搖晃（不然會露出原圖上的巨人）。"""
        empty = {"base": None, "titans": []}
        if not self.scene_image("locations", "home"):
            return empty
        conf = self.art.get("home_scene", {})
        if conf.get("enabled") is False:          # 關掉時巨人就是 home.jpg 上靜止的樣子
            return empty
        try:
            iw, ih = (float(v) for v in conf["image_size"])
        except (KeyError, TypeError, ValueError):
            return empty
        base = self.scene_image("locations", str(conf.get("base", ""))) if conf.get("base") else None
        if base and base.endswith(".mp4"):
            base = None
        titans = []
        for t in conf.get("titans", []):
            url = self.scene_image("locations", str(t.get("img", "")))
            try:
                x, y, w, h = (float(v) for v in t["box"])
                walk = t.get("walk") or {}
                route = {"dx": max(-20.0, min(20.0, float(walk.get("dx", 0)))), "dy": max(-20.0, min(20.0, float(walk.get("dy", 0)))),
                         "scale": max(0.5, min(1.5, float(walk.get("scale", 1)))), "secs": max(10.0, min(600.0, float(walk.get("secs", 60))))}
            except (KeyError, TypeError, ValueError):
                continue
            if url:
                titans.append({"src": url, "x": round(x / iw * 100, 3), "y": round(y / ih * 100, 3),
                               "w": round(w / iw * 100, 3), "h": round(h / ih * 100, 3),
                               "walk": route if base else None, "shadow": bool(t.get("shadow"))})
        return {"base": base, "titans": titans}

    def scene_image(self, kind: str, key: str) -> str | None:
        return _url(find(os.path.join(STATIC_DIR, kind), key), f"/img/{kind}/")

    # ---- 回傳給畫面的狀態 ----
    def options(self) -> dict:
        """首頁建立角色的選項，加上預設志願兵（附立繪、頭像和兵科能力說明）。"""
        recruits = [{**r, "ability": CLASSES.get(r["class"], ""), "figure": self.figure("recruit-" + r["id"]),
                     "face": _url(find(CHARS, f"recruit-{r['id']}-face"), "/img/characters/")} for r in RECRUITS]
        return {**PLAYER_OPTIONS, "recruits": recruits}

    def player_look(self) -> str:
        """玩家的立繪 id：選了預設志願兵就用他的圖；自訂角色要放 web/img/characters/player.png 才有立繪，沒有就只顯示名字。"""
        rid = self.player.get("recruit") if self.player else None
        if rid and self.figure("recruit-" + rid):
            return "recruit-" + rid
        return "player"

    def player_avatar(self) -> str | None:
        """玩家頭像：預設志願兵用畫好的臉；自訂角色用生成的頭像（個人資料，在 saves/img/）。"""
        look = self.player_look()
        if look != "player":
            return _url(find(CHARS, look + "-face"), "/img/characters/")
        return _url(find(PERSONAL_DIR, person_name("player", self.player)), "/myimg/")

    def create_player(self, data: dict) -> list:
        """首頁建立角色：只能從預設志願兵裡選（編號必須在 recruits.json 裡），玩家只能改性格；
        其他欄位一律用設定檔的內容，送來的名字、出身等全部忽略。存檔後重新開局。"""
        player = player_from_recruit(data.get("recruit"), data.get("personality"), RECRUITS)
        if not player:
            raise VolunteerError("請先選擇一位志願兵。")
        player = clean(player) | {"recruit": player["recruit"]}
        if self.persist:
            save_player(player)
        else:
            self.saved_player = player
        self.reset()
        return [{"kind": "system", "text": f"🪖 志願兵{player['name']}報到。"}]

    def snapshot(self, events=None) -> dict:
        s = self.state
        if s is None:                # 首頁：只回傳建立角色需要的選項
            return {"player": None, "options": self.options(), "home_image": self.home_image(), "home_scene": self.home_scene(), "prologue": self.prologue(), "opening": self.opening_scene(),
                    "factions": self.factions(), "guide": self.guide(),
                    "images": self.images.status(), "preview": not PUBLIC, "events": events or []}
        return {
            "player": s.player,
            "options": self.options(),
            "home_image": self.home_image(), "home_scene": self.home_scene(), "prologue": self.prologue(), "opening": self.opening_scene(),
            "factions": self.factions(), "guide": self.guide(),
            "player_avatar": self.player_avatar(),
            # 玩家的立繪：預設志願兵的圖；自訂角色可放 web/img/characters/player.png
            "player_figure": self.figure(self.player_look()),
            "player_zoom": self.zoom(self.player_look()),
            "player_center": self.center(self.player_look()),
            "clock": s.clock(),
            "actions_left": s.actions_left,
            "time_left": s.time_left(),
            "location": self.location,
            "locations": [{"id": k, "name": v["name"]} for k, v in s.locations.items()],
            "location_desc": s.locations[self.location]["description"],
            "location_image": self.scene_image("locations", self.location),
            "location_video": self.scene_video(self.location),
            "people": [{"id": n, "name": s.npcs[n].card["name"], "full_name": s.npcs[n].card.get("full_name", s.npcs[n].card["name"]),
                        "affinity": s.npcs[n].affinity,
                        "avatar": self.avatar(n), "figure": self.figure(self.art_id(n)),
                        "zoom": self.zoom(self.art_id(n)), "shift": self.shift(self.art_id(n)),
                        "center": self.center(self.art_id(n)),
                        "talk_minutes": s.talk_minutes(n),
                        # 資料卡的「身分」和「派系」：角色卡的公開職稱與陣營（同梯志願兵是兵科和「志願兵」）
                        "rank": s.npcs[n].card.get("rank", ""),
                        "faction": s.npcs[n].card.get("faction", ""),
                        "volunteer": bool(s.npcs[n].card.get("volunteer"))}
                       for n in npcs_at(s, self.location)],
            "talking": self.talking and {"id": self.talking, "name": s.npcs[self.talking].card["name"],
                                         "turns_left": self.turns_left, "avatar": self.avatar(self.talking),
                                         # 「可以問問看」：角色卡寫好的建議問題，只是幫玩家開頭，不影響規則
                                         "topics": s.npcs[self.talking].card.get("topics", [])},
            "clues": [{"id": k, "text": v, "from": s.clue_from.get(k, "")}
                      for k, v in s.clues.items()],   # 依取得的先後順序
            "items": s.items,
            "quests": quest_list(s),     # 支線任務：進度由伺服器依旗標判定
            "main_quest": main_quest(s),
            "quests_hidden": hidden_quest_count(s),
            "fluid_found": "fluid_found" in s.flags,
            "suspects": [{"id": n, "name": s.npcs[n].card["name"]} for n in suspect_ids(s)],
            "accuse_block": accuse_block(s),
            "last_chance": s.last_chance and "fluid_found" not in s.flags,   # 剩下的時間只夠最後一件事（剩餘時間變成警示色）         # 不能指認的原因（可以指認時是 None）
            "fate_options": [{"id": k, "label": v} for k, v in fate_options(s)] if self.awaiting_fate else None,
            "fate_scene": self.vn_scene(fate_scene_lines(s)) if self.awaiting_fate and fate_scene_lines(s) else None,
            "ending": s.ending and dict(s.ending, image=self.scene_image("endings", s.ending["key"])),
            "ending_scene": self.ending_scene(),     # 結局畫面之前先播的小劇場
            # 同梯志願兵：在哪裡、聊得多熟、是不是已經說出他知道的事（都由伺服器判定）
            "volunteers": [{"id": volunteer_id(v), "name": v["full_name"],
                            "detail": f"{v['origin']}｜{v['class']}兵｜{v['personality']}",
                            "location": s.npcs[volunteer_id(v)].card["location"],
                            "where": s.locations[s.npcs[volunteer_id(v)].card["location"]]["name"],
                            "affinity": s.npcs[volunteer_id(v)].affinity,
                            "told": all(c["id"] in s.clues for c in s.npcs[volunteer_id(v)].card["clues"]),
                            "avatar": self.avatar(volunteer_id(v))}
                           for v in self.volunteers if volunteer_id(v) in s.npcs],
            "images": self.images.status(),
            "preview": not PUBLIC,                  # 結局預覽是開發用的，雲端版不給玩家看（會看到犯人是誰）
            "events": events or [],
        }

    def _after_action(self, events: list):
        """每次花掉行動後檢查時間是否用完。"""
        s = self.state
        if s.ending or self.awaiting_fate:
            return
        if self.talking and self.turns_left > 0:
            return
        if not s.time_over:
            warn = deadline_warning(s)     # 只剩最後一件事的時間：提醒去指認（畫面會跳出提醒視窗）
            if warn:
                events.append({"kind": "deadline", "text": warn})
            return
        events.append({"kind": "system", "text": "⏰ 05:00，飛艇的引擎聲響起……"})
        if time_up(s) is None:
            self.awaiting_fate = True
            events.append({"kind": "system", "text": "💉 脊髓液找回來了。出發前，你要怎麼處置它？"})

    # ---- 各種動作 ----
    def move(self, loc: str):
        if loc in self.state.locations and not self.talking:
            self.location = loc
        return []

    def start_talk(self, npc_id: str):
        s = self.state
        if self.talking or npc_id not in npcs_at(s, self.location):
            return [{"kind": "system", "text": "現在不能和這個人談話。"}]
        minutes = s.talk_minutes(npc_id)
        if not s.spend_action(minutes):
            return [{"kind": "system", "text": "時間已經不夠了。"}]
        self.talking, self.turns_left = npc_id, TALK_TURNS
        name = s.npcs[npc_id].card["name"]
        events = [{"kind": "system", "text": f"—— 你走向{name}。（最多 {TALK_TURNS} 句，{minutes} 分鐘）"}]
        events += [{"kind": "gift", "text": m} for m in give_items(s, npc_id)]
        return events

    def say(self, text: str):
        if not self.talking or not text.strip():
            return []
        s = self.state
        text = text.strip()[:MAX_SAY]
        r = talk(s, self.llm, self.talking, text, s.player.get("personality"))   # 語氣一律用角色的性格
        self.turns_left -= 1
        name = s.npcs[self.talking].card["name"]
        events = [{"kind": "player", "text": text.strip()},
                  {"kind": "npc", "name": name, "emotion": r["emotion"], "text": r["reply"],
                   "affinity": [r["affinity_before"], r["affinity_after"]], "npc": self.talking}]
        events += [{"kind": "clue", "text": f"🔎 取得新線索（{s.clue_from.get(cid, '')}）：{s.clues[cid]}"} for cid in r["new_clues"]]
        if self.turns_left <= 0:
            events += self.end_talk()
        return events

    def end_talk(self):
        if not self.talking:
            return []
        name = self.state.npcs[self.talking].card["name"]
        self.talking, self.turns_left = None, 0
        events = [{"kind": "system", "text": f"—— 你離開了{name}身邊。"}]
        self._after_action(events)
        return events

    def do_search(self):
        if self.talking:
            return []
        if not self.state.spend_action():
            return [{"kind": "system", "text": "時間已經不夠了。"}]
        kind = lambda line: ("gift" if line.startswith(("📋", "✅")) else    # 支線任務的進度
                             "clue" if "線索" in line or "🎒" in line else "system")
        events = [{"kind": kind(line), "text": line} for line in search(self.state, self.location)]
        self._after_action(events)
        return events

    def do_accuse(self, suspect: str, evidence: list[str]):
        s = self.state
        if self.talking or s.ending or self.awaiting_fate:
            return []
        if suspect not in suspect_ids(s):
            return [{"kind": "error", "text": "請先選擇要指認的人。"}]
        blocked = accuse_block(s)
        if blocked:                       # 線索不夠：不花時間，直接告訴玩家
            return [{"kind": "error", "text": blocked}]
        if not s.spend_action():
            return [{"kind": "system", "text": "時間已經不夠了。"}]
        result = accuse(s, suspect, evidence)
        events = [{"kind": "system", "text": result["text"]}]
        if result["status"] == "correct":
            self.awaiting_fate = True
            events.append({"kind": "system", "text": "💉 脊髓液找回來了。出發前，你要怎麼處置它？"})
        else:
            self._after_action(events)
        return events

    def choose_fate(self, choice: str):
        if not self.awaiting_fate:
            return []
        decide_fate(self.state, choice)
        self.awaiting_fate = False
        return []

SESSION: Session | None = None          # 本機模式唯一的一局
SESSIONS: dict = {}                     # 雲端模式：局編號 → Session
_SESSIONS_LOCK = threading.Lock()


def session_for(sid: str | None) -> Session:
    """找出這個請求的那一局。本機模式只有一局；雲端模式依瀏覽器送來的局編號，沒有就開新的一局。"""
    if not PUBLIC:
        return SESSION
    now = time.time()
    with _SESSIONS_LOCK:
        for old in [k for k, v in SESSIONS.items() if now - v.last_used > SESSION_IDLE]:   # 很久沒動的局清掉
            del SESSIONS[old]
        if not sid or not SESSION_ID.match(sid):
            sid = os.urandom(16).hex()      # 編號不合格式：給一個不會撞到別人的新編號（這種請求通常是直接打 API）
        if sid not in SESSIONS:
            if len(SESSIONS) >= MAX_SESSIONS:
                del SESSIONS[min(SESSIONS, key=lambda k: SESSIONS[k].last_used)]
            SESSIONS[sid] = Session(persist=False)
        sess = SESSIONS[sid]
        sess.last_used = now
        return sess


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, body: bytes, ctype: str):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", self._cache(ctype))
        self.end_headers()
        self.wfile.write(body)

    @staticmethod
    def _cache(ctype: str) -> str:
        """圖片、影片、音樂讓瀏覽器快取一天（圖片網址自帶版本號，換圖會換網址），雲端版才不會每次都重新下載、用掉流量；
        網頁和 API 一律 no-cache，改了程式重新整理就生效。"""
        return "public, max-age=86400" if ctype.startswith(("image/", "video/", "audio/")) else "no-cache"

    def _json(self, data: dict):
        self._send(200, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _file(self, path: Path):
        if not path.is_file():
            self._send(404, b"not found", "text/plain")
            return
        data, ctype = path.read_bytes(), IMG_TYPES[path.suffix]
        m = re.match(r"bytes=(\d*)-(\d*)$", self.headers.get("Range") or "")
        if not m or not (m.group(1) or m.group(2)):
            self._send(200, data, ctype)
            return
        # 影片需要分段讀取（Range），瀏覽器才能順利播放和循環
        size = len(data)
        if m.group(1):
            start, end = int(m.group(1)), min(int(m.group(2) or size - 1), size - 1)
        else:
            start, end = max(size - int(m.group(2)), 0), size - 1
        if start > end or start >= size:
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{size}")
            self.end_headers()
            return
        self.send_response(206)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", self._cache(ctype))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Content-Length", str(end - start + 1))
        self.end_headers()
        self.wfile.write(data[start:end + 1])

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            self._send(200, INDEX.read_bytes(), "text/html; charset=utf-8")
        elif path == "/api/state":
            sess = self._session()
            with sess.lock:
                self._json(sess.snapshot())
        elif path == "/api/endings" and not PUBLIC:
            sess = self._session()
            with sess.lock:
                self._json({"endings": sess.ending_previews()})
        elif m := STATIC_IMG.match(path):              # 檔名用正規表示式限制，不能用 ../ 跑出資料夾
            self._file(ROOT / STATIC_DIR / m.group(1) / m.group(2))
        elif (m := PERSONAL_IMG.match(path)) and not PUBLIC:   # 個人圖片只給本機看
            self._file(ROOT / PERSONAL_DIR / m.group(1))
        elif m := AUDIO.match(path):
            self._file(ROOT / "web" / "audio" / m.group(1))
        else:
            self._send(404, b"not found", "text/plain")

    def _session(self) -> Session:
        return session_for(self.headers.get("X-Session"))

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            self._send(413, b"too large", "text/plain")
            return
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            body = {}
        if not isinstance(body, dict):
            body = {}
        s = self._session()
        routes = {
            "/api/new": lambda: (s.reset(), [])[1],
            "/api/player/create": lambda: s.create_player(body),
            "/api/move": lambda: s.move(body.get("location", "")),
            "/api/talk/start": lambda: s.start_talk(body.get("npc", "")),
            "/api/talk": lambda: s.say(body.get("text", "")),
            "/api/talk/end": lambda: s.end_talk(),
            "/api/search": lambda: s.do_search(),
            "/api/accuse": lambda: s.do_accuse(body.get("suspect", ""), body.get("evidence", [])),
            "/api/fate": lambda: s.choose_fate(body.get("choice", "")),
        }
        if self.path not in routes:
            self._send(404, b"not found", "text/plain")
            return
        try:
            with s.lock:
                if s.state is None and self.path != "/api/player/create":
                    self._json({"error": "請先在首頁建立你的角色。"})
                    return
                events = routes[self.path]()
                self._json(s.snapshot(events))
        except VolunteerError as e:       # 角色資料不合格：直接顯示原因
            self._json({"error": str(e)})
        except Exception as e:  # 不讓單一錯誤把伺服器弄掛，畫面上顯示錯誤訊息
            self._json({"error": f"{type(e).__name__}: {e}"})

    def log_message(self, *args):  # 終端機不要每個請求都印一行
        pass


def main():
    global SESSION
    if PUBLIC:
        shared()                            # 先把記憶模型載好，第一位玩家才不用等
    else:
        SESSION = Session()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    if PUBLIC:
        print(f"✅ 雲端模式已啟動：{HOST}:{PORT}，每個瀏覽器各自一局")
    else:
        print(f"✅ 遊戲已啟動：打開瀏覽器到 http://localhost:{PORT}　（按 Ctrl+C 結束）")
    if not shared()["images"].message:      # 有 HF_TOKEN 才提；沒有就照用現有的圖，不另外說明
        print("🖼️ 圖片：會在背景自動生成還沒有的圖")
    if os.getenv("OPEN_BROWSER") == "1":   # 由「開始遊戲.command」啟動時，自動打開畫面
        threading.Timer(0.5, webbrowser.open, args=[f"http://localhost:{PORT}"]).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已關閉。")


if __name__ == "__main__":
    main()
