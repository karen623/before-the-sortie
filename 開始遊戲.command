#!/bin/bash
# 點兩下這個檔案就能開始遊戲（macOS）。會自動準備環境、啟動伺服器、打開瀏覽器。
cd "$(dirname "$0")" || exit 1

# 已經在跑了：直接打開畫面
if curl -s -o /dev/null http://localhost:8000; then
  open http://localhost:8000
  exit 0
fi

# 第一次執行：建立虛擬環境並安裝套件
if [ ! -d .venv ]; then
  echo "第一次執行，正在準備環境（約需數分鐘）……"
  python3 -m venv .venv || { echo "找不到 python3，請先安裝 Python 3.9 以上。"; read -r; exit 1; }
  .venv/bin/pip install -r requirements.txt || { echo "套件安裝失敗，請把上面的錯誤訊息截圖。"; read -r; exit 1; }
fi

if [ ! -f .env ]; then
  cp .env.example .env
  echo "已建立 .env：請打開它填入 GROQ_API_KEY（或把 MOCK 改成 1 先用模擬模式試玩），再重新點兩下這個檔案。"
  open -e .env
  read -r
  exit 0
fi

source .venv/bin/activate
OPEN_BROWSER=1 python -m src.web
