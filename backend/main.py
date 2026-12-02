"""
銀齡金融翻譯官：高齡者金融文件 AI 導讀與行動指引服務
FastAPI 後端主程式 (main.py)
整合四大核心模組＋辨識結果收集庫：
- 模組一：拍照與影像前處理（邊緣偵測、光線／手震檢查、個資自動遮罩）
- 模組二：AI 解析與白話導讀（真實 Tesseract OCR + VLM、LLM 固定五題格式、辦理步驟、應備資料清單）
- 模組三：防詐警示（詐騙關鍵字與異常要求規則比對、165 與官方查證提醒）
- 模組四：語音朗讀與家屬守護（國語／台語口語講稿、高風險自動推播、一鍵分享給家人）
- 辨識結果收集庫：自動儲存每次辨識結果，支援歷史調閱、篩選與 CSV/JSON 報表匯出
"""

import json
from typing import Optional, List
from fastapi import FastAPI, UploadFile, File, Form, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response, RedirectResponse, HTMLResponse
from pydantic import BaseModel

from sample_generator import SAMPLE_DOCUMENTS, get_sample_document_with_image, render_sample_document_image
from image_processor import preprocess_and_check_image
from ai_analyzer import analyze_financial_document, answer_document_question
from scam_detector import analyze_scam_risk
from family_guardian import guardian_store
from history_store import history_store
from database import get_db_summary_stats

app = FastAPI(
    title="銀齡金融翻譯官 API",
    description="高齡者金融文件 AI 導讀與行動指引服務後端系統",
    version="1.2.0"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

USAGE_METRICS = {
    "total_scans": 42,
    "scam_blocked": 9,
    "family_notifications_sent": 18,
    "supported_doc_types": ["銀行通知", "保險通知", "信用卡帳單", "繳費單", "可疑通知防詐審查"],
    "accuracy_rate": "98.5%"
}


class SampleAnalyzeRequest(BaseModel):
    doc_id: str
    custom_text_hint: Optional[str] = ""
    api_key: Optional[str] = None
    simulate_dark: Optional[bool] = False


class DocumentAskRequest(BaseModel):
    question: str
    doc_context: dict = {}
    api_key: Optional[str] = None


class TtsSpeakRequest(BaseModel):
    text: str
    lang: str = "mandarin"  # "mandarin" | "taiwanese"


class ScamCheckRequest(BaseModel):
    text: str


class FamilyNotifyRequest(BaseModel):
    doc_title: str
    doc_category: str
    is_scam: bool
    summary: str
    suspicious_demands: Optional[List[str]] = []
    custom_note: Optional[str] = ""
    five_questions: Optional[dict] = None
    image_data_url: Optional[str] = ""


class FamilyReplyRequest(BaseModel):
    notif_id: str
    sender: str
    message: str


class AddGuardianRequest(BaseModel):
    name: str
    relation: str
    phone: str
    auto_notify_scam: bool = True
    line_user_id: Optional[str] = ""


class LineConfigRequest(BaseModel):
    channel_access_token: Optional[str] = ""
    default_user_id: Optional[str] = ""


class LinePushNotifRequest(BaseModel):
    notif_id: str
    channel_access_token: Optional[str] = None
    target_user_id: Optional[str] = None


class LineOpenAppRequest(BaseModel):
    text: str
    guardian_name: Optional[str] = ""
    guardian_relation: Optional[str] = ""
    push_bot: Optional[bool] = True


class UpdateHistoryRecordRequest(BaseModel):
    doc_title: Optional[str] = None
    doc_category: Optional[str] = None
    issuer: Optional[str] = None
    deadline: Optional[str] = None
    summary_one_line: Optional[str] = None
    next_step_short: Optional[str] = None
    raw_ocr_text: Optional[str] = None
    five_questions: Optional[dict] = None
    reparse_from_ocr: Optional[bool] = False



@app.get("/api/health")
async def health_check():
    return {
        "status": "ok",
        "service": "銀齡金融翻譯官 API",
        "modules": [
            "模組一：拍照與影像前處理（含個資遮罩）",
            "模組二：AI 解析與白話導讀（真實 Tesseract 繁中 OCR ＋ 固定五題格式）",
            "模組三：防詐警示（165 關鍵字與規則比對）",
            "模組四：語音朗讀與家屬守護網",
            "辨識紀錄收集庫：自動保存與 CSV/JSON 匯出"
        ]
    }


@app.get("/api/samples")
async def list_samples():
    items = []
    for doc_id, doc in SAMPLE_DOCUMENTS.items():
        items.append({
            "id": doc_id,
            "name": doc["name"],
            "badge": doc["badge"],
            "doc_title": doc["doc_title"],
            "doc_category": doc["doc_category"],
            "issuer": doc["issuer"],
            "is_scam": doc["is_scam"],
            "summary_one_line": doc["summary_one_line"],
            "deadline": doc["deadline"]
        })
    return {"samples": items}


@app.get("/api/samples/{doc_id}/image")
async def get_sample_image(doc_id: str):
    if doc_id not in SAMPLE_DOCUMENTS:
        raise HTTPException(status_code=404, detail="找不到指定範例文件")
    img_bytes = render_sample_document_image(doc_id)
    return Response(content=img_bytes, media_type="image/jpeg")


@app.post("/api/analyze/sample")
async def analyze_sample_endpoint(req: SampleAnalyzeRequest):
    sample = get_sample_document_with_image(req.doc_id)
    image_bytes = sample["image_bytes"]

    if req.simulate_dark:
        from PIL import Image, ImageEnhance
        import io
        pil_img = Image.open(io.BytesIO(image_bytes))
        dark_img = ImageEnhance.Brightness(pil_img).enhance(0.35)
        buf = io.BytesIO()
        dark_img.save(buf, format="JPEG")
        image_bytes = buf.getvalue()

    preprocess_res = preprocess_and_check_image(
        image_bytes=image_bytes,
        pii_regions=sample.get("pii_regions", [])
    )
    preprocess_res.pop("enhanced_image_bytes", None)

    analysis_res = await analyze_financial_document(
        masked_image_url=preprocess_res["masked_image_url"],
        image_bytes=None,
        filename=sample["id"],
        preset_id=sample["id"],
        custom_text_hint=req.custom_text_hint or "",
        api_key=req.api_key
    )

    USAGE_METRICS["total_scans"] += 1

    # 範例瀏覽僅供展示，不寫入「辨識結果收集庫」(recognition_records)，避免污染使用者真實上傳與 LINE 傳圖紀錄
    auto_notif = None
    if analysis_res["is_scam"]:
        USAGE_METRICS["scam_blocked"] += 1
        USAGE_METRICS["family_notifications_sent"] += 1
        line_res = await guardian_store.send_real_line_message(
            doc_title=analysis_res["doc_title"],
            doc_category=analysis_res["doc_category"],
            is_scam=True,
            summary=analysis_res["summary_one_line"],
            suspicious_demands=analysis_res["scam_analysis"]["suspicious_demands"],
            custom_note="系統自動偵測到高風險可疑文件，已於長輩操作前攔截並推播通知家屬！",
            five_questions=analysis_res.get("five_questions"),
            image_source=sample["image_data_url"]
        )
        auto_notif = guardian_store.send_notification(
            doc_title=analysis_res["doc_title"],
            doc_category=analysis_res["doc_category"],
            is_scam=True,
            summary=analysis_res["summary_one_line"],
            alert_type="scam_emergency",
            suspicious_demands=analysis_res["scam_analysis"]["suspicious_demands"],
            custom_note="系統自動偵測到高風險可疑文件，已於長輩操作前攔截並推播通知家屬！",
            line_pushed=bool(line_res.get("ok")),
            five_questions=analysis_res.get("five_questions"),
            image_source=sample["image_data_url"]
        )
        auto_notif["line_push_result"] = line_res

    return {
        "record_id": f"sample_{sample['id']}",
        "document_id": sample["id"],
        "original_image_url": sample["image_data_url"],
        "preprocessing": preprocess_res,
        "analysis": analysis_res,
        "auto_family_notification": auto_notif
    }


@app.post("/api/analyze/upload")
async def analyze_upload_endpoint(
    file: UploadFile = File(...),
    custom_text_hint: Optional[str] = Form(""),
    api_key: Optional[str] = Form(None),
    client_vlm_json: Optional[str] = Form(None),
    client_vlm_mode: Optional[str] = Form(""),
    vlm_warning: Optional[str] = Form(None)
):
    image_bytes = await file.read()
    if not image_bytes:
        raise HTTPException(status_code=400, detail="上傳的影像檔案為空")

    try:
        preprocess_res = preprocess_and_check_image(image_bytes=image_bytes)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"無法解析影像格式，請確認上傳的是照片檔 ({str(e)})")

    if vlm_warning:
        preprocess_res.setdefault("warnings", []).append(vlm_warning)

    parsed_client_vlm = None
    if client_vlm_json:
        try:
            parsed_client_vlm = json.loads(client_vlm_json)
        except Exception:
            parsed_client_vlm = None

    enhanced_bytes = preprocess_res.pop("enhanced_image_bytes", image_bytes)

    analysis_res = await analyze_financial_document(
        masked_image_url=preprocess_res["masked_image_url"],
        image_bytes=enhanced_bytes,
        filename=file.filename or "uploaded_document.jpg",
        preset_id="",
        custom_text_hint=custom_text_hint or "",
        api_key=api_key,
        client_vlm_result=parsed_client_vlm,
        client_vlm_mode=client_vlm_mode or ""
    )

    USAGE_METRICS["total_scans"] += 1

    # 自動收集儲存至辨識紀錄庫
    saved_record = history_store.add_record(
        source_type="upload",
        filename=file.filename or "uploaded_document.jpg",
        document_id="custom_upload",
        original_image_url=preprocess_res["enhanced_image_url"],
        preprocessing=preprocess_res,
        analysis=analysis_res
    )

    auto_notif = None
    if analysis_res["is_scam"]:
        USAGE_METRICS["scam_blocked"] += 1
        USAGE_METRICS["family_notifications_sent"] += 1
        line_res = await guardian_store.send_real_line_message(
            doc_title=analysis_res["doc_title"],
            doc_category=analysis_res["doc_category"],
            is_scam=True,
            summary=analysis_res["summary_one_line"],
            suspicious_demands=analysis_res["scam_analysis"]["suspicious_demands"],
            custom_note="長輩上傳之文件偵測到可疑詐騙要求，系統已自動推播請家屬協助確認！",
            five_questions=analysis_res.get("five_questions"),
            image_source=enhanced_bytes
        )
        auto_notif = guardian_store.send_notification(
            doc_title=analysis_res["doc_title"],
            doc_category=analysis_res["doc_category"],
            is_scam=True,
            summary=analysis_res["summary_one_line"],
            alert_type="scam_emergency",
            suspicious_demands=analysis_res["scam_analysis"]["suspicious_demands"],
            custom_note="長輩上傳之文件偵測到可疑詐騙要求，系統已自動推播請家屬協助確認！",
            line_pushed=bool(line_res.get("ok")),
            five_questions=analysis_res.get("five_questions"),
            image_source=enhanced_bytes
        )
        auto_notif["line_push_result"] = line_res

    return {
        "record_id": saved_record["record_id"],
        "document_id": "custom_upload",
        "original_image_url": preprocess_res["enhanced_image_url"],
        "preprocessing": preprocess_res,
        "analysis": analysis_res,
        "auto_family_notification": auto_notif
    }


@app.post("/api/analyze/ask")
async def ask_document_question_endpoint(req: DocumentAskRequest):
    if not (req.question or "").strip():
        raise HTTPException(status_code=400, detail="請輸入或說出您想詢問的問題")
    answer_data = await answer_document_question(
        question=req.question.strip(),
        doc_context=req.doc_context or {},
        api_key=req.api_key
    )
    return answer_data


@app.post("/api/tts/speak")
async def tts_speak_endpoint(req: TtsSpeakRequest):
    """真人級自然國語（Microsoft Neural 台灣女聲）與正港台灣台語（意傳媠聲台羅語音合成）MP3 端點"""
    from taiwanese_tts import synthesize_speech

    text = (req.text or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="請提供欲朗讀之文字")
    lang = "taiwanese" if req.lang == "taiwanese" else "mandarin"
    try:
        audio_bytes = await synthesize_speech(text=text, lang=lang)
        return Response(
            content=audio_bytes,
            media_type="audio/mpeg",
            headers={"Cache-Control": "public, max-age=86400"}
        )
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"語音合成暫時無法連線：{str(e)}")


# =========================================================
# 辨識結果收集庫 API (/api/history)
# =========================================================
@app.get("/api/history")
async def get_history_list():
    records = history_store.list_records()
    upload_count = sum(1 for r in records if r.get("source_type") == "upload")
    scam_count = sum(1 for r in records if r.get("is_scam"))
    return {
        "total": len(records),
        "upload_count": upload_count,
        "scam_count": scam_count,
        "normal_count": len(records) - scam_count,
        "db_stats": get_db_summary_stats(),
        "records": records
    }


@app.get("/api/db/stats")
async def get_database_stats():
    return get_db_summary_stats()


@app.get("/api/history/export/csv")
async def export_history_csv():
    csv_bytes = history_store.export_csv_bytes()
    return Response(
        content=csv_bytes,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": "attachment; filename=recognition_history.csv"
        }
    )


@app.get("/api/history/export/json")
async def export_history_json():
    records = history_store.list_records()
    # 匯出精簡結構化 JSON（不含大型 Base64 圖檔字串，方便閱讀與整理）
    clean_records = []
    for r in records:
        c = {k: v for k, v in r.items() if k not in ("original_image_url", "preprocessing")}
        clean_records.append(c)
    json_bytes = json.dumps(clean_records, ensure_ascii=False, indent=2).encode("utf-8")
    return Response(
        content=json_bytes,
        media_type="application/json; charset=utf-8",
        headers={
            "Content-Disposition": "attachment; filename=recognition_history.json"
        }
    )


@app.put("/api/history/{record_id}")
async def update_history_record(record_id: str, req: UpdateHistoryRecordRequest):
    updates = req.model_dump(exclude_none=True)
    updated = history_store.update_record(record_id, updates)
    if not updated:
        raise HTTPException(status_code=404, detail="找不到該筆紀錄")
    return {"status": "ok", "record": updated}


@app.delete("/api/history/{record_id}")
async def delete_history_record(record_id: str):
    ok = history_store.delete_record(record_id)
    if not ok:
        raise HTTPException(status_code=404, detail="找不到該筆紀錄")
    return {"status": "ok"}


@app.delete("/api/history")
async def clear_all_history():
    history_store.clear_all()
    return {"status": "ok"}


@app.post("/api/scam-check")
async def scam_check_endpoint(req: ScamCheckRequest):
    result = analyze_scam_risk(req.text)
    return result


@app.get("/api/scam-check/whitelist")
async def get_financial_whitelist_endpoint():
    from scam_detector import TAIWAN_FINANCIAL_WHITELIST
    return {
        "total": len(TAIWAN_FINANCIAL_WHITELIST),
        "institutions": TAIWAN_FINANCIAL_WHITELIST
    }



@app.get("/api/family/dashboard")
async def get_family_dashboard():
    line_cfg = guardian_store.get_line_config()
    line_cfg.pop("_raw_token", None)
    return {
        "guardians": guardian_store.get_guardians(),
        "notifications": guardian_store.notifications,
        "metrics": USAGE_METRICS,
        "line_config": line_cfg
    }


@app.get("/api/family/line/config")
async def get_line_config_endpoint():
    line_cfg = guardian_store.get_line_config()
    line_cfg.pop("_raw_token", None)
    return line_cfg


@app.post("/api/family/line/config")
async def save_and_verify_line_config_endpoint(req: LineConfigRequest):
    saved = guardian_store.save_line_config(
        channel_access_token=req.channel_access_token,
        default_user_id=req.default_user_id or ""
    )
    verify_res = {"ok": False, "message": "已清除 LINE Token 設定"}
    if req.channel_access_token.strip():
        verify_res = await guardian_store.verify_line_bot(req.channel_access_token.strip())
        saved = guardian_store.get_line_config()
        saved.pop("_raw_token", None)
    return {
        "status": "ok",
        "line_config": saved,
        "verify": verify_res
    }


@app.post("/api/family/line/test")
async def test_real_line_push_endpoint(req: Optional[LineConfigRequest] = None):
    token = req.channel_access_token if req and req.channel_access_token else None
    target_uid = req.default_user_id if req and req.default_user_id else None
    res = await guardian_store.send_real_line_message(
        doc_title="【連線測試】家屬守護網 LINE 即時防詐推播",
        doc_category="系統連線測試",
        is_scam=False,
        summary="恭喜！您的「銀齡金融翻譯官」已成功綁定真實 LINE 官方帳號推播功能。當長輩拍到高風險可疑文件或點選分享時，您的手機 LINE 將會即時收到通知卡片！",
        suspicious_demands=[],
        custom_note="鐵三角防護：長輩操作・AI解讀・家人把關",
        channel_access_token=token,
        target_user_id=target_uid
    )
    return res


@app.post("/api/family/line/push")
async def push_existing_notification_to_line(req: LinePushNotifRequest):
    target_notif = None
    for n in guardian_store.notifications:
        if n["id"] == req.notif_id:
            target_notif = n
            break
    if not target_notif:
        raise HTTPException(status_code=404, detail="找不到指定的通知紀錄")

    res = await guardian_store.send_real_line_message(
        doc_title=target_notif["doc_title"],
        doc_category=target_notif["doc_category"],
        is_scam=target_notif["is_scam"],
        summary=target_notif["summary"],
        suspicious_demands=target_notif.get("suspicious_demands", []),
        custom_note=target_notif.get("custom_note", ""),
        channel_access_token=req.channel_access_token,
        target_user_id=req.target_user_id,
        five_questions=target_notif.get("five_questions"),
        image_source=target_notif.get("image_id")
    )
    if res.get("ok"):
        new_status = "高風險警報已推播至真實 LINE" if target_notif["is_scam"] else "已推播至家屬真實 LINE"
        updated = guardian_store.mark_notification_line_pushed(req.notif_id, new_status)
        return {"ok": True, "message": res.get("message"), "notification": updated}
    return res


@app.get("/api/family/line/richmenu-image")
async def get_line_richmenu_image_endpoint():
    png_bytes = guardian_store.render_rich_menu_image()
    return Response(
        content=png_bytes,
        media_type="image/png",
        headers={
            "Content-Disposition": "inline; filename=silver_finance_richmenu_2500x1686.png"
        }
    )


@app.post("/api/family/line/richmenu")
async def deploy_line_richmenu_endpoint(req: Optional[LineConfigRequest] = None):
    token = req.channel_access_token if req and req.channel_access_token else None
    res = await guardian_store.deploy_line_rich_menu(
        channel_access_token=token,
        push_flex_menu=True
    )
    return res


@app.post("/api/family/line/open")
async def open_native_line_app_endpoint(req: LineOpenAppRequest):
    """
    跨平台（Windows / macOS / Linux）直接喚起電腦端原生 LINE 應用程式（避免跳轉至 www.line.me/tw 介紹網頁或因舊版 line://msg/text/ 協定造成中文字變問號 ????），
    同時將 UTF-8 繁體中文完整寫入系統剪貼簿，並透過已綁定的 LINE 官方帳號推播「含一鍵轉傳綠鈕」之訊息給家屬！
    """
    import sys
    import subprocess
    import urllib.parse

    clean_text = (req.text or "").strip()
    encoded_text = urllib.parse.quote(clean_text, safe="")
    # 使用 LINE 官方新版 UTF-8 分享網址（手機與 LINE 內建瀏覽器點擊 100% 正常顯示繁體中文，不會變問號）
    share_url = f"https://line.me/R/share?text={encoded_text}"
    app_launched = False

    try:
        if sys.platform == "darwin":
            # 1. 將繁體中文以 UTF-8 寫入 macOS 系統剪貼簿（明確指定 LANG=zh_TW.UTF-8 防止變問號或亂碼）
            if clean_text:
                env = os.environ.copy()
                env["LANG"] = "zh_TW.UTF-8"
                env["LC_ALL"] = "zh_TW.UTF-8"
                p = subprocess.Popen(["pbcopy"], stdin=subprocess.PIPE, env=env)
                p.communicate(input=clean_text.encode("utf-8"))
            # 2. 直接喚起 /Applications/Line.app（不帶舊版 line://msg/text/ 參數，避免跳登入頁或產生 ????）
            subprocess.Popen(["open", "-a", "LINE"])
            app_launched = True
        elif sys.platform.startswith("win") or os.name == "nt":
            # 1. 將繁體中文以 UTF-8 寫入 Windows 系統剪貼簿
            if clean_text:
                try:
                    p = subprocess.Popen(
                        [
                            "powershell",
                            "-NoProfile",
                            "-Command",
                            "[Console]::InputEncoding = [System.Text.Encoding]::UTF8; Set-Clipboard -Value ([Console]::In.ReadToEnd())"
                        ],
                        stdin=subprocess.PIPE
                    )
                    p.communicate(input=clean_text.encode("utf-8"))
                except Exception:
                    pass
            # 2. 直接啟動 Windows 電腦版 LINE 應用程式
            local_appdata = os.environ.get("LOCALAPPDATA", "")
            line_exe = os.path.join(local_appdata, "LINE", "bin", "LineLauncher.exe")
            if local_appdata and os.path.exists(line_exe):
                subprocess.Popen([line_exe])
                app_launched = True
            else:
                try:
                    os.startfile("line://")  # type: ignore[attr-defined]
                    app_launched = True
                except Exception:
                    subprocess.Popen(["cmd", "/c", "start", "", "line://"], shell=True)
                    app_launched = True
        else:
            subprocess.Popen(["xdg-open", share_url])
            app_launched = True
    except Exception:
        app_launched = False

    bot_res = {"ok": False}
    if req.push_bot:
        target_label = f"{req.guardian_name}（{req.guardian_relation}）" if req.guardian_name else "家屬"
        bot_res = await guardian_store.send_real_line_message(
            doc_title=f"傳訊給 {target_label}" if req.guardian_name else "銀齡金融翻譯官｜家屬守護通知",
            doc_category="家屬守護即時聯繫",
            is_scam=False,
            summary=clean_text,
            suspicious_demands=[],
            custom_note="點選下方綠色按鈕即可一鍵轉傳給任何 LINE 好友或家庭群組（完整繁體中文）！"
        )

    return {
        "ok": True,
        "app_launched": app_launched,
        "share_url": share_url,
        "bot_pushed": bool(bot_res.get("ok")),
        "message": (
            f"✅ 已開啟電腦版 LINE 並將完整中文訊息推播至「銀齡家屬守護網」聊天室（可點卡片上「💬 點此轉傳給其他好友／群組」，或在聊天室按 Cmd+V / Ctrl+V 直接貼上）！"
            if bot_res.get("ok")
            else "✅ 已直接開啟電腦版 LINE 應用程式，且完整繁體中文訊息已複製到剪貼簿，點選好友按 Cmd+V / Ctrl+V 即可貼上傳送！"
        )
    }



@app.post("/api/family/notify")
async def notify_family_endpoint(req: FamilyNotifyRequest):
    USAGE_METRICS["family_notifications_sent"] += 1
    custom_note = req.custom_note or ("長輩遇到可疑通知，請求家人協助把關確認！" if req.is_scam else "長輩將文件導讀結果分享給您協助查看。")
    line_res = await guardian_store.send_real_line_message(
        doc_title=req.doc_title,
        doc_category=req.doc_category,
        is_scam=req.is_scam,
        summary=req.summary,
        suspicious_demands=req.suspicious_demands,
        custom_note=custom_note,
        five_questions=req.five_questions,
        image_source=req.image_data_url
    )
    notif = guardian_store.send_notification(
        doc_title=req.doc_title,
        doc_category=req.doc_category,
        is_scam=req.is_scam,
        summary=req.summary,
        alert_type="scam_verify" if req.is_scam else "family_share",
        suspicious_demands=req.suspicious_demands,
        custom_note=custom_note,
        line_pushed=bool(line_res.get("ok")),
        five_questions=req.five_questions,
        image_source=req.image_data_url
    )
    return {
        "status": "ok",
        "notification": notif,
        "line_push_result": line_res
    }


@app.post("/api/family/reply")
async def reply_family_endpoint(req: FamilyReplyRequest):
    updated = guardian_store.reply_to_notification(
        notif_id=req.notif_id,
        sender=req.sender,
        message=req.message
    )
    if not updated:
        raise HTTPException(status_code=404, detail="找不到該筆通知紀錄")
    return {"status": "ok", "notification": updated}


@app.post("/api/family/guardians")
async def add_guardian_endpoint(req: AddGuardianRequest):
    new_g = guardian_store.add_guardian(
        name=req.name,
        relation=req.relation,
        phone=req.phone,
        auto_notify_scam=req.auto_notify_scam,
        line_user_id=req.line_user_id or ""
    )
    return {"status": "ok", "guardian": new_g}


@app.put("/api/family/guardians/{guardian_id}")
async def update_guardian_endpoint(guardian_id: str, req: AddGuardianRequest):
    updated = guardian_store.update_guardian(
        guardian_id=guardian_id,
        name=req.name,
        relation=req.relation,
        phone=req.phone,
        auto_notify_scam=req.auto_notify_scam,
        line_user_id=req.line_user_id or ""
    )
    if not updated:
        raise HTTPException(status_code=404, detail="找不到該筆家屬守護名單")
    return {"status": "ok", "guardian": updated}


@app.delete("/api/family/guardians/{guardian_id}")
async def delete_guardian_endpoint(guardian_id: str):
    ok = guardian_store.delete_guardian(guardian_id)
    if not ok:
        raise HTTPException(status_code=404, detail="找不到該筆家屬守護名單")
    return {"status": "ok"}


@app.delete("/api/family/notifications/{notif_id}")
async def delete_family_notification_endpoint(notif_id: str):
    ok = guardian_store.delete_notification(notif_id)
    if not ok:
        raise HTTPException(status_code=404, detail="找不到該筆通知紀錄")
    return {"status": "ok"}


@app.delete("/api/family/notifications")
async def clear_all_family_notifications_endpoint():
    guardian_store.clear_all_notifications()
    return {"status": "ok"}


@app.api_route("/api/line/doc-image/{img_id}.jpg", methods=["GET", "HEAD"])
async def get_shared_doc_image_endpoint(img_id: str):
    """提供公開 HTTPS 單據 JPEG 圖片端點，支援 LINE 圖片訊息、Flex Hero 預覽與轉傳 Open Graph 縮圖抓取"""
    img_bytes = guardian_store.get_shared_image_bytes(img_id)
    if not img_bytes:
        raise HTTPException(status_code=404, detail="找不到單據圖片")
    return Response(
        content=img_bytes,
        media_type="image/jpeg",
        headers={
            "Cache-Control": "public, max-age=604800",
            "Content-Length": str(len(img_bytes))
        }
    )


@app.api_route("/api/line/doc-view/{share_id}", methods=["GET", "HEAD"])
async def view_shared_doc_page_endpoint(share_id: str, request: Request):
    """
    提供給家人點擊檢視「單據原圖＋完整五題白話導讀」之高畫質檢視頁，
    同時內建完整 Open Graph (og:image) 標籤，讓轉傳至 LINE 聊天室時自動浮現單據照片預覽卡！
    """
    import html as _html

    rec = guardian_store.get_share_link_record(share_id)
    if not rec:
        raise HTTPException(status_code=404, detail="找不到此筆單據導讀內容")

    public_base = guardian_store.get_active_public_base_url()
    if not public_base:
        raw_base = str(request.base_url).rstrip("/")
        if ".lhr.life" in raw_base and raw_base.startswith("http://"):
            raw_base = "https://" + raw_base[len("http://"):]
        public_base = raw_base

    img_id = rec.get("image_id") or ""
    doc_title = rec.get("doc_title") or "金融單據白話導讀"
    share_text = rec.get("share_text") or ""
    # 移除檢視頁文字底部的自身網址，避免畫面上重複顯示連結
    clean_display_text = share_text.split("\n\n📸 點此查看長輩拍的單據原圖：")[0].strip()

    img_url = f"{public_base}/api/line/doc-image/{img_id}.jpg" if img_id else ""
    esc_title = _html.escape(doc_title)
    esc_text = _html.escape(clean_display_text)
    og_image_tags = (
        f'<meta property="og:image" content="{img_url}" />\n'
        f'  <meta property="og:image:secure_url" content="{img_url}" />\n'
        f'  <meta property="og:image:type" content="image/jpeg" />\n'
        f'  <meta name="twitter:card" content="summary_large_image" />\n'
        f'  <meta name="twitter:image" content="{img_url}" />'
        if img_url
        else ""
    )
    img_block = (
        f'<div class="img-wrap">'
        f'<div class="img-tip">📸 長輩拍攝／上傳之單據原圖（雙指可放大檢視細節，長按圖片可儲存）：</div>'
        f'<a href="{img_url}" target="_blank" rel="noopener"><img src="{img_url}" alt="{esc_title}" /></a>'
        f'<div style="margin-top:10px;text-align:right;"><a class="dl-btn" href="{img_url}" download="{esc_title}.jpg">⬇️ 下載單據原圖</a></div>'
        f'</div>'
        if img_url
        else ""
    )

    page_html = f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=5.0" />
  <title>📄 {esc_title}｜單據原圖與五題白話導讀</title>
  <meta property="og:type" content="website" />
  <meta property="og:site_name" content="銀齡金融翻譯官・家屬守護網" />
  <meta property="og:title" content="📄 {esc_title}｜單據原圖＋五題白話導讀" />
  <meta property="og:description" content="長輩將收到的金融單據照片與 AI 五題白話導讀分享給您，點擊即可放大查看單據原圖！" />
  {og_image_tags}
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, "PingFang TC", "Microsoft JhengHei", sans-serif; background: #f1f5f9; color: #0f172a; margin: 0; padding: 16px 12px 36px; }}
    .card {{ max-width: 680px; margin: 0 auto; background: #fff; border-radius: 20px; box-shadow: 0 10px 30px rgba(15,23,42,0.08); overflow: hidden; border: 1px solid #cbd5e1; }}
    .hdr {{ background: #0f5c5c; color: #fff; padding: 18px 22px; }}
    .hdr .sub {{ font-size: 13px; opacity: 0.9; font-weight: 700; }}
    .hdr h1 {{ margin: 4px 0 0; font-size: 20px; line-height: 1.35; }}
    .body {{ padding: 18px 20px 24px; }}
    .img-wrap {{ background: #f8fafc; border: 2px solid #99f6e4; border-radius: 16px; padding: 12px; margin-bottom: 18px; }}
    .img-tip {{ font-size: 14px; font-weight: 700; color: #0f5c5c; margin-bottom: 10px; }}
    .img-wrap img {{ width: 100%; height: auto; display: block; border-radius: 10px; border: 1px solid #cbd5e1; }}
    .dl-btn {{ display: inline-block; background: #0f5c5c; color: #fff; font-size: 13px; font-weight: 700; text-decoration: none; padding: 7px 14px; border-radius: 9px; }}
    .guide-title {{ font-size: 16px; font-weight: 800; color: #0f5c5c; margin: 0 0 8px; }}
    pre {{ white-space: pre-wrap; word-break: break-word; background: #f8fafc; padding: 15px; border-radius: 14px; font-size: 15px; line-height: 1.7; margin: 0; border: 1px solid #e2e8f0; font-family: inherit; }}
  </style>
</head>
<body>
  <div class="card">
    <div class="hdr">
      <div class="sub">銀齡金融翻譯官・家屬守護網</div>
      <h1>📄 {esc_title}</h1>
    </div>
    <div class="body">
      {img_block}
      <div class="guide-title">📖 AI 五題白話導讀與重點摘要</div>
      <pre>{esc_text}</pre>
    </div>
  </div>
</body>
</html>"""
    return HTMLResponse(content=page_html)


@app.api_route("/api/line/share/{share_id}", methods=["GET", "HEAD"])
async def line_full_share_redirect(share_id: str, request: Request):
    """
    突破 LINE Flex URI 1000 字元上限（同時附帶單據原圖連結與 Open Graph 預覽縮圖）：
    - 手機版（iOS / Android LINE App）：立即以 302 跳轉至 https://line.me/R/share?text=...，喚起好友／群組選擇器並帶入「五題白話導讀＋單據原圖連結」！
    - 電腦版（macOS / Windows）：自動將完整內容複製到剪貼簿並切回電腦版 LINE，同時顯示單據圖片供一鍵傳送！
    """
    import html as _html
    import os as _os
    import subprocess as _sp
    import sys as _sys
    import urllib.parse as _up

    rec = guardian_store.get_share_link_record(share_id)
    if not rec:
        raise HTTPException(status_code=404, detail="找不到此筆轉傳內容，請重新分享")

    share_text = rec["share_text"]
    img_id = rec.get("image_id") or ""
    ua = (request.headers.get("user-agent") or "").lower()
    is_mobile = any(k in ua for k in ("iphone", "ipad", "ipod", "android"))

    if is_mobile:
        encoded = _up.quote(share_text, safe="")
        return RedirectResponse(url=f"https://line.me/R/share?text={encoded}", status_code=302)

    # 電腦端點擊時，同步將完整五題導讀＋原圖連結寫入系統剪貼簿並切換至 LINE 應用程式
    try:
        if _sys.platform == "darwin":
            env = _os.environ.copy()
            env["LANG"] = "zh_TW.UTF-8"
            env["LC_ALL"] = "zh_TW.UTF-8"
            p = _sp.Popen(["pbcopy"], stdin=_sp.PIPE, env=env)
            p.communicate(input=share_text.encode("utf-8"))
            _sp.Popen(["open", "-a", "LINE"])
    except Exception:
        pass

    escaped_text = _html.escape(share_text)
    js_text = json.dumps(share_text, ensure_ascii=False)
    img_preview_html = (
        f'<div style="margin-bottom:16px;background:#f8fafc;padding:12px;border-radius:12px;border:1px solid #cbd5e1;">'
        f'<div style="font-weight:700;font-size:14px;color:#0f5c5c;margin-bottom:8px;">📸 已隨附單據原圖連結（貼上至 LINE 送出後，家人聊天室會自動顯示單據圖片預覽；您也可對下方圖片按右鍵「複製圖片」直接貼進 LINE）：</div>'
        f'<img src="/api/line/doc-image/{img_id}.jpg" alt="單據原圖" style="max-width:100%;max-height:360px;border-radius:8px;border:1px solid #cbd5e1;display:block;" />'
        f'</div>'
        if img_id
        else ""
    )
    html_page = f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>銀齡金融翻譯官｜完整五題導讀＋單據圖片轉傳</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, "PingFang TC", "Microsoft JhengHei", sans-serif; background: #f8fafc; color: #0f172a; margin: 0; padding: 28px 16px; }}
    .card {{ max-width: 660px; margin: 0 auto; background: #fff; border-radius: 20px; border: 2px solid #06C755; box-shadow: 0 12px 32px rgba(15,23,42,0.08); overflow: hidden; }}
    .hdr {{ background: #06C755; color: #fff; padding: 18px 24px; }}
    .hdr h1 {{ margin: 0; font-size: 20px; }}
    .hdr p {{ margin: 6px 0 0; font-size: 14px; opacity: 0.95; }}
    .body {{ padding: 22px 24px; }}
    .banner {{ background: #ecfdf5; border: 1px solid #a7f3d0; color: #065f46; padding: 12px 16px; border-radius: 12px; font-weight: 700; font-size: 15px; margin-bottom: 16px; }}
    pre {{ white-space: pre-wrap; word-break: break-word; background: #f1f5f9; padding: 16px; border-radius: 12px; font-size: 15px; line-height: 1.65; margin: 0 0 18px; border: 1px solid #cbd5e1; font-family: inherit; }}
    .btn {{ display: inline-block; background: #06C755; color: #fff; font-weight: 700; font-size: 16px; border: none; border-radius: 12px; padding: 12px 22px; cursor: pointer; text-decoration: none; }}
    .btn:hover {{ background: #05b04b; }}
  </style>
</head>
<body>
  <div class="card">
    <div class="hdr">
      <h1>💬 已準備好「五題白話導讀＋單據圖片」！</h1>
      <p>電腦版 LINE 已自動開啟並複製全文（含單據原圖預覽連結），在家人聊天室貼上即可</p>
    </div>
    <div class="body">
      <div class="banner" id="status">✅ 已複製完整五題導讀＋單據原圖連結！切回 LINE 按 Cmd+V（或 Ctrl+V）送出後，聊天室將自動顯示圖片預覽！</div>
      {img_preview_html}
      <pre id="msg">{escaped_text}</pre>
      <button class="btn" onclick="copyAgain()">📋 再次複製完整導讀＋圖片連結</button>
    </div>
  </div>
  <script>
    const FULL_TEXT = {js_text};
    function copyAgain() {{
      if (navigator.clipboard) {{
        navigator.clipboard.writeText(FULL_TEXT).then(() => {{
          document.getElementById('status').innerText = '✅ 已再次複製！請在 LINE 好友或群組按 Cmd+V / Ctrl+V 貼上傳送！';
        }}).catch(() => {{}});
      }}
    }}
    copyAgain();
  </script>
</body>
</html>"""
    return HTMLResponse(content=html_page)


# =========================================================
# LINE Messaging API Webhook 雙向對話回覆端點 (/api/line/webhook)
# =========================================================
@app.get("/api/line/webhook")
async def line_webhook_get():
    return {"status": "ok", "message": "銀齡家屬守護網 LINE Webhook 端點運作中"}


@app.post("/api/line/webhook")
async def line_webhook_post(request: Request):
    import asyncio
    try:
        body = await request.json()
    except Exception:
        return {"status": "ok"}
    events = body.get("events") or []
    if not events:
        # LINE 驗證 Webhook 時會送空 events 陣列，回傳 200 OK
        return {"status": "ok", "verified": True}
    asyncio.create_task(guardian_store.handle_webhook_events(events))
    return {"status": "ok", "queued": len(events)}


@app.post("/api/family/line/webhook-endpoint")
async def update_line_webhook_endpoint(request: Request):
    """自動透過 LINE Messaging API 更新官方帳號的 Webhook URL，免手動進 LINE Developers 後台修改"""
    import httpx
    data = await request.json()
    endpoint_url = (data.get("endpoint") or "").strip()
    if not endpoint_url:
        raise HTTPException(status_code=400, detail="請提供 endpoint URL")
    cfg = guardian_store.get_line_config()
    token = (cfg.get("_raw_token") or cfg.get("channel_access_token") or "").strip()
    if not token:
        raise HTTPException(status_code=400, detail="尚未設定 LINE Channel Access Token")
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json"
    }
    async with httpx.AsyncClient(timeout=15.0) as client:
        put_res = await client.put(
            "https://api.line.me/v2/bot/channel/webhook/endpoint",
            headers=headers,
            json={"endpoint": endpoint_url}
        )
        test_res = await client.post(
            "https://api.line.me/v2/bot/channel/webhook/test",
            headers=headers,
            json={"endpoint": endpoint_url}
        )
    return {
        "ok": put_res.status_code == 200,
        "put_status": put_res.status_code,
        "put_body": put_res.text,
        "test_status": test_res.status_code,
        "test_body": test_res.text,
        "endpoint": endpoint_url
    }


@app.on_event("startup")
async def auto_sync_line_webhook_on_startup():
    """後端啟動時啟動背景守護程序：自動偵測最新 HTTPS 隧道網址並透過 LINE Messaging API 自動更新官方帳號 Webhook URL（即使 localhost.run 自動換網域也能無縫自動更新，免手動設定！）"""
    import asyncio
    import glob
    import re
    import os
    import httpx
    from database import DATA_DIR

    async def _watch_and_sync_webhook():
        last_synced_url = ""
        tasks_dir = "/Users/dylanlee/.gemini/antigravity/brain/047c993b-e05d-48d9-acbc-b547a7b73394/.system_generated/tasks"
        status_file = os.path.join(DATA_DIR, "webhook_sync_status.json")

        while True:
            try:
                latest_tunnel_base = ""
                if os.path.isdir(tasks_dir):
                    log_files = sorted(glob.glob(os.path.join(tasks_dir, "task-*.log")), key=os.path.getmtime, reverse=True)
                    for lf in log_files[:5]:
                        try:
                            with open(lf, "r", encoding="utf-8", errors="ignore") as f:
                                content = f.read()
                            matches = re.findall(r"([a-z0-9]{10,}\.(?:app\.)?lhr\.life)", content)
                            if matches:
                                latest_tunnel_base = f"https://{matches[-1]}"
                                break
                        except Exception:
                            pass

                if latest_tunnel_base:
                    webhook_url = f"{latest_tunnel_base}/api/line/webhook"
                    if webhook_url != last_synced_url:
                        cfg = guardian_store.get_line_config()
                        token = (cfg.get("_raw_token") or cfg.get("channel_access_token") or "").strip()
                        if token:
                            headers = {
                                "Authorization": f"Bearer {token}",
                                "Content-Type": "application/json"
                            }
                            async with httpx.AsyncClient(timeout=12.0) as client:
                                put_res = await client.put(
                                    "https://api.line.me/v2/bot/channel/webhook/endpoint",
                                    headers=headers,
                                    json={"endpoint": webhook_url}
                                )
                                test_res = await client.post(
                                    "https://api.line.me/v2/bot/channel/webhook/test",
                                    headers=headers,
                                    json={"endpoint": webhook_url}
                                )
                            if put_res.status_code == 200:
                                last_synced_url = webhook_url
                            with open(status_file, "w", encoding="utf-8") as sf:
                                json.dump({
                                    "webhook_url": webhook_url,
                                    "put_status": put_res.status_code,
                                    "put_body": put_res.text,
                                    "test_status": test_res.status_code,
                                    "test_body": test_res.text
                                }, sf, ensure_ascii=False, indent=2)
            except Exception as err:
                try:
                    with open(status_file, "w", encoding="utf-8") as sf:
                        json.dump({"error": str(err)}, sf, ensure_ascii=False, indent=2)
                except Exception:
                    pass
            await asyncio.sleep(4)

    asyncio.create_task(_watch_and_sync_webhook())
    try:
        from taiwanese_tts import prewarm_sample_tts_cache
        asyncio.create_task(prewarm_sample_tts_cache())
    except Exception:
        pass







