# 出擊前夜：給 Claude 的專案規則

《進擊的巨人》AU 二創推理遊戲（生成式 AI 課程期末專案）。玩家在 21:00～05:00 調查脊髓液失竊案，和由 LLM 扮演的角色對話。有網頁版（`src/web.py`）和終端機版（`src/main.py`）兩種介面，共用同一套遊戲引擎。進度見 README 的「目前進度」。

網頁版最早在 before-the-sortie-mvp（課堂小作業）做出來，之後以這裡為主，兩邊不需要互相同步。

## 常用指令

```bash
source .venv/bin/activate
python -m src.web             # 啟動網頁版，開 http://localhost:8000
python -m src.main            # 終端機版
# 或在 Finder 點兩下「開始遊戲.command」：自動準備環境、啟動伺服器、打開瀏覽器
python -m tests.test_engine   # 對話引擎測試（模擬 AI，不需金鑰）
python -m tests.test_game     # 整局流程測試（模擬 AI，不需金鑰）
python -m tests.test_step4    # 志願兵團與圖像生成測試（不需金鑰）
python -m src.images          # 生成所有還沒有的圖（需要 HF_TOKEN）
```

改完程式一律先跑三組測試，全部通過才算完成。測試請加 `MOCK=1 EMBEDDER=simple`，不要在測試裡呼叫真的 API。改到畫面時，實際打開網頁點過一遍。

## 架構

| 檔案 | 負責 |
|---|---|
| `web/index.html` | 網頁畫面：首頁（標題畫面 → 韓吉與阿爾敏的開場小劇場 → 簡報式前情提要 → 先列出六張預設志願兵卡片，點進去才看細節並確認，只能改性格、不能自訂角色，沒有角色不能開局）＋ 2D 遊戲畫面：地點背景、右邊角色立繪與資料卡、右上頭像列、左邊對話／移動／線索／任務／志願兵團／指認分頁；結局前先播結局小劇場（和開場共用同一個對話框）。原生 HTML/CSS/JS，不用框架 |
| `src/web.py` | 伺服器：Python 內建 http.server，提供 `/api/*` JSON 介面。本機模式整台伺服器一局；雲端模式（`PUBLIC=1`）依瀏覽器送來的 `X-Session` 局編號各自一局，角色只放記憶體 |
| `src/main.py` | 終端機版介面。遊戲規則改動時，網頁版和終端機版要一起確認 |
| `requirements-cloud.txt` | 部署到 Render 免費方案用的套件（512MB 記憶體，不裝 PyTorch；雲端以 `PUBLIC=1`、`EMBEDDER=simple` 啟動）。新增套件時要判斷雲端是否也需要，部署步驟在 README |
| `開始遊戲.command` | macOS 啟動檔：第一次自動建 .venv、裝套件，之後啟動伺服器並打開瀏覽器。修改啟動流程時，它和 README 的說明要一致 |
| `src/llm.py` | 呼叫 LLM（Groq 或 Ollama，OpenAI 相容 API）、JSON 檢查與重試、模擬模式 |
| `src/prompts.py` | 組 system prompt |
| `src/engine.py` | 對話一輪的處理：好感度、線索登記、秘密、記憶、紀錄 |
| `src/memory.py` | 長期記憶（RAG）：E5 embedding、去重、檢索 |
| `src/game.py` | 地點、搜索、道具、支線任務、指認犯人、結局 |
| `src/volunteers.py` | 志願兵團：玩家沒選的其他預設志願兵（同梯）轉成 NPC |
| `src/images.py` | 圖像生成：Hugging Face API（urllib，不加套件）、背景生圖、快取 |
| `data/` | 世界觀、角色卡、地點、結局。**劇情與數值改 JSON，不改程式** |

## 最重要的設計原則：遊戲引擎掌握規則，LLM 只負責說話

- 好感度、時間、線索是否取得、指認結果、結局，全部由程式判定。LLM 只輸出台詞、情緒、建議的好感度變化（-5～+5）和「這輪說了哪些線索編號」。
- 線索只有在角色卡 `clues` 裡、且當下好感度與 flag 都符合時，才會被登記。模型亂填的編號一律忽略。
- 秘密只有在好感度達門檻時才放進 prompt。**模型看不到的東西就不可能說溜嘴**，不要用「請不要說出」來代替不放進 prompt。
- 犯人馬加特的角色卡**絕對不能寫入真相**（他偷了、藏在哪），只能寫他對外的說法和態度。`tests/test_game.py` 有檢查。
- 志願兵（玩家沒選的同梯預設志願兵）只能拿到 `data/volunteers.json` 線索池裡的公開線索，不能知道真相、不能是犯人、不列入結局的平均好感度。放進 prompt 的角色文字都要經過 `volunteers.clean()`。
- 生圖 prompt 寫在 `data/art.json`，只描述外觀，不寫作品名或角色本名。玩家自己生成的頭像是個人資料，只能存在 `saves/img/`。沒有 HF_TOKEN 時遊戲必須照常能玩。
- 畫面只負責顯示和送出操作，**不在前端判斷任何遊戲規則**；所有狀態以 `/api/*` 回傳的資料為準。

## 網頁慣例

- 維持單一頁面：不加前端框架、不引入外部 CDN、不用第三方 JS，CSS 和 JS 都寫在 `index.html` 裡。
- 畫面用的圖：角色立繪 `web/img/characters/<角色 id>.png`（多角度設定圖用 `<id>-turnaround`，立繪取最左邊的正面），代表玩家 `player`，地點背景 `web/img/locations/<地點 id>.png` 或 `.mp4`。綠幕去背在瀏覽器裡做（`index.html` 的 `frontCut()`）；其他背景用 `tools/portrait.swift`（macOS Vision）先做成透明 png 和 `<id>-face.png` 頭像（頭像由 `tools/face.swift` 以整顆頭為中心裁切，所有頭像框裡的頭都要置中）。遊戲畫面的立繪要置中在「左邊操作面板右緣到畫面右緣」之間：新圖用 `tools/center.swift` 量頭的位置，寫進 `data/art.json` 的 `portrait_center`。不加 Python 影像套件。沒有圖時顯示名字第一個字，不能讓遊戲壞掉。分頁、正在看哪個角色只是畫面狀態，不影響遊戲規則。
- 顯示任何來自 LLM 或玩家的文字都要經過 `esc()` 跳脫，避免 HTML 注入。
- 色彩用 `:root` 的 CSS 變數；新增元件沿用現有變數，不寫死顏色。
- 本機模式只綁 `127.0.0.1`，不要改成對外開放。只有雲端模式（`PUBLIC=1`，部署用）才對外開放，而且必須維持：每個局編號各自一局、不讀寫 `saves/player.json`、不提供 `saves/img/` 的個人圖片、限制請求大小和玩家一句話的長度。金鑰只能填在部署平台（Render）的環境變數設定裡。

## 角色與劇情

- 名字一律用 `data/world.json` 的 `people` 名單上的寫法（例如「歐良果彭」）。新增角色時同步更新名單。
- 案件時間線：19:00～20:30 作戰會議期間失竊，20:45 韓吉發現，21:00 遊戲開始，05:00 飛艇出發。新增內容不能和時間線矛盾。
- 每個角色都要有「你不知道的事」，至少包含「不知道其他人此刻在哪裡、在做什麼」。

## 程式慣例

- 介面文字、註解、prompt 都用**繁體中文**。
- 支援 Python 3.9：每個模組開頭加 `from __future__ import annotations`。
- 不加新的第三方套件，除非真的必要。
- 玩家只能從 `data/recruits.json` 的志願兵裡選、只能改性格；角色資料以設定檔為準，由伺服器組出來（`player_from_recruit()`），不收前端送來的其他欄位。
- 玩家自填內容進 prompt 前一定要經過 `player.sanitize()`。
- 每個事件都用 `append_log()` 逐筆寫進 `logs/`。

## 安全與版本控制

- `.env`（API 金鑰）、`logs/`、`saves/` 絕對不能 commit。不要把金鑰寫進任何其他檔案或輸出。
- commit 訊息用繁體中文，一句話說明這次改了什麼。
- 本作品為非商業二創。畫面上的角色立繪、地點背景和結局圖都是 AI 生成的二創圖（用 Google Flow 等工具，或 `src/images.py` 透過 Hugging Face API 生成），不使用官方素材；也不放官方音樂或原作台詞。
