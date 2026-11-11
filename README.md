# 銀齡金融翻譯官：高齡者金融文件 AI 導讀與行動指引服務

---

## 一、系統架構與實作功能總覽

本專案採用 **React (Vite + Tailwind CSS)** 前端搭配 **Python (FastAPI + Pillow + SQLite + Hybrid AI OCR / VLM + LINE Messaging API)** 後端，完整實作高齡金融文件導讀四大核心模組、真實 LINE 官方帳號雙向互動與 SQLite 結構化辨識結果收集庫：

1. **模組一：拍照、影像前處理與掃描轉場體驗 (`backend/image_processor.py` & `CameraModal.jsx`)**
   - 支援手機／電腦相機即時取景（附綠色四角對齊框線引導）、網頁相簿照片（JPG / PNG / WEBP）上傳，以及**直接從手機 LINE 官方帳號聊天室拍照／傳圖辨識**。
   - 自動檢測照片亮度、對比度與清晰度（手震模糊時提示重新對焦拍攝；環境偏暗或紙張有陰影時自動啟動 `autocontrast` 去陰影、智慧補光與銳利化）。
   - **新圖檔切換轉場動畫**：連續上傳多張圖檔時，自動清空前次狀態並播放平滑漸顯轉場（`animate-step-enter` / `animate-image-reveal`）、雷射掃描線與整秒計時提示。
   - **敏感個資不落地自動遮罩（PII Redaction）**：影像傳送雲端大模型前，先於地端自動遮罩身分證字號、銀行帳號與電話號碼，前端可一鍵切換檢視「個資遮罩圖層」。

2. **模組二：雙階段混合式 AI 解析、精準重點框定位與白話導讀 (`backend/ocr_engine.py` & `backend/ai_analyzer.py`)**
   - 產出高齡友善之「**固定五題白話格式**」：
     1. 這張單子是什麼？
     2. 要不要處理？期限到哪天？
     3. 要去哪裡、帶什麼？
     4. 哪裡要簽名？（搭配 `build_smart_highlights` 在左側文件影像上自動精準框出「辦理期限／重要金額段落」與「應備資料／簽章位置」及對應標籤）
     5. 有什麼要注意？
   - 支援多類真實台灣金融單據解析：包含**銀行定期更新客戶資料（盡職審查 KYC）通知書**、**客戶審查權益通知（客戶資料確認函）**、**輕鬆還款方案通知函（信用卡債務清償協商）**、**境外基金交易異動通知函**、**儲蓄險保單到期通知**與**信用卡／繳費對帳單**。
   - 分為「**白話導讀**（畫面 3）」、「**辦理步驟**（畫面 4，含地圖導航分行）」、「**應備資料**（畫面 5，出門前互動勾選檢查清單）」三個分頁。
   - 支援 **「✏️ 人工修正與重新解析導讀」**（`EditRecordModal.jsx` + `PUT /api/history/{record_id}`）：使用者可隨時修正 OCR 辨識原文並一鍵重新生成導讀，或直接手動微調標題、期限與五題問答，同步更新至 SQLite。

3. **模組三：165 防詐警示與文字快篩 (`backend/scam_detector.py` & `ScamQuickCheckerModal.jsx`)**
   - 內建 SQLite 詐騙關鍵字與異常要求比對規則庫（如：匯款至私人指定帳戶、催促 30 分鐘內匯款、要求切勿向銀行人員詢問、要求加私人 LINE、索取密碼／驗證碼、保證高報酬）。
   - 命中時直接呈現「**請先停下，確認後再行動**」警示畫面（畫面 6），提供 165 專線與「請家人協助確認」按鈕，並自動推播高風險警報卡片至家屬 LINE。

4. **模組四：語音朗讀與真實 LINE 官方帳號雙向家屬守護網 (`backend/family_guardian.py`, `backend/webhook_tunnel.py` & `FamilyGuardianModal.jsx`)**
   - 支援 **國語朗讀** 與 **台語口語導讀**（預設 0.82x 慢速朗讀適合長輩，並同步顯示即時口語字幕）。
   - **初次使用 QR Code 掃碼引導**：於「家屬守護端」頂部內建官方帳號（`銀齡家屬守護網`）高對比行動條碼（QR Code）與三步驟加入教學，長輩與家屬手機掃碼即可開啟雙向防詐與導讀守護。
   - **真實 LINE Messaging API 推播與一鍵無亂碼轉傳**：
     - 點選「💬 用 LINE 傳給家人」或偵測到高風險單據時，自動透過 LINE 官方帳號推播彩色 **Flex Message 導讀／防詐卡片**與完整繁體中文訊息；卡片下方內建 **「💬 點此轉傳給其他好友／群組」** 綠鈕（採用 `https://line.me/R/share?text=` UTF-8 編碼協定，確保繁體中文 100% 正常顯示、不產生問號亂碼）與 **「📞 手機撥打 165 反詐騙專線」** 按鈕。
     - **跨平台直接喚起電腦版 LINE（macOS / Windows）**：於電腦端操作時，透過 `POST /api/family/line/open` 直接喚起原生 `LINE` 桌面應用程式（不跳轉至 `www.line.me/tw` 網頁），並自動將完整 UTF-8 繁體中文訊息複製至系統剪貼簿（可直接 `Cmd+V` / `Ctrl+V` 貼上）。
   - **LINE Webhook 雙向對話回覆 ＆ LINE 拍單據同步網頁**：
     - **家屬 LINE 打字即時回傳**：家屬在手機 LINE 官方帳號聊天室直接打字回覆，透過 Webhook 即時寫入 SQLite，長輩網頁端自動顯示家屬的安心叮嚀。
     - **LINE 聊天室拍單據 AI 即時導讀**：在 LINE 聊天室直接拍攝或上傳金融文件照片，AI 即時於 LINE 回傳五題白話導讀卡片，並透過前端背景自動輪詢同步呈現於網頁主畫面與收集庫。
   - **長輩友善超大字體「六宮格圖文選單 (Rich Menu 2500×1686)」**：後端以 Pillow 動態繪製超大字體（主標 142px、副標 78px）之六宮格圖文選單（拍金融單據、防詐警報提醒、一鍵回覆長輩、臨櫃應備四寶、撥打 165 專線、分享守護給家人），支援一鍵部署至 LINE 官方帳號。

5. **步驟 04：SQLite 辨識結果收集庫 (`backend/history_store.py` & `HistoryVaultView.jsx`)**
   - 每次「真實檔案上傳」或「LINE 聊天室傳圖」之辨識結果皆自動寫入後端 SQLite 關聯式資料庫（`backend/data/silver_finance.db`；內建範例測試不計入收集庫，確保歷史紀錄純淨），支援分類篩選、關鍵字搜尋、單筆刪除、人工修正及 **CSV (Excel 可開) / JSON 報表匯出**。

---

## 二、多引擎金融文件 AI 辨識與 LINE 雙向守護架構

針對金融通知單常見的**「斜向防偽浮水印、紙張陰影、底線緊貼日期、細明體小字」**等辨識場景，本系統實作 **「本地多通道金融詞典 OCR ＋ Google Gemini 3 Flash VLM ＋ OpenAI ChatGPT (GPT-4o Vision)」** 三種可切換辨識引擎，並串接 **LINE Messaging API 與 Webhook 雙向通道**：

```mermaid
flowchart LR
    A["📸 長輩拍攝／網頁上傳／LINE 傳圖<br/>(銀行通知 / 保單 / 基金 / 帳單)"] --> B["🛡️ 階段一：地端影像前處理與個資遮罩<br/>(光線校正 / 去陰影二值化 / 細字加粗 / 個資遮罩)"]
    B --> C{"🔍 階段二：AI 視覺與文字擷取層"}
    C -->|"1. 預設免金鑰模式 (Local Mode)"| D["⚙️ 多通道繁中 OCR + 金融專有名詞糾錯字典<br/>(Gamma 筆畫加粗 / 去浮水印 + N-gram 金融詞庫修復)"]
    C -->|"2. Google 視覺大模型 (AIzaSy... / AQ...)"| E["✨ Google Gemini 3 Flash VLM<br/>(免切字直接看圖理解上下文、手寫字與重點座標)"]
    C -->|"3. OpenAI 視覺大模型 (sk-...)"| F["🤖 OpenAI ChatGPT (GPT-4o Vision)<br/>(高精準度多模態看圖解析複雜表格與勾選框)"]
    D --> G["🧠 階段三：高齡白話導讀、重點框定位與 165 防詐推論<br/>(固定五題白話文 / 辦理步驟 / 應備清單 / 國台語講稿)"]
    E --> G
    F --> G
    G --> H["🗄️ 階段四：SQLite 資料庫與真實 LINE 雙向守護網<br/>(Flex 防詐卡片推播 / 電腦與手機 LINE 轉傳 / Webhook 家屬雙向回覆)"]
```

| 核心機制 | 對應程式模組 | 核心優勢與解決痛點 | 啟用方式 |
| :--- | :--- | :--- | :--- |
| **1. 本地多通道 OCR ＋ 金融詞典糾錯** | `backend/ocr_engine.py` | 結合「`autocontrast` 去紙張陰影」、「小圖 Gamma 筆畫加粗」、「155 閾值去浮水印二值化」與「台灣金融專有名詞 N-gram 模糊糾錯字典（`_post_correct_financial_ocr`）」及官方網域識別（如 `@ctbcbank.com` → 中國信託商業銀行）。 | **預設自動啟用**（免填任何 API Key 即可直接上傳照片離線辨識）。 |
| **2. Google Gemini 3 Flash VLM** | `frontend/src/App.jsx` & `backend/ai_analyzer.py` | **免除傳統 OCR 逐字切塊誤差**，直接將影像輸入 Google `gemini-3-flash-preview` / `gemini-3.1-flash-lite-preview` 多模態模型，一步生成「固定五題白話問答」、「重點段落座標」與「國／台語朗讀稿」。 | 於前台「防詐規則庫＆AI設定」填入 **Gemini API Key (`AIzaSy...` 或 `AQ...`)**，可點擊 **「🔌 測試 API Key 連線」** 即時驗證並自動記憶於瀏覽器。 |
| **3. OpenAI ChatGPT (GPT-4o Vision)** | `frontend/src/App.jsx` & `backend/ai_analyzer.py` | 透過 OpenAI `gpt-4o` 多模態視覺模型直接看圖解析複雜金融單據、手寫批註與勾選框，強制輸出結構化 JSON 導讀結果。 | 於前台「防詐規則庫＆AI設定」填入 **OpenAI API Key (`sk-...`)** 即自動切換。 |
| **4. LINE 官方帳號雙向防詐與導讀 Bot** | `backend/family_guardian.py` & `backend/webhook_tunnel.py` | 支援 LINE Flex Message 推播、長輩友善超大字體六宮格 Rich Menu、LINE 傳圖即時 AI 五題導讀、家屬打字雙向同步回網頁，以及跨平台（macOS / Windows / 手機）無亂碼 LINE 轉傳。 | 於「家屬守護端」掃描 QR Code 加入官方帳號好友，可一鍵發送測試卡片或更新六宮格圖文選單。 |
| **5. 人機協同微調機制 (Human-in-the-Loop)** | `EditRecordModal.jsx` + `PUT /api/history/{id}` | 針對極端反光、摺痕或手寫字跡，提供「修改 OCR 原文一鍵重新生成導讀」與「直接手動修改欄位」雙模式。 | 點選畫面右上角或紀錄卡上的 **「✏️ 修正辨識結果」** 即可即時修改並寫入 SQLite。 |

---

## 三、SQLite 關聯式資料庫設計 (`backend/data/silver_finance.db`)

後端透過 `backend/database.py` 建立標準 SQLite 關聯式資料庫，核心資料表如下：

1. **`recognition_records`（文件辨識與五題導讀紀錄表）**：儲存每次實際上傳照片或 LINE 傳圖之檔案資訊、發件機構、文件分類、辦理期限、五題白話問答（`q1_what_is_it` ~ `q5_important_notes`）、重點框座標（`highlights`）、OCR 原文、個資遮罩文本與防詐判定結果。
2. **`family_notifications`（家屬防詐推播與 LINE 雙向回覆紀錄表）**：記錄長輩分享或高風險自動觸發之 LINE 推播通知狀態，以及家屬從真實 LINE 官方帳號傳回的安心叮嚀留言（支援單筆刪除與全部清空）。
3. **`scam_rules`（165 防詐關鍵字與異常要求規則表）**：儲存六大高風險詐騙規則、嚴重等級、比對關鍵字與防詐解析說明。

---

## 四、快速啟動與環境設定方式

### 方法一：一鍵啟動前後端
```bash
chmod +x start.sh
./start.sh
```

### 方法二：分別啟動後端、LINE Webhook 通道與前端

1. **啟動 Python FastAPI 後端 (Port 8001)**：
   ```bash
   cd backend
   python3 -m venv venv
   ./venv/bin/pip install -r requirements.txt
   ./venv/bin/uvicorn main:app --host 127.0.0.1 --port 8001 --reload
   ```
2. **（選填）啟動 LINE Webhook 自動同步通道**：
   若需在本機接收手機 LINE 傳來的單據照片與家屬雙向文字回覆，可執行內建通道服務（將自動建立 HTTPS 公開網址並透過 LINE API 更新 Webhook Endpoint）：
   ```bash
   ./backend/venv/bin/python backend/webhook_tunnel.py
   ```
3. **啟動 React 前端 (Port 5173)**：
   ```bash
   cd frontend
   npm install
   npm run dev
   ```
   *(選填：可於 `frontend/.env.local` 設定 `VITE_GEMINI_API_KEY=您的金鑰`，或直接於網頁右上角「防詐規則庫＆AI設定」視窗中輸入並測試連線；所有 API Key 與 LINE 權杖皆設定於 `.gitignore` 保護，不會上傳至公開 Git 儲存庫。)*
4. 打開瀏覽器前往：**http://localhost:5173**
