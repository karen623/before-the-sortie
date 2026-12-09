"""網頁版：一個畫面玩完整局。只用 Python 內建模組，不需另外安裝。

執行：python -m src.web    然後打開 http://localhost:8000
"""
from __future__ import annotations

import json
import os
import re
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .engine import load_json, talk
from .game import (accuse, accuse_block, add_volunteers, decide_fate, fate_options, give_items, new_game, npcs_at,
                   search, suspect_ids, time_up)
from .images import (PERSONAL_DIR, STATIC_DIR, ImageWorker, client_from_env, find, load_art,
                     person_job, person_name, static_jobs)
from .llm import LLMClient, load_config
from .memory import load_embedder
from .player import CLASSES, ORIGINS, PERSONALITIES, PRONOUNS, load_recruits, load_saved_player, save_player
from .volunteers import (VolunteerError, add_volunteer, export_code, export_data, load_config as load_vol_config,
                         clean, load_volunteers, parse, remove_volunteer, volunteer_id)

PORT = int(os.getenv("PORT", "8000"))   # 預設 8000；同時開兩個時可以用 PORT=8001
TALK_TURNS = 5
ROOT = Path(__file__).resolve().parent.parent
INDEX = ROOT / "web" / "index.html"
STATIC_IMG = re.compile(r"^/img/(characters|locations|endings|ui)/([\w-]+\.(?:png|jpg|webp|mp4))$")
PERSONAL_IMG = re.compile(r"^/myimg/([\w-]+\.(?:png|jpg|webp))$")
AUDIO = re.compile(r"^/audio/([\w-]+\.mp3)$")    # 背景音樂：web/audio/bgm.mp3
IMG_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".webp": "image/webp", ".mp4": "video/mp4", ".mp3": "audio/mpeg"}
CHARS = os.path.join(STATIC_DIR, "characters")
TURNAROUND = "-turnaround"     # 多角度設定圖（正面、側面、背面……排成一列），畫面上的立繪取第一格（正面）


def _url(path: str | None, prefix: str) -> str | None:
    """把圖檔路徑轉成網址；加上修改時間，重新生成後瀏覽器才會換圖。"""
    if not path:
        return None
    return f"{prefix}{os.path.basename(path)}?v={int(os.path.getmtime(path))}"


RECRUITS = load_recruits()
PLAYER_OPTIONS = {               # 首頁建立角色的選項（和終端機版相同）
    "pronouns": PRONOUNS, "origins": ORIGINS, "personalities": PERSONALITIES,
    "classes": [{"id": k, "desc": v} for k, v in CLASSES.items()],
}


class Session:
    """單人遊戲：整個伺服器只有一局，按「重新開始」就重開。"""

    def __init__(self):
        self.lock = threading.Lock()
        self.llm = LLMClient(load_config())          # 也會讀入 .env
        self.art = load_art()
        self.images = ImageWorker(client_from_env())
        print("載入長期記憶模型中……")
        self.embedder = load_embedder()
        self.reset()

    def reset(self):
        self.images.submit(static_jobs(self.art))
        self.player = load_saved_player()
        self.volunteers = load_volunteers()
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
        self._queue_people(self.volunteers, with_player=True)

    # ---- 圖片 ----
    def _queue_people(self, volunteers: list[dict], with_player: bool = False):
        """玩家和志願兵的頭像要先請 LLM 翻譯外觀描述，放到背景做，不卡住畫面。"""
        if not self.images.client:
            return

        def work():
            # 選了預設志願兵的玩家已經有畫好的圖，不另外生成頭像
            mine = with_player and not self.player.get("recruit")
            jobs = [person_job("player", f"你的頭像", self.player, self.art, self.llm)] if mine else []
            jobs += [person_job(volunteer_id(v), f"{v['name']}的頭像", v, self.art, self.llm) for v in volunteers]
            self.images.submit(jobs)
        threading.Thread(target=work, daemon=True).start()

    def avatar(self, npc_id: str) -> str | None:
        npc = self.state.npcs.get(npc_id)
        if npc and npc.card.get("volunteer"):
            v = next((v for v in self.volunteers if volunteer_id(v) == npc_id), None)
            return v and _url(find(PERSONAL_DIR, person_name(npc_id, v)), "/myimg/")
        # 頭像優先用裁好的臉（<id>-face.png，用 tools/portrait.swift 做），沒有才用整張角色圖
        return _url(find(CHARS, npc_id + "-face") or find(CHARS, npc_id), "/img/characters/")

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

    def home_image(self) -> str | None:
        """首頁背景：web/img/locations/home.jpg（或 png／webp），沒有就用醫療帳篷。"""
        return self.scene_image("locations", "home") or self.scene_image("locations", "medical")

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
        """首頁建立角色：和好友的角色檔用同一套檢查（過濾文字、選項必須是遊戲裡的選項），存檔後重新開局。"""
        player = clean(data)
        rid = data.get("recruit")
        if isinstance(rid, str) and rid in {r["id"] for r in RECRUITS}:   # 只接受 recruits.json 裡有的編號
            player["recruit"] = rid
        save_player(player)
        self.reset()
        return [{"kind": "system", "text": f"🪖 志願兵{player['name']}報到。"}]

    def snapshot(self, events=None) -> dict:
        s = self.state
        if s is None:                # 首頁：只回傳建立角色需要的選項
            return {"player": None, "options": self.options(), "home_image": self.home_image(),
                    "images": self.images.status(), "events": events or []}
        vol_ids = {volunteer_id(v) for v in self.volunteers}
        return {
            "player": s.player,
            "options": self.options(),
            "home_image": self.home_image(),
            "player_avatar": self.player_avatar(),
            # 玩家的立繪：預設志願兵的圖；自訂角色可放 web/img/characters/player.png
            "player_figure": self.figure(self.player_look()),
            "player_zoom": self.zoom(self.player_look()),
            "share_code": export_code(self.player),
            "share_file": export_data(self.player),
            "clock": s.clock(),
            "actions_left": s.actions_left,
            "location": self.location,
            "locations": [{"id": k, "name": v["name"]} for k, v in s.locations.items()],
            "location_desc": s.locations[self.location]["description"],
            "location_image": self.scene_image("locations", self.location),
            "location_video": self.scene_video(self.location),
            "people": [{"id": n, "name": s.npcs[n].card["name"], "full_name": s.npcs[n].card.get("full_name", s.npcs[n].card["name"]),
                        "affinity": s.npcs[n].affinity,
                        "avatar": self.avatar(n), "figure": None if n in vol_ids else self.figure(n),
                        "zoom": self.zoom(n),
                        "volunteer": n in vol_ids}
                       for n in npcs_at(s, self.location)],
            "talking": self.talking and {"id": self.talking, "name": s.npcs[self.talking].card["name"],
                                         "turns_left": self.turns_left, "avatar": self.avatar(self.talking)},
            "clues": [{"id": k, "text": v, "from": s.clue_from.get(k, "")}
                      for k, v in s.clues.items()],   # 依取得的先後順序
            "items": s.items,
            "fluid_found": "fluid_found" in s.flags,
            "suspects": [{"id": n, "name": s.npcs[n].card["name"]} for n in suspect_ids(s)],
            "accuse_block": accuse_block(s),         # 不能指認的原因（可以指認時是 None）
            "fate_options": [{"id": k, "label": v} for k, v in fate_options(s)] if self.awaiting_fate else None,
            "ending": s.ending and dict(s.ending, image=self.scene_image("endings", s.ending["key"])),
            "volunteers": [{"file": v["file"], "id": volunteer_id(v), "name": v["name"],
                            "detail": f"{v['origin']}｜{v['class']}｜{v['personality']}",
                            "where": s.locations[s.npcs[volunteer_id(v)].card["location"]]["name"]
                            if volunteer_id(v) in s.npcs else "下一局加入",
                            "avatar": self.avatar(volunteer_id(v))} for v in self.volunteers],
            "max_volunteers": load_vol_config()["max_volunteers"],
            "images": self.images.status(),
            "events": events or [],
        }

    def _after_action(self, events: list):
        """每次花掉行動後檢查時間是否用完。"""
        s = self.state
        if s.ending or self.awaiting_fate or s.actions_left > 0:
            return
        if self.talking and self.turns_left > 0:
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
        if not s.spend_action():
            return [{"kind": "system", "text": "時間已經不夠了。"}]
        self.talking, self.turns_left = npc_id, TALK_TURNS
        name = s.npcs[npc_id].card["name"]
        events = [{"kind": "system", "text": f"—— 你走向{name}。（最多 {TALK_TURNS} 句，30 分鐘）"}]
        events += [{"kind": "gift", "text": m} for m in give_items(s, npc_id)]
        return events

    def say(self, text: str, tone: str | None):
        if not self.talking or not text.strip():
            return []
        s = self.state
        r = talk(s, self.llm, self.talking, text.strip(), tone or s.player.get("personality"))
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
        events = [{"kind": "clue" if "線索" in line or "🎒" in line else "system", "text": line}
                  for line in search(self.state, self.location)]
        self._after_action(events)
        return events

    def do_accuse(self, suspect: str, evidence: list[str]):
        s = self.state
        if self.talking or s.ending or self.awaiting_fate or suspect not in suspect_ids(s):
            return []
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

    # ---- 志願兵團 ----
    def import_volunteer(self, text: str):
        try:
            v = add_volunteer(parse(text), self.player, self.state.world)
        except VolunteerError as e:
            return [{"kind": "error", "text": f"⚠️ {e}"}]
        self.volunteers = load_volunteers()
        add_volunteers(self.state, self.volunteers)          # 中途加入：馬上出現在營地
        self._queue_people([v])
        card = self.state.npcs[volunteer_id(v)].card
        where = self.state.locations[card["location"]]["name"]
        return [{"kind": "gift", "text": f"🤝 {v['name']}加入了志願兵團！現在在{where}。"}]

    def remove_volunteer(self, file: str):
        v = next((v for v in self.volunteers if v["file"] == file), None)
        if not v:
            return []
        vid = volunteer_id(v)
        if self.talking == vid:
            return [{"kind": "system", "text": "正在和對方說話，先結束對話再移除。"}]
        remove_volunteer(file)
        self.volunteers = load_volunteers()
        self.state.npcs.pop(vid, None)
        self.state.world = dict(self.state.world, people={k: d for k, d in self.state.world["people"].items()
                                                          if k != v["name"]})
        return [{"kind": "system", "text": f"{v['name']}離開了志願兵團。"}]


SESSION: Session | None = None


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, body: bytes, ctype: str):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        if not ctype.startswith(("image/", "video/")):
            self.send_header("Cache-Control", "no-cache")   # 改了程式重新整理就生效（圖片網址自帶版本號，可以快取）
        self.end_headers()
        self.wfile.write(body)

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
            with SESSION.lock:
                self._json(SESSION.snapshot())
        elif m := STATIC_IMG.match(path):              # 檔名用正規表示式限制，不能用 ../ 跑出資料夾
            self._file(ROOT / STATIC_DIR / m.group(1) / m.group(2))
        elif m := PERSONAL_IMG.match(path):
            self._file(ROOT / PERSONAL_DIR / m.group(1))
        elif m := AUDIO.match(path):
            self._file(ROOT / "web" / "audio" / m.group(1))
        else:
            self._send(404, b"not found", "text/plain")

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        s = SESSION
        routes = {
            "/api/new": lambda: (s.reset(), [])[1],
            "/api/player/create": lambda: s.create_player(body if isinstance(body, dict) else {}),
            "/api/move": lambda: s.move(body.get("location", "")),
            "/api/talk/start": lambda: s.start_talk(body.get("npc", "")),
            "/api/talk": lambda: s.say(body.get("text", ""), body.get("tone")),
            "/api/talk/end": lambda: s.end_talk(),
            "/api/search": lambda: s.do_search(),
            "/api/accuse": lambda: s.do_accuse(body.get("suspect", ""), body.get("evidence", [])),
            "/api/fate": lambda: s.choose_fate(body.get("choice", "")),
            "/api/volunteers/import": lambda: s.import_volunteer(str(body.get("text", ""))),
            "/api/volunteers/remove": lambda: s.remove_volunteer(str(body.get("file", ""))),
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
    SESSION = Session()
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"✅ 遊戲已啟動：打開瀏覽器到 http://localhost:{PORT}　（按 Ctrl+C 結束）")
    print(f"🖼️ 圖片：{SESSION.images.message or '會在背景自動生成還沒有的圖'}")
    if os.getenv("OPEN_BROWSER") == "1":   # 由「開始遊戲.command」啟動時，自動打開畫面
        threading.Timer(0.5, webbrowser.open, args=[f"http://localhost:{PORT}"]).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已關閉。")


if __name__ == "__main__":
    main()
