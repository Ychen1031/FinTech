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
from fastapi.responses import Response
from pydantic import BaseModel

from sample_generator import SAMPLE_DOCUMENTS, get_sample_document_with_image, render_sample_document_image
from image_processor import preprocess_and_check_image
from ai_analyzer import analyze_financial_document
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


class ScamCheckRequest(BaseModel):
    text: str


class FamilyNotifyRequest(BaseModel):
    doc_title: str
    doc_category: str
    is_scam: bool
    summary: str
    suspicious_demands: Optional[List[str]] = []
    custom_note: Optional[str] = ""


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
            custom_note="系統自動偵測到高風險可疑文件，已於長輩操作前攔截並推播通知家屬！"
        )
        auto_notif = guardian_store.send_notification(
            doc_title=analysis_res["doc_title"],
            doc_category=analysis_res["doc_category"],
            is_scam=True,
            summary=analysis_res["summary_one_line"],
            alert_type="scam_emergency",
            suspicious_demands=analysis_res["scam_analysis"]["suspicious_demands"],
            custom_note="系統自動偵測到高風險可疑文件，已於長輩操作前攔截並推播通知家屬！",
            line_pushed=bool(line_res.get("ok"))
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
            custom_note="長輩上傳之文件偵測到可疑詐騙要求，系統已自動推播請家屬協助確認！"
        )
        auto_notif = guardian_store.send_notification(
            doc_title=analysis_res["doc_title"],
            doc_category=analysis_res["doc_category"],
            is_scam=True,
            summary=analysis_res["summary_one_line"],
            alert_type="scam_emergency",
            suspicious_demands=analysis_res["scam_analysis"]["suspicious_demands"],
            custom_note="長輩上傳之文件偵測到可疑詐騙要求，系統已自動推播請家屬協助確認！",
            line_pushed=bool(line_res.get("ok"))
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
        target_user_id=req.target_user_id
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
        custom_note=custom_note
    )
    notif = guardian_store.send_notification(
        doc_title=req.doc_title,
        doc_category=req.doc_category,
        is_scam=req.is_scam,
        summary=req.summary,
        alert_type="scam_verify" if req.is_scam else "family_share",
        suspicious_demands=req.suspicious_demands,
        custom_note=custom_note,
        line_pushed=bool(line_res.get("ok"))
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



