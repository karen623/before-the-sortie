# 出擊前夜：進擊的巨人 AU 互動推理遊戲

生成式 AI 課程期末專案。玩家建立自己的兵團角色，在阻止地鳴的前一晚，和由 LLM 扮演的角色對話、探索營地，查出全數失竊的「改良型脊髓液」下落。

> **二創聲明**：本作品為《進擊的巨人》的非商業二次創作，僅作為課堂專案使用，劇情為改編（AU）。畫面上的角色立繪、地點背景和結局圖都是 AI 生成的二創圖（用 Google Flow 等工具，或本專案的 `src/images.py` 透過 Hugging Face API 生成），不使用官方素材；也不使用官方音樂。

## 目前進度

- [x] 第一步：韓吉單一角色原型（角色卡、JSON 好感度、秘密門檻、對話紀錄）
- [x] 第二步：長期記憶（RAG）、玩家角色建立、角色語氣與防亂編規則
- [x] 第三步：9 位角色、8 個地點、搜索與道具、指認犯人、五種結局
- [x] 第四步：志願兵團（同梯志願兵 NPC 化，原本是好友角色匯入）與圖像生成
- [ ] 第五步：網頁前端與實驗（單頁網頁版已完成，從 MVP 移入；實驗待做）
- [ ] 第六步：試玩與報告

## 安裝

需要 Python 3.9 以上。

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows：.venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # 再打開 .env 填入 GROQ_API_KEY
```

API 金鑰可在 [Groq Console](https://console.groq.com/keys) 免費申請。**`.env` 已列在 `.gitignore`，不會被上傳；請不要把金鑰寫進其他檔案。**

## 執行

**網頁版（推薦）**：在 Finder 點兩下「開始遊戲.command」。第一次會自動建立環境、安裝套件，之後會自動打開遊戲畫面；玩的時候不要關掉跳出來的終端機視窗。也可以手動執行 `python -m src.web`，再打開 http://localhost:8000（直接點兩下 `web/index.html` 不能玩，畫面需要伺服器）。

```bash
python -m src.web             # 網頁版
python -m src.main            # 終端機版
python -m tests.test_engine   # 測試對話引擎（模擬 AI，不需要金鑰）
python -m tests.test_game     # 測試整局遊戲流程（模擬 AI，不需要金鑰）
python -m tests.test_step4    # 測試志願兵團與圖像生成（不需要金鑰）
```

沒有金鑰時，把 `.env` 裡的 `MOCK` 設成 `1`，就能用假的 AI 回應跑完整個流程。

第一次執行時會下載長期記憶用的 embedding 模型 multilingual-e5-small（約 470MB）。不想下載可以在 `.env` 設 `EMBEDDER=simple`。

對話中可以輸入 `/memory` 查看對方記得哪些事。

## 放到網路上給別人玩（Render 免費方案）

不想讓別人在自己電腦上安裝，可以把遊戲放到 [Render](https://render.com)，對方打開網址就能玩。GitHub Pages 和 Hugging Face 的 Static Space 只能放靜態網頁，跑不了 Python 伺服器和 AI 對話；Hugging Face 的 Docker Space 從 2026 年 7 月起免費帳號不能建立，所以改用 Render。

1. 到 Render 用 GitHub 帳號註冊、登入。
2. 按「New」→「Web Service」，選這個 GitHub repo（`before-the-sortie`）。
3. 依下面填寫，其他保持預設：
   - **Language**：Python 3
   - **Branch**：main
   - **Build Command**：`pip install -r requirements-cloud.txt`
   - **Start Command**：`python -m src.web`
   - **Instance Type**：Free
4. 在同一頁的「Environment Variables」新增三個：
   - `PUBLIC` = `1`（雲端模式）
   - `EMBEDDER` = `simple`（免費方案記憶體只有 512MB，跑不動 E5 模型）
   - `GROQ_API_KEY` = 你的 Groq 金鑰（**只填在這裡**，不要寫進任何檔案）
5. 按「Deploy Web Service」，等狀態變成「Live」（大約 2～3 分鐘），上方的 `https://xxxx.onrender.com` 就是給別人的網址。

之後推新的 commit 到 GitHub，Render 會自動重新部署。

雲端模式（`PUBLIC=1`）和本機的差別：

- **每個人各玩各的**：每個瀏覽器有自己的局編號（存在瀏覽器裡），重新整理還是同一局；換瀏覽器或清除網站資料就是新的一局。
- **沒有「結局預覽」**：那是開發用的，會直接看到犯人是誰，雲端版標題畫面不顯示，伺服器也不提供資料。
- **角色不存檔**：選的志願兵只放在伺服器記憶體裡；同時超過 60 局時，最久沒動的那局會被清掉。
- **長期記憶用簡易版**：角色還是會記得你說過的話，只是比對沒有 E5 那麼準。本機照樣用 E5。
- **15 分鐘沒人用會休眠**：下一個人打開要等大約 1 分鐘。休眠或 Render 重新啟動後，所有人的進度都會重來。
- **流量每月 5GB**：每個人第一次打開大約要下載幾十 MB 的圖片和音樂（之後一天內有快取），大約夠一兩百人次。用完後，沒綁信用卡的話服務會停到下個月，不會扣款。
- **所有人都用你的 Groq 金鑰**：免費方案每分鐘有次數上限，很多人同時玩時回應會變慢（程式會自動等待重試）。知道網址的人都能玩，不想開放時到 Render 的 Settings 按「Suspend Web Service」。
- 對話紀錄會寫在 Render 主機的 `logs/`，休眠或重新部署就會清空，不會回到你的電腦。

想在自己電腦上先試雲端模式：

```bash
PUBLIC=1 HOST=127.0.0.1 PORT=8002 EMBEDDER=simple python -m src.web
```

## 遊戲畫面

打開網頁會先看到**標題畫面**（徽章和「出擊前夜」；背景 `home.jpg` 緩慢推近、鳥飛過天空。`data/art.json` 的 `home_scene` 另外有讓巨人走動的設定，目前 `enabled` 為 false，巨人保持靜止）。按「開始調查」後先是韓吉發現脊髓液失竊、找阿爾敏商量的**開場小劇場**（多個角色的立繪＋下方對話框，說話的人會亮起來，台詞在 `data/world.json` 的 `opening_scene`，點畫面或按 Enter 換下一句），接著是簡報式的**前情提要**（內容在 `data/world.json` 的 `prologue`，用按鈕或左右方向鍵換頁。可以按「跳過」。這個瀏覽器第一次看時，每頁要等文字都出現才能按下一頁；完整看過一次之後就不用等，記在瀏覽器的 localStorage），再來是**營地裡的人**：介紹調查兵團、志願兵、馬萊軍、馬萊戰士、反馬萊義勇軍和耶格爾派，附上各陣營成員的頭像（內容在 `data/world.json` 的 `factions`，只寫公開身分，不寫案情），看完才進入**建立角色**：第一次玩一定要先建立角色。畫面先列出 6 位預設志願兵的卡片（立繪、名字、出身與兵科；資料在 `data/recruits.json`，圖在 `web/img/characters/recruit-<id>.png`），點一張才會看到背景、個性和初始能力，確認前只能改性格（說話語氣），按「重新選擇角色」回到卡片。玩家不能自訂角色，伺服器也只接受這六位的編號；以前的自訂角色存檔會被當成沒有角色，回首頁重新選。選好後才會開局，角色存在 `saves/player.json`。之後再打開也是直接看到這六張卡片：按下方的「繼續上一局」回到進行中的那一局，或選一位志願兵出擊（會重新開始這一局）；遊戲中按右下角「回首頁」回來。

進入遊戲後是一整個 2D 遊戲畫面：背景是地點圖（或影片），右邊是大張角色立繪和資料卡（好感度、身分、派系、信賴；身分是角色卡的 `rank`，派系是 `faction`），左邊是對話與操作面板。開新的一局時會先跑一次**操作導覽**：畫面其他地方變暗，依序框出左邊的六個分頁按鈕（對話、移動、線索、任務、志願兵團、指認），旁邊說明用途和花多少時間；導覽是強制的，按完「下一步」到最後的「開始調查」才能開始玩（Esc 和點畫面都不能跳過）。之後按右下角「遊戲指南」可以再看一次。內容在 `data/world.json` 的 `guide`（`target` 是分頁 id），裡面的 `{talk}`、`{min_clues}` 等由伺服器換成實際的規則數值。

- 右上角的頭像列：點一下（或按 **←→**）切換正在看的角色，按 **E** 或資料卡上的按鈕和他談話。
- 左邊分頁（按 **1～6** 切換）：對話、移動、線索、任務、志願兵團、指認。

想換圖只要把圖片放進對應位置（檔名就是 id，png／jpg／webp 都可以）：

| 檔案 | 用途 |
|---|---|
| `web/img/characters/hange.png` | 角色立繪。透明背景的 png 直接使用；綠幕背景會自動去背；其他背景就當作相片顯示 |
| `web/img/characters/hange-face.png` | 頭像（頭像列、對話紀錄）；沒有就用整張角色圖 |
| `web/img/characters/hange-turnaround.jpg` | 多角度設定圖（由左到右：正面、側面、背面……），立繪取最左邊的正面 |
| `data/art.json` 的 `portrait_center` | 立繪裡頭的水平位置（0～1）。遊戲畫面會把頭對齊「左邊操作面板右緣到畫面右緣」的正中間。新增或換圖後用 `swift tools/center.swift web/img/characters/<id>.png` 量，寫進這裡；改完要重開伺服器 |
| `data/art.json` 的 `portrait_shift` | 置中後還想微調時才用：左右位移（畫面寬的百分比，正數往右），平常留空 |
| `web/img/characters/<id>-scene.png` | 小劇場專用的立繪（例如 `hange-scene`）；有這張時小劇場用它，遊戲畫面仍用 `<id>.png` |
| `web/img/characters/<id>-<look>.png` | 小劇場用的表情立繪（例如 `armin-think`），台詞寫 `"look": "think"` 就會換上；縮放寫在 `data/art.json` 的 `portrait_zoom` |
| `web/img/characters/recruit-<id>.png` | 玩家可選的 6 位志願兵的立繪與頭像（`-face`），原圖在 `saves/original/` |
| `web/audio/bgm.mp3`、`bgm-2.mp3` | 背景音樂（兩首輪流小聲循環播放，第一次點擊後才開始；右下角或首頁右上角可以開關） |
| `web/img/locations/medical.mp4` | 地點影片，靜音循環播放當背景；沒有影片就用 `medical.png` |

白色或複雜背景的角色圖，可以在 Mac（macOS 14 以上）用系統內建功能一次做好去背立繪和頭像：

```bash
swift tools/portrait.swift 原圖.png hange
```

頭像（`<id>-face.png`）以整顆頭（臉＋頭髮）為中心裁成正方形，讓頭在框裡置中。只想重做頭像時：

```bash
swift tools/face.swift web/img/characters/hange.png web/img/characters/hange-face.png
```

可以用 Google Flow 等工具做好再放進來，也可以用下面的 `python -m src.images` 生成。同時開兩個伺服器時，可以用 `PORT=8001 python -m src.web` 換埠號。

## 志願兵團（同梯的志願兵）

1. 六位預設志願兵裡，玩家沒選的另外五位會自動出現在營地各處值勤，可以去找他們談話，一次只花 10 分鐘（網頁的「志願兵團」分頁按「前往」就會移動過去）。
2. 每個人都注意到一件小事（線索 C21～C26，不能拿來當指認證據）；好感度到 55 就會說出來。初始好感 58，和玩家同出身再加 7，所以一開口就會說；這些線索是給玩家指路的（例如紅茶在補給船、孩子往森林去了）。
3. 誰在哪裡、知道哪一條，寫在 `data/volunteers.json` 的 `assign`，不管玩家選誰都一樣。他們不會知道真相、不會是犯人，也不列入結局的平均好感度。

以前的「分享碼／匯入好友」功能已經拿掉。

## 圖像生成

角色圖、地點場景圖、結局插圖、玩家與志願兵頭像，用 Hugging Face 免費 API（預設 FLUX.1-schnell）生成 3D 渲染風格的圖。

1. 到 [Hugging Face](https://huggingface.co/settings/tokens) 申請免費 token（權限選 Read），填進 `.env` 的 `HF_TOKEN`。
2. 執行 `python -m src.images` 一次生成全部（已經有的會略過，`--force` 全部重生）；網頁版開著時也會在背景自動補齊缺的圖。
3. 原作角色、地點、結局的圖存在 `web/img/`，可以 commit 給組員共用；玩家與志願兵頭像存在 `saves/img/`，不上傳。

prompt 都寫在 `data/art.json`，改畫風只要改裡面的 `style`。玩家自填的中文外觀會先請 LLM 翻成英文再生圖。沒有 token 時畫面會顯示名字首字的預設頭像，遊戲照常進行。

## 怎麼玩

- 21:00 到 05:00，共 8 小時（偵查兵多 30 分鐘）。和主要角色談話一次 30 分鐘（同梯志願兵只要 10 分鐘）、最多 10 句；搜索和指認各 30 分鐘；移動不花時間。畫面下方顯示剩餘時間，連一次談話都不夠時就到 05:00。剩下的時間只夠再做一件 30 分鐘的事時，會提醒一次去指認（網頁版跳出視窗、剩餘時間變紅色，可以直接切到「指認」分頁；終端機版印出提醒）。提醒在對話結束、搜索或指認之後才檢查，不會打斷對話；文字在 `data/endings.json` 的 `deadline_warning`，線索夠與不夠各一種。
- 前往營地的 8 個地點，選擇「和某人談話」或「搜索這裡」，都會消耗一次行動。
- 線索有三種取得方式：角色在好感度夠高時說出、搜索地點找到物證、拿道具交換（例如帶紅茶給里維）。
- 不知道要問什麼時：對話時輸入框上方有「可以問問看」的建議問題（角色卡的 `topics`，點了會填進輸入框，可以改了再送出；終端機版在開始對話時印出）；任務分頁的主線會跟著拿到的線索提示下一步。
- 每個角色（犯人除外）都知道一點東西。還不願意說的角色會透露怎樣才會開口（角色卡的 `locked_hint`，例如皮克一直喊冷、亞妮一直擔心受傷的馬），只會在還有線索沒解鎖時放進 prompt。
- 至少 6 條線索才能指認，而且要勾出至少 3 條對得上的證據（`data/endings.json` 的 `min_clues_to_accuse`、`min_evidence`）：一開始就拿得到的兩條證據不夠，還要從約翰、皮克、歐良果彭或葛比和法爾克那裡問出至少一條。營火區的空酒瓶只是氣氛描述，不算線索。
- 證據足夠時選「指認犯人」並提出證據；找回脊髓液後會先播一段小劇場（`data/endings.json` 的 `fate_scene`），最後一句由你選擇怎麼處置它，接著播對應的結局小劇場和結局畫面，看完按「回到首頁」。
- 想直接看結局：在標題畫面按「結局預覽」（或打開 http://localhost:8000/#endings），不用開始一局就能逐一播放五個結局的小劇場和結局畫面（支線全部完成、大家都信任你的版本）。每次打開列表都會重新讀 `data/endings.json`，改完存檔、回到列表就看得到，不用重開伺服器；也不會影響目前的進度。

## 專案結構

```
data/
  world.json               世界觀與 AU 規則
  player_example.json      範例玩家角色
  characters/*.json        9 位角色的角色卡（個性、說話方式、知道的事、可透露的線索、秘密）
  locations.json           8 個地點與搜索規則
  endings.json             指認規則、結局文字，以及五種結局的小劇場（依支線、線索、好感度挑台詞）
  quests.json              主線任務（依拿到的線索一步步指路：先問韓吉 → 問港口附近的人 → 搜補給船貨艙 → 去指認）與 5 條支線任務（依搜索與交道具的旗標推進，只給好感度、不給案件線索；撿到道具後找對方談話就會自動交出去）。網頁的「任務」分頁左邊列出主線與支線，右邊是對象、地點、說明和步驟
  volunteers.json          志願兵團設定（性格模板、公開線索池、每個人的地點與線索）
  art.json                 圖像生成的英文 prompt 與畫風
src/
  llm.py                   呼叫 LLM、檢查 JSON、失敗重試、模擬模式
  memory.py                長期記憶（RAG）：embedding、餘弦相似度檢索
  player.py                玩家角色建立、輸入過濾、存檔
  prompts.py               組裝 system prompt（秘密只在好感度達門檻後放入）
  engine.py                遊戲引擎：時間、好感度、線索、防爆雷檢查、對話紀錄
  game.py                  地點、搜索、道具、指認犯人與結局（純程式規則）
  volunteers.py            志願兵團：玩家沒選的預設志願兵轉成 NPC
  images.py                圖像生成（Hugging Face API、背景生圖、快取）
  web.py                   網頁版伺服器（Python 內建 http.server，/api/* JSON 介面；PUBLIC=1 是雲端模式）
  main.py                  終端機版遊戲介面
web/
  index.html               網頁版畫面（2D 遊戲畫面：地點背景、角色立繪與資料卡、對話與操作分頁）
  img/                     生成好的角色、地點、結局圖
開始遊戲.command            macOS 點兩下啟動網頁版
requirements-cloud.txt     雲端版（Render）用的套件清單（不含 PyTorch）
tests/
  test_engine.py           對話引擎測試
  test_game.py             整局遊戲流程測試
  test_step4.py            志願兵團與圖像生成測試
logs/                      每局對話紀錄（JSONL，實驗分析用，不上傳）
saves/                     玩家角色存檔（不上傳）
```

## 設計重點

- **遊戲引擎掌握規則，LLM 只負責說話**：好感度、線索、時間都由程式計算；LLM 只輸出台詞、情緒與建議的好感度變化。
- **秘密不提前放進 prompt**：好感度未達門檻時，模型根本看不到秘密內容，從源頭避免爆雷。
- **長期記憶**：每輪對話由 LLM 判斷值得記住的事並標上重要性，存成向量；下一次對話時用玩家的話檢索最相關的 3 則，放進 prompt。短期記憶只保留最近 3 輪，舊的事靠長期記憶想起。
- **每句對話都留紀錄**：模型、temperature、原始輸出、延遲、是否觸發防爆雷檢查，方便之後做實驗。
