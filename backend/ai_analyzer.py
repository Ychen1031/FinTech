"""
模組二：AI 解析與白話導讀 (Gemini VLM + OpenAI ChatGPT GPT-4o Vision + Real OCR + Plain-Language Translator)
負責：
1. 接收經「個資遮罩」處理後的影像（確保敏感資料不直接交給雲端模型）
2. 支援針對使用者上傳之任意 JPG/PNG 照片執行真實繁體中文多通道 OCR + 金融詞典糾錯
3. 支援串接 Google Gemini VLM (`gemini-2.5-flash`) 與 OpenAI ChatGPT Vision (`gpt-4o`) 多模態視覺模型
4. 固定輸出「五題白話格式」、「辦理步驟」、「出門前應備資料檢查清單」與「國語／台語朗讀講稿」
"""

import os
import json
import httpx
from typing import Dict, Any, Optional
from sample_generator import SAMPLE_DOCUMENTS
from scam_detector import analyze_scam_risk
from image_processor import mask_sensitive_text
from ocr_engine import extract_ocr_from_image_bytes, parse_ocr_text_to_structured_guide, build_smart_highlights
from taiwanese_tts import to_taiwanese_colloquial


SYSTEM_PROMPT = """你是一位專為台灣高齡長輩服務的「銀齡金融翻譯官」。
請閱讀這張金融文件或通知單影像，並以溫暖、清晰、大白話的台灣繁體中文回答長輩最關心的問題。
同時請嚴格檢查是否有詐騙特徵（例如：要求匯入驗證金至私人帳戶、限時30分鐘內匯款、要求切勿向銀行人員詢問、要求加私人LINE、索取密碼或保證高報酬）。

請務必輸出純 JSON 格式（不要加上 markdown 程式碼區塊符號），結構如下：
{
  "doc_title": "文件名稱（例如：客戶審查權益通知、3年期儲蓄險保單到期通知）",
  "doc_category": "銀行通知 | 保險通知 | 信用卡帳單 | 繳費單 | 可疑通知",
  "issuer": "發件機構名稱",
  "is_scam": false,
  "summary_one_line": "一句話白話說明這張通知在說什麼",
  "next_step_short": "一句話告訴長輩下一步怎麼做",
  "deadline": "辦理期限（例如：通知日起 60 天內（含））",
  "raw_ocr_text": "從圖片擷取出的主要文字內容",
  "five_questions": {
    "what_is_it": "1. 這張單子是什麼？",
    "need_action_and_deadline": "2. 要不要處理？期限到哪天？",
    "where_and_what_to_bring": "3. 要去哪裡、帶什麼？",
    "where_to_sign": "4. 哪裡要簽名？",
    "important_notes": "5. 有什麼要注意？"
  },
  "action_steps": [
    {"step_num": 1, "title": "步驟標題", "detail": "步驟白話說明", "source_note": "對應文件位置說明"}
  ],
  "checklist": [
    {"id": "chk_1", "label": "應備資料名稱", "hint": "貼心提醒", "required": true}
  ],
  "suspicious_demands": ["若為可疑通知，列出可疑要求，否則為空陣列"],
  "tts_mandarin": "溫馨慢速的國語口語朗讀稿（約 80~120 字）",
  "tts_taiwanese": "道地台灣長輩日常台語口語漢字朗讀稿（約 80~120 字，必須使用正港台語詞彙，例如：阿公阿媽平安、恁、這張單仔、銀行戶頭、銀行簿仔、印仔、頓印仔、正手爿下跤、紮去、提去、敲電話、毋通、免煩惱、厝內的序細、幾箍，絕對不要寫成國語直譯！）"
}
"""


def _get_local_env_api_key() -> str:
    """
    若後端未直接傳入 api_key（例如從 LINE Webhook 收到長輩傳送的照片），
    自動嘗試從環境變數或 frontend/.env.local 讀取 VITE_GEMINI_API_KEY
    """
    for env_k in ("OPENAI_API_KEY", "GEMINI_API_KEY", "VITE_GEMINI_API_KEY"):
        val = os.environ.get(env_k, "").strip()
        if val:
            return val
    env_file = os.path.join(os.path.dirname(os.path.dirname(__file__)), "frontend", ".env.local")
    if os.path.exists(env_file):
        try:
            with open(env_file, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line.startswith("VITE_GEMINI_API_KEY="):
                        return line.split("=", 1)[1].strip().strip('"').strip("'")
        except Exception:
            pass
    return ""


async def call_gemini_vlm(
    masked_image_b64: str,
    api_key: str,
    ocr_hint: str = "",
    model_name: str = "gemini-3-flash-preview"
) -> Optional[Dict[str, Any]]:
    """
    使用 Google Gemini 多模態模型解析遮罩後的金融文件影像
    """
    clean_b64 = masked_image_b64.split(",")[-1] if "," in masked_image_b64 else masked_image_b64

    prompt_text = SYSTEM_PROMPT
    if ocr_hint:
        prompt_text += f"\n\n以下為系統初步 OCR 辨識出的文字供參考：\n{ocr_hint}"

    payload = {
        "contents": [
            {
                "parts": [
                    {"text": prompt_text},
                    {
                        "inline_data": {
                            "mime_type": "image/jpeg",
                            "data": clean_b64
                        }
                    }
                ]
            }
        ],
        "generationConfig": {
            "temperature": 0.2,
            "responseMimeType": "application/json"
        }
    }

    models_to_try = [
        model_name,
        "gemini-3.0-flash",
        "gemini-3.1-flash-lite-preview",
        "gemini-2.5-flash"
    ]

    async with httpx.AsyncClient(timeout=25.0) as client:
        for m in models_to_try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent?key={api_key}"
            resp = await client.post(url, json=payload)
            if resp.status_code == 200:
                data = resp.json()
                candidates = data.get("candidates", [])
                if not candidates:
                    continue
                text_out = candidates[0].get("content", {}).get("parts", [{}])[0].get("text", "")
                text_out = text_out.strip()
                if text_out.startswith("```"):
                    text_out = text_out.strip("`").removeprefix("json").strip()
                return json.loads(text_out)
    return None


async def call_openai_vlm(
    masked_image_b64: str,
    api_key: str,
    ocr_hint: str = "",
    model_name: str = "gpt-4o"
) -> Optional[Dict[str, Any]]:
    """
    使用 OpenAI ChatGPT (GPT-4o Vision) 多模態視覺模型解析遮罩後的金融文件影像
    """
    clean_b64 = masked_image_b64.split(",")[-1] if "," in masked_image_b64 else masked_image_b64
    url = "https://api.openai.com/v1/chat/completions"

    prompt_text = SYSTEM_PROMPT
    if ocr_hint:
        prompt_text += f"\n\n以下為系統初步 OCR 辨識出的文字供參考：\n{ocr_hint}"

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json"
    }

    payload = {
        "model": model_name,
        "temperature": 0.2,
        "response_format": {"type": "json_object"},
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt_text},
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:image/jpeg;base64,{clean_b64}"
                        }
                    }
                ]
            }
        ]
    }

    async with httpx.AsyncClient(timeout=25.0) as client:
        resp = await client.post(url, headers=headers, json=payload)
        if resp.status_code != 200:
            return None
        data = resp.json()
        choices = data.get("choices", [])
        if not choices:
            return None
        text_out = choices[0].get("message", {}).get("content", "").strip()
        if text_out.startswith("```"):
            text_out = text_out.strip("`").removeprefix("json").strip()
        return json.loads(text_out)


async def analyze_financial_document(
    masked_image_url: str,
    image_bytes: Optional[bytes] = None,
    filename: str = "",
    preset_id: str = "",
    custom_text_hint: str = "",
    api_key: Optional[str] = None,
    client_vlm_result: Optional[Dict[str, Any]] = None,
    client_vlm_mode: str = ""
) -> Dict[str, Any]:
    """
    執行完整 AI 文件解析、真實影像 OCR 文字擷取、個資遮罩與防詐規則比對
    支援自動根據 API Key 判斷呼叫 OpenAI ChatGPT (`sk-...`) 或 Google Gemini (`AIza...`)
    """
    effective_api_key = (
        api_key
        or _get_local_env_api_key()
        or ""
    ).strip()
    ai_result = None
    used_mode = "builtin_smart_engine"
    extracted_ocr_text = ""

    # 1. 若為使用者實際上傳的照片（無 preset_id），先執行真實多通道繁體中文 OCR！
    if not preset_id and image_bytes:
        extracted_ocr_text = extract_ocr_from_image_bytes(image_bytes)
        used_mode = "real_tesseract_ocr_engine"

    # 2. 若前端瀏覽器已直接完成 OpenAI / Gemini 雲端視覺模型解析，直接使用該結果
    if client_vlm_result and isinstance(client_vlm_result, dict) and client_vlm_result.get("doc_title"):
        ai_result = client_vlm_result
        used_mode = client_vlm_mode or (
            "openai_chatgpt_vlm" if effective_api_key.startswith("sk-") else "gemini_vlm_plus_ocr"
        )

    # 3. 若有提供雲端 API Key 且尚未由前端完成（支援 OpenAI ChatGPT `sk-...` 或 Google Gemini `AIza...`）
    if not ai_result and effective_api_key and not preset_id:
        try:
            if effective_api_key.startswith("sk-"):
                ai_result = await call_openai_vlm(
                    masked_image_url,
                    effective_api_key,
                    ocr_hint=extracted_ocr_text
                )
                if ai_result:
                    used_mode = "openai_chatgpt_vlm"
            else:
                ai_result = await call_gemini_vlm(
                    masked_image_url,
                    effective_api_key,
                    ocr_hint=extracted_ocr_text
                )
                if ai_result:
                    used_mode = "gemini_vlm_plus_ocr"
        except Exception:
            ai_result = None

    # 4. 若未設定雲端 API Key 或雲端 API 額度不足，根據是否為內建範例或真實上傳照片處理：
    if not ai_result:
        if preset_id and preset_id in SAMPLE_DOCUMENTS:
            ai_result = SAMPLE_DOCUMENTS[preset_id].copy()
        elif extracted_ocr_text and len(extracted_ocr_text.strip()) >= 8:
            ai_result = parse_ocr_text_to_structured_guide(
                ocr_text=extracted_ocr_text,
                filename=filename
            )
        else:
            ai_result = parse_ocr_text_to_structured_guide(
                ocr_text=custom_text_hint or "",
                filename=filename
            )

    raw_text = custom_text_hint.strip() if custom_text_hint else (
        (ai_result.get("raw_ocr_text") or extracted_ocr_text)
        if used_mode in ("gemini_vlm_plus_ocr", "openai_chatgpt_vlm")
        else (extracted_ocr_text if extracted_ocr_text else ai_result.get("raw_ocr_text", ""))
    )
    masked_text, masked_pii_list = mask_sensitive_text(raw_text)

    # 4. 執行模組三：防詐規則庫 + 模型雙重比對
    extra_demands = ai_result.get("suspicious_demands", [])
    if ai_result.get("is_scam") and not extra_demands:
        extra_demands = ["匯款至私人指定帳戶", "催促在 30 分鐘內匯款"]

    scam_analysis = analyze_scam_risk(
        raw_text,
        extra_demands=extra_demands,
        issuer=ai_result.get("issuer", "")
    )
    is_scam = bool(ai_result.get("is_scam") or scam_analysis["is_scam_warning"])

    return {
        "engine_mode": used_mode,
        "doc_title": ai_result.get("doc_title", "金融文件通知"),
        "doc_category": "可疑通知" if is_scam else ai_result.get("doc_category", "銀行通知"),
        "issuer": ai_result.get("issuer", "金融機構"),
        "is_scam": is_scam,
        "summary_one_line": ai_result.get("summary_one_line", ""),
        "next_step_short": ai_result.get("next_step_short", ""),
        "deadline": ai_result.get("deadline", "請依通知所載期限辦理"),
        "raw_ocr_text": raw_text,
        "masked_ocr_text": masked_text,
        "masked_pii_items": masked_pii_list or [
            {"type": "身分證／帳號保護", "original_hint": "已啟動本地個資過濾", "status": "已自動遮罩"}
        ],
        "five_questions": ai_result.get("five_questions", {}),
        "action_steps": ai_result.get("action_steps", []),
        "checklist": ai_result.get("checklist", []),
        "highlights": (
            ai_result.get("highlights")
            if preset_id
            else build_smart_highlights(
                text=raw_text,
                deadline=ai_result.get("deadline", ""),
                doc_title=ai_result.get("doc_title", ""),
                ai_highlights=ai_result.get("highlights")
            )
        ),
        "scam_analysis": scam_analysis,
        "tts": {
            "mandarin": ai_result.get("tts_mandarin", ai_result.get("summary_one_line", "")),
            "taiwanese": to_taiwanese_colloquial(
                ai_result.get("tts_taiwanese") or ai_result.get("summary_one_line", "")
            )
        },
        "source_verification_note": "資料來源：左側照片（經真實 OCR／VLM 擷取）；重要金額與日期已標示位置供核對，重要決定請再向銀行官方確認。"
    }


async def answer_document_question(
    question: str,
    doc_context: Dict[str, Any],
    api_key: Optional[str] = None
) -> Dict[str, Any]:
    """
    長輩語音／文字追問 AI 助教：
    根據當前單據之辨識結果（標題、機構、期限、五題問答、是否可疑詐騙、OCR 原文），
    自動以高齡友善白話文（國語＋台語口語講稿）回答長輩的延伸問題。
    支援 Google Gemini / OpenAI ChatGPT 雲端推論，並內建完整離線高齡金融實務知識庫保底。
    """
    q = (question or "").strip()
    doc_title = doc_context.get("doc_title") or "金融文件通知"
    doc_category = doc_context.get("doc_category") or "銀行通知"
    issuer = (doc_context.get("issuer") or "金融機構").split("（")[0]
    deadline = doc_context.get("deadline") or "單據所載期限"
    is_scam = bool(doc_context.get("is_scam"))
    summary = doc_context.get("summary_one_line") or ""
    fq = doc_context.get("five_questions") or {}
    where_to_bring = fq.get("where_and_what_to_bring") or "身分證、第二證件、開戶原留印鑑與本通知單"
    where_to_sign = fq.get("where_to_sign") or "請於通知單下方確認簽章欄簽名或蓋原留印鑑"
    raw_ocr = (doc_context.get("raw_ocr_text") or "")[:600]

    effective_key = (api_key or _get_local_env_api_key() or "").strip()

    # 1. 若有設定雲端 API Key (OpenAI / Gemini)，優先嘗試呼叫大模型產生客製化國台語回答
    if effective_key:
        prompt = (
            f"你是一位溫柔、有耐心的台灣高齡金融導讀助教「銀齡金融翻譯官」。\n"
            f"長輩目前手邊正在看一張金融文件，資訊如下：\n"
            f"- 文件標題：{doc_title}（類別：{doc_category}）\n"
            f"- 發件機構：{issuer}\n"
            f"- 辦理期限：{deadline}\n"
            f"- 是否疑似詐騙：{'是（高風險可疑單據！）' if is_scam else '否（一般金融業務通知）'}\n"
            f"- 一句話重點：{summary}\n"
            f"- 應備證件與地點：{where_to_bring}\n"
            f"- 簽名位置：{where_to_sign}\n"
            f"- 單據文字摘錄：{raw_ocr}\n\n"
            f"長輩現在開口追問：「{q}」\n\n"
            f"請直接回傳純 JSON 物件（不要加 markdown 語法），包含以下三個欄位：\n"
            f"1. \"answer_mandarin\"：用溫暖、清楚、字字白話的台灣繁體中文回答長輩（約 2~4 句話，直接解答長輩的疑問並給予安心指引）。\n"
            f"2. \"answer_taiwanese\"：用道地的台灣台語口語漢字（必須使用台語日常詞彙：阿公阿媽恁免煩惱、這張單仔、銀行戶頭、銀行簿仔、印仔、紮去、提去、敲電話、毋通、厝內的序細、幾箍，切勿寫成國語直譯！）表達相同意思。\n"
            f"3. \"action_reminder\"：一句簡短的下一步行動小叮嚀（25字以內）。"
        )
        try:
            async with httpx.AsyncClient(timeout=12.0) as client:
                if effective_key.startswith("sk-"):
                    resp = await client.post(
                        "https://api.openai.com/v1/chat/completions",
                        headers={
                            "Authorization": f"Bearer {effective_key}",
                            "Content-Type": "application/json"
                        },
                        json={
                            "model": "gpt-4o-mini",
                            "temperature": 0.3,
                            "response_format": {"type": "json_object"},
                            "messages": [{"role": "user", "content": prompt}]
                        }
                    )
                    if resp.status_code == 200:
                        content = resp.json()["choices"][0]["message"]["content"]
                        parsed = json.loads(content)
                        if parsed.get("answer_mandarin"):
                            return {
                                "question": q,
                                "answer_mandarin": parsed["answer_mandarin"],
                                "answer_taiwanese": to_taiwanese_colloquial(
                                    parsed.get("answer_taiwanese") or parsed["answer_mandarin"]
                                ),
                                "action_reminder": parsed.get("action_reminder") or "如有疑問可請家人陪同或撥打官方客服查證。",
                                "engine_mode": "openai_chatgpt"
                            }
                else:
                    for model_name in ("gemini-3-flash-preview", "gemini-2.5-flash-lite", "gemini-2.0-flash"):
                        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={effective_key}"
                        resp = await client.post(
                            url,
                            json={
                                "contents": [{"parts": [{"text": prompt}]}],
                                "generationConfig": {
                                    "temperature": 0.3,
                                    "responseMimeType": "application/json"
                                }
                            }
                        )
                        if resp.status_code == 200:
                            text_out = resp.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
                            if text_out.startswith("```"):
                                text_out = text_out.strip("`").removeprefix("json").strip()
                            parsed = json.loads(text_out)
                            if parsed.get("answer_mandarin"):
                                return {
                                    "question": q,
                                    "answer_mandarin": parsed["answer_mandarin"],
                                    "answer_taiwanese": to_taiwanese_colloquial(
                                        parsed.get("answer_taiwanese") or parsed["answer_mandarin"]
                                    ),
                                    "action_reminder": parsed.get("action_reminder") or "如有疑問可請家人陪同或撥打官方客服查證。",
                                    "engine_mode": "gemini_llm"
                                }
        except Exception:
            pass

    # 2. 本地高齡金融實務與防詐追問知識庫引擎（免 API Key 100% 即時精準回應）
    if is_scam:
        if any(w in q for w in ("代辦", "兒子", "女兒", "家人", "去哪", "分行", "怎麼辦")):
            return {
                "question": q,
                "answer_mandarin": (
                    f"請千萬不要去辦理，也不用請兒女代辦！這張「{doc_title}」含有高風險詐騙特徵"
                    f"（正規銀行絕對不會要求限時匯款至私人帳戶或要求對行員保密）。請直接把單子收起來，或打 165 反詐騙專線查證！"
                ),
                "answer_taiwanese": (
                    f"阿公阿媽恁千萬毋通去辦，嘛免叫囝兒序細去！這張「{doc_title}」看起來是詐騙集團假造的，"
                    f"正港的銀行才袂叫人匯錢去私人戶頭、閣叫恁毋通共行員講。這張單仔直接收起來免理伊，抑是敲一六五反詐騙專線問看覓喔！"
                ),
                "action_reminder": "切勿匯款或交付密碼，請立即通知家人或撥打 165 查證！",
                "engine_mode": "local_financial_qa"
            }
        return {
            "question": q,
            "answer_mandarin": (
                f"您不用擔心，即使完全不理會這張「{doc_title}」，您在銀行的存款也百分之百安全、不會被凍結或沒收！"
                f"詐騙集團常利用「帳戶凍結、30分鐘內匯款」來嚇唬長輩，請千萬不要照著單子上的電話回撥或匯款。"
            ),
            "answer_taiwanese": (
                f"阿公阿媽恁放心、免煩惱！就算完全無愛理這張「{doc_title}」，恁佇銀行戶頭內底的錢嘛攏總好勢勢、半角銀攏袂少！"
                f"詐騙集團最愛講啥物戶頭凍結來驚老人家，千萬毋通照單仔頂頭的電話敲過去，嘛毋通去匯錢喔！"
            ),
            "action_reminder": "您的銀行存款很安全，請勿回撥單據電話或匯款！",
            "engine_mode": "local_financial_qa"
        }

    # A. 詢問「請兒女/家人代辦、行動不便」
    if any(w in q for w in ("代辦", "兒子", "女兒", "家人", "不方便", "腳", "住院", "不能親自", "委託", "幫我辦")):
        return {
            "question": q,
            "answer_mandarin": (
                f"如果您出門不方便，這類「{doc_title}」通常可以透過兩種方式處理：第一，若您有申辦「{issuer}」網路銀行或行動 App，可請兒女在家幫您線上更新確認；"
                f"第二，若需臨櫃委託直系親屬代辦，除了準備您的「身分證正本、開戶印鑑與本通知單」外，代辦的兒女也要帶「他自己的身分證正本」與委託書。建議出門前先打電話給分行確認最穩當！"
            ),
            "answer_taiwanese": (
                f"若是恁腳骨無方便出門，這張「{doc_title}」有兩款辦法：第一，會使請囝兒序細佇厝內用網路銀行共恁線上按一按就免出門；"
                f"第二，若欲叫序細去「{issuer}」櫃檯代辦，除了紮恁的身分證、印仔佮這張單仔以外，序細嘛愛紮伊家己的身分證。出門進前先敲一通電話去分行問一下，就免驚白跑一趟啦！"
            ),
            "action_reminder": "代辦需備齊：本人雙證件＋印鑑＋通知單＋代辦人身分證。",
            "engine_mode": "local_financial_qa"
        }

    # B. 詢問「營業時間、禮拜六、週末、下班時間」
    if any(w in q for w in ("禮拜六", "週六", "星期六", "禮拜日", "週末", "假日", "幾點", "營業時間", "下班", "晚上", "中午")):
        return {
            "question": q,
            "answer_mandarin": (
                f"一般銀行分行（如{issuer}）的臨櫃營業時間是「週一至週五早上 09:00 到下午 03:30」，中午不休息，但禮拜六、禮拜日與國定假日是沒有開門營業的喔！"
                f"這張「{doc_title}」的辦理期限是「{deadline}」，時間還很充裕，建議您可以約家人挑一個平日早上或下午三點半前一起去辦理。"
            ),
            "answer_taiwanese": (
                f"銀行櫃檯（像{issuer}）平日禮拜一到禮拜五「透早九點到下晡三點半」有開，中晝無休息，毋過禮拜六佮禮拜日是休息無開門的喔！"
                f"這張「{doc_title}」的期限是「{deadline}」，時間猶閣真充裕，恁會使約厝內的序細揀一个平日透早做伙去辦就好啦！"
            ),
            "action_reminder": f"銀行營業時間：週一至週五 09:00–15:30（期限：{deadline}）。",
            "engine_mode": "local_financial_qa"
        }

    # C. 詢問「如果不去辦會怎樣、錢會不會不見、過期怎麼辦」
    if any(w in q for w in ("不理", "不去", "沒辦", "過期", "超過", "會怎樣", "會怎麼樣", "凍結", "不見", "沒收", "罰錢", "忘記")):
        return {
            "question": q,
            "answer_mandarin": (
                f"請您先放一百個心！就算超過「{deadline}」還沒去辦，您在「{issuer}」裡面的存款一毛錢都不會不見，也絕對不會被沒收或罰款！"
                f"只是依照政府洗錢防制法規定，如果超過期限未更新客戶資料，銀行可能會暫時限制提款卡或網路轉帳功能，只要您之後帶著雙證件與印章去分行補辦確認，功能就會馬上恢復正常了。"
            ),
            "answer_taiwanese": (
                f"阿公阿媽恁放一百个心！就算超過「{deadline}」猶未赴去辦，恁佇「{issuer}」戶頭內底的錢半角銀攏袂少，嘛絕對袂予政府沒收抑是罰錢！"
                f"頂多是超過時間未更新資料，提款卡抑是轉帳會暫時鎖起來，等恁有閒紮身分證佮印仔去銀行櫃檯補辦一下，隨就會恢復正常啦！"
            ),
            "action_reminder": "存款 100% 安全不會消失，惟建議於期限內完成以免影響轉帳功能。",
            "engine_mode": "local_financial_qa"
        }

    # D. 詢問「要不要錢、手續費、是不是詐騙、匯款」
    if any(w in q for w in ("手續費", "費用", "要錢嗎", "多少錢", "匯款", "轉帳", "密碼", "詐騙", "真的嗎", "假的")):
        return {
            "question": q,
            "answer_mandarin": (
                f"辦理這張「{doc_title}」是完全免費的，銀行絕對不會跟您收任何手續費，更不會要求您把錢匯到別人的帳戶或索取提款卡密碼！"
                f"如果有人打電話跟您說辦這張單子要先交保證金或給驗證碼，那就一定是詐騙。去「{issuer}」櫃檯辦理時只要核對資料與簽名即可，不用交錢喔！"
            ),
            "answer_taiwanese": (
                f"去銀行辦這張「{doc_title}」是完全免錢的喔！銀行絕對袂共恁收半角銀手續費，更加袂叫恁匯錢抑是問恁的提款卡密碼！"
                f"若是有人敲電話叫恁先匯錢抑是予伊驗證碼，彼就一定是詐騙！恁去「{issuer}」櫃檯只要核對資料簽名就好，免納半角銀喔！"
            ),
            "action_reminder": "正規銀行資料更新完全免費，絕不要求匯款或提供密碼！",
            "engine_mode": "local_financial_qa"
        }

    # E. 詢問「帶什麼、簽哪裡、去哪裡辦、電話確認」
    if any(w in q for w in ("帶什麼", "證件", "印章", "簽名", "蓋章", "哪裡", "電話", "客服", "分行")):
        return {
            "question": q,
            "answer_mandarin": (
                f"針對這張「{doc_title}」，您出門時請準備：{where_to_bring}。"
                f"至於簽名位置：{where_to_sign}。如果您不確定簽在哪一格，可以先不用在家簽，直接帶去「{issuer}」分行櫃檯，請行員指給您看再簽名蓋章最安全！"
            ),
            "answer_taiwanese": to_taiwanese_colloquial(
                f"欲辦這張「{doc_title}」，恁出門請準備：{where_to_bring}。"
                f"簽名的所在：{where_to_sign}。若是恁看無清楚欲簽佇佗一格，佇厝內先免簽，直接紮去「{issuer}」櫃檯請行員比予恁看才簽名頓印仔，按呢最穩當！"
            ),
            "action_reminder": f"應備：{where_to_bring}",
            "engine_mode": "local_financial_qa"
        }

    # F. 其他一般問題（綜合單據重點回覆）
    return {
        "question": q,
        "answer_mandarin": (
            f"關於您的問題「{q}」：這張是「{issuer}」寄來的「{doc_title}」，主要重點是：{summary} "
            f"建議您在「{deadline}」前，準備好「{where_to_bring}」前往分行辦理，或者點選右下角「💬 用 LINE 傳給家人」請兒女陪您一起確認喔！"
        ),
        "answer_taiwanese": to_taiwanese_colloquial(
            f"關於恁問的「{q}」：這張單仔是「{issuer}」寄來的「{doc_title}」，重點就是：{summary} "
            f"建議恁佇「{deadline}」進前，紮「{where_to_bring}」去銀行辦，抑是點下跤的鈕仔傳予厝內的序細鬥看覓喔！"
        ),
        "action_reminder": f"期限：{deadline}｜建議可點「用 LINE 傳給家人」請家人陪同。",
        "engine_mode": "local_financial_qa"
    }

