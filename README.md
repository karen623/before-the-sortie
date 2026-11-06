# 出擊前夜：進擊的巨人 AU 互動推理遊戲

生成式 AI 課程期末專案。玩家建立自己的兵團角色，在阻止地鳴的前一晚，和由 LLM 扮演的角色對話、探索營地，查出全數失竊的「改良型脊髓液」下落。

> **二創聲明**：本作品為《進擊的巨人》的非商業二次創作，僅作為課堂專案使用，劇情為改編（AU），不使用官方圖片與音樂。

## 目前進度

- [x] 第一步：韓吉單一角色原型（角色卡、JSON 好感度、秘密門檻、對話紀錄）
- [ ] 第二步：短期與長期記憶（RAG）、玩家角色建立
- [ ] 第三步：所有角色、線索、時間限制與結局
- [ ] 第四步：志願兵團（好友角色 NPC 化）與圖像生成
- [ ] 第五步：網頁前端與實驗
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

```bash
python -m src.main        # 和韓吉對話
python -m tests.test_engine   # 用模擬 AI 測試遊戲引擎（不需要金鑰）
```

沒有金鑰時，把 `.env` 裡的 `MOCK` 設成 `1`，就能用假的 AI 回應跑完整個流程。

## 專案結構

```
data/
  world.json               世界觀與 AU 規則
  player_example.json      範例玩家角色
  characters/hange.json    韓吉的角色卡（個性、說話方式、知道的事、秘密、門檻）
src/
  llm.py                   呼叫 LLM、檢查 JSON、失敗重試、模擬模式
  prompts.py               組裝 system prompt（秘密只在好感度達門檻後放入）
  engine.py                遊戲引擎：時間、好感度、線索、防爆雷檢查、對話紀錄
  main.py                  終端機版對話介面
tests/
  test_engine.py           遊戲引擎測試
logs/                      每局對話紀錄（JSONL，實驗分析用，不上傳）
```

## 設計重點

- **遊戲引擎掌握規則，LLM 只負責說話**：好感度、線索、時間都由程式計算；LLM 只輸出台詞、情緒與建議的好感度變化。
- **秘密不提前放進 prompt**：好感度未達門檻時，模型根本看不到秘密內容，從源頭避免爆雷。
- **每句對話都留紀錄**：模型、temperature、原始輸出、延遲、是否觸發防爆雷檢查，方便之後做實驗。
