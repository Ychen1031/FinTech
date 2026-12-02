"""
模組四：語音朗讀與家屬守護網 — SQLite 資料庫＋真實 LINE Messaging API 推播整合 (family_guardian.py)
所有家屬／社工守護名單與推播回覆紀錄直接儲存於 SQLite：
- `family_guardians` 資料表
- `family_notifications` 資料表
同時支援：
1. LINE Messaging API 真實推播（Broadcast 全體家屬好友廣播 / Push 指定 User ID 推播 + Flex Message 防詐卡片）
2. LINE 官方分享協定 URL（免 Token 直接喚起電腦／手機真實 LINE App 傳訊給家人或家庭群組）
"""

import os
import io
import re
import json
import uuid
import base64
import hashlib
import urllib.parse
from datetime import datetime
from typing import List, Dict, Any, Optional, Union
import httpx
from PIL import Image, ImageOps
from database import get_db_connection, init_db, DATA_DIR

LINE_CONFIG_PATH = os.path.join(DATA_DIR, "line_config.json")
SHARED_IMAGES_DIR = os.path.join(DATA_DIR, "shared_images")
os.makedirs(SHARED_IMAGES_DIR, exist_ok=True)


class FamilyGuardianStore:
    def __init__(self):
        init_db()
        self._ensure_line_columns()

    def _ensure_line_columns(self) -> None:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("PRAGMA table_info(family_guardians)")
        cols = [r["name"] for r in cur.fetchall()]
        if "line_user_id" not in cols:
            cur.execute("ALTER TABLE family_guardians ADD COLUMN line_user_id TEXT DEFAULT ''")
        cur.execute("PRAGMA table_info(family_notifications)")
        notif_cols = [r["name"] for r in cur.fetchall()]
        if "line_pushed" not in notif_cols:
            cur.execute("ALTER TABLE family_notifications ADD COLUMN line_pushed INTEGER DEFAULT 0")
        if "five_questions_json" not in notif_cols:
            cur.execute("ALTER TABLE family_notifications ADD COLUMN five_questions_json TEXT DEFAULT '{}'")
        if "image_id" not in notif_cols:
            cur.execute("ALTER TABLE family_notifications ADD COLUMN image_id TEXT DEFAULT ''")
        cur.execute("""
            CREATE TABLE IF NOT EXISTS line_share_links (
                id TEXT PRIMARY KEY,
                share_text TEXT NOT NULL,
                image_id TEXT DEFAULT '',
                doc_title TEXT DEFAULT '',
                created_at TEXT
            )
        """)
        cur.execute("PRAGMA table_info(line_share_links)")
        link_cols = [r["name"] for r in cur.fetchall()]
        if "image_id" not in link_cols:
            cur.execute("ALTER TABLE line_share_links ADD COLUMN image_id TEXT DEFAULT ''")
        if "doc_title" not in link_cols:
            cur.execute("ALTER TABLE line_share_links ADD COLUMN doc_title TEXT DEFAULT ''")
        conn.commit()
        conn.close()

    def save_shared_image(self, image_source: Optional[Union[bytes, str]]) -> str:
        """將上傳或範例單據影像轉為高畫質輕量 JPEG 存入 shared_images，供 LINE 卡片、圖片訊息與轉傳原圖預覽使用"""
        if not image_source:
            return ""
        if isinstance(image_source, str):
            s = image_source.strip()
            if s.startswith("img_") and os.path.exists(os.path.join(SHARED_IMAGES_DIR, f"{s}.jpg")):
                return s
            if "base64," in s:
                try:
                    raw_bytes = base64.b64decode(s.split("base64,", 1)[1])
                except Exception:
                    return ""
            else:
                return ""
        elif isinstance(image_source, (bytes, bytearray)):
            raw_bytes = bytes(image_source)
        else:
            return ""

        if len(raw_bytes) < 200:
            return ""

        try:
            img_hash = hashlib.md5(raw_bytes).hexdigest()[:12]
            img_id = f"img_{img_hash}"
            out_path = os.path.join(SHARED_IMAGES_DIR, f"{img_id}.jpg")
            if os.path.exists(out_path) and os.path.getsize(out_path) > 500:
                return img_id

            with Image.open(io.BytesIO(raw_bytes)) as im:
                im = ImageOps.exif_transpose(im)
                if im.mode != "RGB":
                    bg = Image.new("RGB", im.size, (255, 255, 255))
                    if im.mode in ("RGBA", "LA"):
                        bg.paste(im, mask=im.split()[-1])
                        im = bg
                    else:
                        im = im.convert("RGB")
                im.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
                im.save(out_path, format="JPEG", quality=85, optimize=True)
            return img_id
        except Exception as e:
            print("save_shared_image error:", e)
            return ""

    def get_shared_image_bytes(self, img_id: str) -> Optional[bytes]:
        clean_id = re.sub(r"[^a-zA-Z0-9_]", "", (img_id or "").replace(".jpg", ""))
        if not clean_id:
            return None
        p = os.path.join(SHARED_IMAGES_DIR, f"{clean_id}.jpg")
        if os.path.exists(p):
            with open(p, "rb") as f:
                return f.read()
        return None

    def save_share_link(
        self,
        share_text: str,
        image_id: str = "",
        doc_title: str = "",
        share_id: str = ""
    ) -> str:
        """將完整（含五題白話導讀＋單據圖片連結）之轉傳內容存入 SQLite 短網址表"""
        if not share_id:
            digest = hashlib.md5(f"{doc_title}|{image_id}|{share_text}".encode("utf-8")).hexdigest()[:10]
            share_id = f"s_{digest}"
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute(
            """
            INSERT OR REPLACE INTO line_share_links (id, share_text, image_id, doc_title, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (share_id, share_text, image_id or "", doc_title or "", now_str)
        )
        conn.commit()
        conn.close()
        return share_id

    def get_share_link_record(self, share_id: str) -> Optional[Dict[str, Any]]:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("SELECT * FROM line_share_links WHERE id = ?", (share_id,))
        row = cur.fetchone()
        conn.close()
        if not row:
            return None
        keys = row.keys()
        return {
            "id": row["id"],
            "share_text": row["share_text"],
            "image_id": (row["image_id"] or "") if "image_id" in keys else "",
            "doc_title": (row["doc_title"] or "") if "doc_title" in keys else "",
            "created_at": row["created_at"] or ""
        }

    def get_share_link_text(self, share_id: str) -> Optional[str]:
        rec = self.get_share_link_record(share_id)
        return rec["share_text"] if rec else None

    def get_active_public_base_url(self) -> str:
        """讀取目前啟用中的 HTTPS 公網隧道網址（例如 https://xxx.app.lhr.life），供 LINE Flex 轉傳按鈕與圖片預覽使用"""
        status_file = os.path.join(DATA_DIR, "webhook_sync_status.json")
        if os.path.exists(status_file):
            try:
                with open(status_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                w_url = (data.get("webhook_url") or "").strip()
                if w_url.startswith("https://") and "/api/line/webhook" in w_url and data.get("put_status") == 200:
                    return w_url.split("/api/line/webhook")[0].rstrip("/")
            except Exception:
                pass
        return ""

    # =========================================================
    # LINE Messaging API 設定管理與真實推播
    # =========================================================
    def get_line_config(self) -> Dict[str, Any]:
        os.makedirs(DATA_DIR, exist_ok=True)
        cfg = {
            "channel_access_token": os.getenv("LINE_CHANNEL_ACCESS_TOKEN", "").strip(),
            "default_user_id": os.getenv("LINE_DEFAULT_USER_ID", "").strip(),
            "bot_info": None,
            "updated_at": ""
        }
        if os.path.exists(LINE_CONFIG_PATH):
            try:
                with open(LINE_CONFIG_PATH, "r", encoding="utf-8") as f:
                    saved = json.load(f)
                    if saved.get("channel_access_token"):
                        cfg["channel_access_token"] = saved["channel_access_token"].strip()
                    if saved.get("default_user_id") is not None:
                        cfg["default_user_id"] = saved.get("default_user_id", "").strip()
                    cfg["bot_info"] = saved.get("bot_info")
                    cfg["updated_at"] = saved.get("updated_at", "")
            except Exception:
                pass

        token = cfg["channel_access_token"]
        masked = ""
        if token:
            masked = f"{token[:8]}...{token[-6:]}" if len(token) > 16 else "已設定"

        return {
            "has_token": bool(token),
            "masked_token": masked,
            "default_user_id": cfg["default_user_id"],
            "bot_info": cfg["bot_info"],
            "updated_at": cfg["updated_at"],
            "_raw_token": token
        }

    def save_line_config(
        self,
        channel_access_token: str,
        default_user_id: str = "",
        bot_info: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        os.makedirs(DATA_DIR, exist_ok=True)
        existing = self.get_line_config()
        token_to_save = channel_access_token.strip() if channel_access_token is not None else existing["_raw_token"]
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        data = {
            "channel_access_token": token_to_save,
            "default_user_id": (default_user_id or "").strip(),
            "bot_info": bot_info if bot_info is not None else existing.get("bot_info"),
            "updated_at": now_str
        }
        with open(LINE_CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        res = self.get_line_config()
        res.pop("_raw_token", None)
        return res

    async def verify_line_bot(self, channel_access_token: Optional[str] = None) -> Dict[str, Any]:
        cfg = self.get_line_config()
        token = (channel_access_token or "").strip() or cfg["_raw_token"]
        if not token:
            return {
                "ok": False,
                "error": "尚未輸入 LINE Channel Access Token（長期權杖）"
            }
        headers = {
            "Authorization": f"Bearer {token}"
        }
        try:
            async with httpx.AsyncClient(timeout=12.0) as client:
                resp = await client.get("https://api.line.me/v2/bot/info", headers=headers)
            if resp.status_code == 200:
                info = resp.json()
                bot_info = {
                    "userId": info.get("userId", ""),
                    "basicId": info.get("basicId", ""),
                    "displayName": info.get("displayName", "銀齡金融守護官方帳號"),
                    "pictureUrl": info.get("pictureUrl", "")
                }
                self.save_line_config(
                    channel_access_token=token,
                    default_user_id=cfg["default_user_id"],
                    bot_info=bot_info
                )
                return {
                    "ok": True,
                    "bot_info": bot_info,
                    "message": f"成功連線至 LINE 官方帳號「{bot_info['displayName']}」（ID: {bot_info['basicId'] or '已啟用'}）！"
                }
            else:
                err_body = resp.text[:250]
                return {
                    "ok": False,
                    "error": f"LINE API 驗證失敗 (HTTP {resp.status_code})：{err_body}"
                }
        except Exception as e:
            return {
                "ok": False,
                "error": f"無法連線至 LINE 伺服器：{str(e)}"
            }

    def _format_five_questions_lines(self, five_questions: Optional[Dict[str, Any]]) -> List[str]:
        fq = five_questions or {}
        if not isinstance(fq, dict):
            return []
        q_items = [
            ("① 這是什麼", (fq.get("what_is_it") or "").strip()),
            ("② 要不要辦／期限", (fq.get("need_action_and_deadline") or "").strip()),
            ("③ 去哪裡／帶什麼", (fq.get("where_and_what_to_bring") or "").strip()),
            ("④ 哪裡要簽名", (fq.get("where_to_sign") or "").strip()),
            ("⑤ 注意事項", (fq.get("important_notes") or "").strip()),
        ]
        if not any(val for _, val in q_items):
            return []
        return [f"{label}：{val}" for label, val in q_items if val]

    def build_line_share_text(
        self,
        doc_title: str,
        doc_category: str,
        is_scam: bool,
        summary: str,
        suspicious_demands: Optional[List[str]] = None,
        custom_note: str = "",
        five_questions: Optional[Dict[str, Any]] = None,
        image_source: Optional[Union[bytes, str]] = None
    ) -> str:
        # 若傳入的 summary 本身已經是組裝好的完整導讀訊息（例如從電腦版開啟 LINE 轉傳），直接回傳避免重複包裝
        if "【銀齡金融翻譯官｜" in (summary or "") and "五題白話導讀" in (summary or ""):
            return summary.strip()

        img_id = self.save_shared_image(image_source)
        public_base = self.get_active_public_base_url()
        demands = suspicious_demands or []
        fq_lines = self._format_five_questions_lines(five_questions)

        if is_scam:
            lines = [
                "🚨【銀齡金融翻譯官｜高風險防詐緊急通知】🚨",
                f"📄 單據：{doc_title}（{doc_category}）",
                "⚠️ AI 風險判定：高度疑似詐騙／異常要求！",
                f"💡 重點：{summary}"
            ]
            if demands:
                lines.append("🛑 偵測到的可疑要求：")
                for d in demands[:4]:
                    lines.append(f"  • {d}")
            if fq_lines and "① 這是什麼" not in (summary or ""):
                lines.append("")
                lines.append("📖【五題白話導讀】")
                lines.extend(fq_lines)
            if custom_note:
                lines.append("")
                lines.append(f"📌 系統提醒：{custom_note}")
            lines.append("📞 請立即聯繫長輩確認，切勿讓長輩依單據電話匯款，並可撥打 165 反詐騙專線查證！")
        else:
            lines = [
                "【銀齡金融翻譯官｜金融文件導讀】",
                f"📄 單據：{doc_title}（{doc_category}）",
                f"💡 重點：{summary}",
            ]
            if fq_lines and "① 這是什麼" not in (summary or ""):
                lines.append("")
                lines.append("📖【五題白話導讀】")
                lines.extend(fq_lines)
            if custom_note:
                lines.append("")
                lines.append(f"📌 {custom_note}")
            lines.append("👉 長輩剛透過「銀齡金融翻譯官」完成文件導讀，分享給家人一起了解與關心！")

        base_text = "\n".join(lines)
        digest = hashlib.md5(f"{doc_title}|{img_id}|{base_text}".encode("utf-8")).hexdigest()[:10]
        share_id = f"s_{digest}"

        if img_id and public_base and "/api/line/doc-view/" not in base_text:
            final_text = f"{base_text}\n\n📸 點此查看長輩拍的單據原圖：\n{public_base}/api/line/doc-view/{share_id}"
        else:
            final_text = base_text

        self.save_share_link(
            share_text=final_text,
            image_id=img_id,
            doc_title=doc_title,
            share_id=share_id
        )
        return final_text

    def build_line_flex_message(
        self,
        doc_title: str,
        doc_category: str,
        is_scam: bool,
        summary: str,
        suspicious_demands: Optional[List[str]] = None,
        custom_note: str = "",
        five_questions: Optional[Dict[str, Any]] = None,
        image_source: Optional[Union[bytes, str]] = None
    ) -> Dict[str, Any]:
        img_id = self.save_shared_image(image_source)
        public_base = self.get_active_public_base_url()
        demands = suspicious_demands or []
        fq_lines = self._format_five_questions_lines(five_questions)
        header_bg = "#DC2626" if is_scam else "#0F5C5C"
        badge_text = "🚨 高風險可疑文件警報" if is_scam else "💚 長輩金融文件協助確認"
        alt_text = f"【銀齡金融翻譯官】{badge_text}：{doc_title}"

        body_contents: List[Dict[str, Any]] = [
            {
                "type": "text",
                "text": doc_title,
                "weight": "bold",
                "size": "lg",
                "wrap": True,
                "color": "#1E293B"
            },
            {
                "type": "text",
                "text": f"文件類別：{doc_category}｜時間：{datetime.now().strftime('%H:%M')}",
                "size": "xs",
                "color": "#64748B",
                "margin": "xs"
            },
            {
                "type": "separator",
                "margin": "md"
            },
            {
                "type": "text",
                "text": (summary or "長輩傳送了一份金融文件，請協助查看。")[:1800],
                "size": "sm",
                "color": "#334155",
                "wrap": True,
                "margin": "md"
            }
        ]

        if demands:
            body_contents.append({
                "type": "text",
                "text": "⚠️ 偵測到以下異常／可疑要求：",
                "weight": "bold",
                "size": "xs",
                "color": "#B91C1C",
                "margin": "md"
            })
            for d in demands[:4]:
                body_contents.append({
                    "type": "text",
                    "text": f"• {d}",
                    "size": "xs",
                    "color": "#991B1B",
                    "wrap": True,
                    "margin": "xs"
                })

        if fq_lines and "① 這是什麼" not in (summary or ""):
            body_contents.append({
                "type": "separator",
                "margin": "md"
            })
            body_contents.append({
                "type": "text",
                "text": "📖 五題白話導讀：",
                "weight": "bold",
                "size": "xs",
                "color": "#0F5C5C" if not is_scam else "#B91C1C",
                "margin": "md"
            })
            for ql in fq_lines:
                body_contents.append({
                    "type": "text",
                    "text": ql[:400],
                    "size": "xs",
                    "color": "#334155",
                    "wrap": True,
                    "margin": "xs"
                })

        if custom_note:
            body_contents.append({
                "type": "text",
                "text": f"📌 {custom_note}",
                "size": "xs",
                "color": "#0F5C5C" if not is_scam else "#B91C1C",
                "wrap": True,
                "margin": "md"
            })

        # 完整轉傳文字（包含單據＋重點＋完整五題白話導讀 ①~⑤＋單據原圖預覽連結）
        full_share_text = self.build_line_share_text(
            doc_title=doc_title,
            doc_category=doc_category,
            is_scam=is_scam,
            summary=summary,
            suspicious_demands=demands,
            custom_note=custom_note,
            five_questions=five_questions,
            image_source=img_id
        )

        # 取得對應之 share_id
        share_match = re.search(r"/api/line/doc-view/(s_[a-zA-Z0-9_]+)", full_share_text)
        if share_match:
            share_id = share_match.group(1)
        else:
            share_id = self.save_share_link(
                share_text=full_share_text,
                image_id=img_id,
                doc_title=doc_title
            )

        safe_chars = "()/:~,.!-*0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
        direct_uri = "https://line.me/R/share?text=" + urllib.parse.quote(full_share_text, safe=safe_chars)

        if public_base:
            safe_share_uri = f"{public_base}/api/line/share/{share_id}"
        elif len(direct_uri) <= 995:
            safe_share_uri = direct_uri
        else:
            base = full_share_text.replace("（", "(").replace("）", ")").replace("：", ":").replace("｜", "|").replace("／", "/")
            while len("https://line.me/R/share?text=" + urllib.parse.quote(base, safe=safe_chars)) > 990 and len(base) > 20:
                cut = max(base.rfind("，"), base.rfind("；"), base.rfind("|"), base.rfind("\n"))
                if cut > 30:
                    base = base[:cut].rstrip("，；| ") + "。"
                else:
                    base = base[:-4] + "。"
            safe_share_uri = "https://line.me/R/share?text=" + urllib.parse.quote(base, safe=safe_chars)

        has_five_q = bool(fq_lines) or ("五題白話導讀" in (summary or ""))
        if img_id and public_base and has_five_q:
            share_btn_label = "💬 點此轉傳導讀＋單據圖片給家人"
        elif has_five_q:
            share_btn_label = "💬 點此轉傳完整五題導讀給家人"
        else:
            share_btn_label = "💬 點此轉傳給其他好友／群組"

        footer_contents: List[Dict[str, Any]] = [
            {
                "type": "button",
                "style": "primary",
                "color": "#06C755",
                "height": "sm",
                "action": {
                    "type": "uri",
                    "label": share_btn_label,
                    "uri": safe_share_uri
                }
            }
        ]
        if img_id and public_base:
            footer_contents.append({
                "type": "button",
                "style": "secondary",
                "height": "sm",
                "action": {
                    "type": "uri",
                    "label": "🖼️ 點此放大查看單據原圖",
                    "uri": f"{public_base}/api/line/doc-view/{share_id}"
                }
            })
        if is_scam:
            footer_contents.append({
                "type": "button",
                "style": "secondary",
                "height": "sm",
                "action": {
                    "type": "uri",
                    "label": "📞 手機撥打 165 反詐騙專線",
                    "uri": "tel:165"
                }
            })
        footer_contents.append({
            "type": "text",
            "text": (
                "請撥打電話關心長輩，或點上方綠鈕連同單據圖片轉傳家人"
                if is_scam
                else "點上方綠鈕可將「五題導讀＋單據原圖預覽」一併轉傳給家人！"
            ),
            "size": "xxs",
            "color": "#64748B",
            "align": "center",
            "wrap": True,
            "margin": "xs"
        })

        bubble_obj: Dict[str, Any] = {
            "type": "bubble",
            "header": {
                "type": "box",
                "layout": "vertical",
                "backgroundColor": header_bg,
                "paddingAll": "14px",
                "contents": [
                    {
                        "type": "text",
                        "text": "銀齡金融翻譯官・家屬守護網",
                        "color": "#FFFFFFCC",
                        "size": "xs",
                        "weight": "bold"
                    },
                    {
                        "type": "text",
                        "text": badge_text,
                        "color": "#FFFFFF",
                        "size": "md",
                        "weight": "bold",
                        "margin": "xs"
                    }
                ]
            },
            "body": {
                "type": "box",
                "layout": "vertical",
                "spacing": "sm",
                "contents": body_contents
            },
            "footer": {
                "type": "box",
                "layout": "vertical",
                "spacing": "sm",
                "contents": footer_contents
            }
        }

        if img_id and public_base:
            img_url = f"{public_base}/api/line/doc-image/{img_id}.jpg"
            bubble_obj["hero"] = {
                "type": "image",
                "url": img_url,
                "size": "full",
                "aspectRatio": "16:10",
                "aspectMode": "cover",
                "action": {
                    "type": "uri",
                    "label": "查看單據原圖",
                    "uri": f"{public_base}/api/line/doc-view/{share_id}"
                }
            }

        return {
            "type": "flex",
            "altText": alt_text[:390],
            "contents": bubble_obj
        }

    async def send_real_line_message(
        self,
        doc_title: str,
        doc_category: str,
        is_scam: bool,
        summary: str,
        suspicious_demands: Optional[List[str]] = None,
        custom_note: str = "",
        channel_access_token: Optional[str] = None,
        target_user_id: Optional[str] = None,
        five_questions: Optional[Dict[str, Any]] = None,
        image_source: Optional[Union[bytes, str]] = None
    ) -> Dict[str, Any]:
        cfg = self.get_line_config()
        token = (channel_access_token or "").strip() or cfg["_raw_token"]
        if not token:
            return {
                "ok": False,
                "mode": "none",
                "error": "尚未設定 LINE Channel Access Token"
            }

        img_id = self.save_shared_image(image_source)
        public_base = self.get_active_public_base_url()

        # 收集所有有綁定 line_user_id 的家屬，或使用 default_user_id
        user_ids: List[str] = []
        if target_user_id and target_user_id.strip():
            user_ids.append(target_user_id.strip())
        else:
            if cfg["default_user_id"]:
                user_ids.append(cfg["default_user_id"])
            for g in self.get_guardians():
                uid = (g.get("line_user_id") or "").strip()
                if uid and uid not in user_ids:
                    if (is_scam and g.get("auto_notify_scam")) or not is_scam:
                        user_ids.append(uid)

        flex_msg = self.build_line_flex_message(
            doc_title=doc_title,
            doc_category=doc_category,
            is_scam=is_scam,
            summary=summary,
            suspicious_demands=suspicious_demands,
            custom_note=custom_note,
            five_questions=five_questions,
            image_source=img_id
        )
        text_msg = {
            "type": "text",
            "text": self.build_line_share_text(
                doc_title=doc_title,
                doc_category=doc_category,
                is_scam=is_scam,
                summary=summary,
                suspicious_demands=suspicious_demands,
                custom_note=custom_note,
                five_questions=five_questions,
                image_source=img_id
            )
        }

        messages_with_img: List[Dict[str, Any]] = []
        if img_id and public_base:
            img_url = f"{public_base}/api/line/doc-image/{img_id}.jpg"
            messages_with_img.append({
                "type": "image",
                "originalContentUrl": img_url,
                "previewImageUrl": img_url
            })
        messages_with_img.extend([flex_msg, text_msg])

        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json"
        }

        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                if user_ids:
                    pushed_to = []
                    for uid in user_ids:
                        resp = await client.post(
                            "https://api.line.me/v2/bot/message/push",
                            headers=headers,
                            json={"to": uid, "messages": messages_with_img}
                        )
                        if resp.status_code == 200:
                            pushed_to.append(uid)
                        else:
                            resp_fb = await client.post(
                                "https://api.line.me/v2/bot/message/push",
                                headers=headers,
                                json={"to": uid, "messages": [flex_msg, text_msg]}
                            )
                            if resp_fb.status_code == 200:
                                pushed_to.append(uid)
                            else:
                                resp2 = await client.post(
                                    "https://api.line.me/v2/bot/message/push",
                                    headers=headers,
                                    json={"to": uid, "messages": [text_msg]}
                                )
                                if resp2.status_code == 200:
                                    pushed_to.append(uid)
                    if pushed_to:
                        return {
                            "ok": True,
                            "mode": "push",
                            "message": f"已透過 LINE Push API 推播「單據照片＋五題導讀卡片」至指定家屬（{len(pushed_to)} 位）！"
                        }

                b_resp = await client.post(
                    "https://api.line.me/v2/bot/message/broadcast",
                    headers=headers,
                    json={"messages": messages_with_img}
                )
                if b_resp.status_code == 200:
                    return {
                        "ok": True,
                        "mode": "broadcast",
                        "message": "已透過 LINE 官方帳號廣播發送「單據照片＋五題導讀卡片」至家屬 LINE！"
                    }
                else:
                    b_resp_fb = await client.post(
                        "https://api.line.me/v2/bot/message/broadcast",
                        headers=headers,
                        json={"messages": [flex_msg, text_msg]}
                    )
                    if b_resp_fb.status_code == 200:
                        return {
                            "ok": True,
                            "mode": "broadcast",
                            "message": "已透過 LINE 官方帳號廣播發送 Flex 導讀卡片與完整中文訊息至家屬 LINE！"
                        }
                    b_resp2 = await client.post(
                        "https://api.line.me/v2/bot/message/broadcast",
                        headers=headers,
                        json={"messages": [text_msg]}
                    )
                    if b_resp2.status_code == 200:
                        return {
                            "ok": True,
                            "mode": "broadcast_text",
                            "message": "已透過 LINE 官方帳號廣播推播文字通知至所有家屬手機 LINE！"
                        }
                    return {
                        "ok": False,
                        "mode": "error",
                        "error": f"LINE 推播失敗 (HTTP {b_resp.status_code})：{b_resp.text[:200]}"
                    }
        except Exception as e:
            return {
                "ok": False,
                "mode": "exception",
                "error": f"LINE 推播連線異常：{str(e)}"
            }

    # =========================================================
    # SQLite 家屬與通知紀錄管理
    # =========================================================
    def _notif_row_to_dict(self, row) -> Dict[str, Any]:
        reply = None
        if row["reply_message"]:
            reply = {
                "sender": row["reply_sender"] or "家屬",
                "time": row["reply_time"] or "",
                "message": row["reply_message"]
            }
        demands = json.loads(row["suspicious_demands_json"] or "[]")
        row_keys = row.keys()
        fq: Dict[str, Any] = {}
        if "five_questions_json" in row_keys and row["five_questions_json"]:
            try:
                fq = json.loads(row["five_questions_json"] or "{}")
            except Exception:
                fq = {}
        img_id = (row["image_id"] or "") if "image_id" in row_keys else ""
        if not fq or not any(fq.values()) or not img_id:
            try:
                conn = get_db_connection()
                cur = conn.cursor()
                cur.execute(
                    """
                    SELECT q1_what_is_it, q2_need_action, q3_where_and_what, q4_where_to_sign, q5_important_notes, original_image_url
                    FROM recognition_records
                    WHERE doc_title = ?
                    ORDER BY rowid DESC LIMIT 1
                    """,
                    (row["doc_title"],)
                )
                rrec = cur.fetchone()
                conn.close()
                if rrec:
                    if not fq or not any(fq.values()):
                        fq = {
                            "what_is_it": rrec["q1_what_is_it"] or "",
                            "need_action_and_deadline": rrec["q2_need_action"] or "",
                            "where_and_what_to_bring": rrec["q3_where_and_what"] or "",
                            "where_to_sign": rrec["q4_where_to_sign"] or "",
                            "important_notes": rrec["q5_important_notes"] or "",
                        }
                    if not img_id and rrec["original_image_url"]:
                        img_id = self.save_shared_image(rrec["original_image_url"])
            except Exception:
                pass

        share_text = self.build_line_share_text(
            doc_title=row["doc_title"],
            doc_category=row["doc_category"],
            is_scam=bool(row["is_scam"]),
            summary=row["summary"] or "",
            suspicious_demands=demands,
            custom_note=row["custom_note"] or "",
            five_questions=fq,
            image_source=img_id
        )
        line_share_url = f"https://line.me/R/share?text={urllib.parse.quote(share_text)}"
        line_pushed = bool(row["line_pushed"]) if "line_pushed" in row_keys else False
        # 解析分享文字中的單據原圖檢視頁連結，並提供單據圖片網址給前端（手機原生分享可直接附上圖片檔）
        doc_view_match = re.search(r"https?://\S+/api/line/doc-view/s_[0-9a-f]+", share_text)
        doc_view_url = doc_view_match.group(0) if doc_view_match else ""
        image_url = f"/api/line/doc-image/{img_id}.jpg" if img_id else ""
        return {
            "id": row["id"],
            "timestamp": row["timestamp"],
            "doc_title": row["doc_title"],
            "doc_category": row["doc_category"],
            "alert_type": row["alert_type"],
            "is_scam": bool(row["is_scam"]),
            "summary": row["summary"] or "",
            "suspicious_demands": demands,
            "five_questions": fq,
            "image_id": img_id,
            "image_url": image_url,
            "doc_view_url": doc_view_url,
            "custom_note": row["custom_note"] or "",
            "recipients": json.loads(row["recipients_json"] or "[]"),
            "status": row["status"],
            "line_pushed": line_pushed,
            "line_share_text": share_text,
            "line_share_url": line_share_url,
            "family_reply": reply
        }

    def get_guardians(self) -> List[Dict[str, Any]]:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("SELECT * FROM family_guardians ORDER BY rowid ASC")
        rows = cur.fetchall()
        conn.close()
        result = []
        for r in rows:
            keys = r.keys()
            result.append({
                "id": r["id"],
                "name": r["name"],
                "relation": r["relation"],
                "phone": r["phone"],
                "line_bound": bool(r["line_bound"]),
                "line_user_id": (r["line_user_id"] or "") if "line_user_id" in keys else "",
                "auto_notify_scam": bool(r["auto_notify_scam"])
            })
        return result

    @property
    def notifications(self) -> List[Dict[str, Any]]:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("SELECT * FROM family_notifications ORDER BY rowid DESC")
        rows = cur.fetchall()
        conn.close()
        return [self._notif_row_to_dict(r) for r in rows]

    def add_guardian(
        self,
        name: str,
        relation: str,
        phone: str,
        auto_notify_scam: bool = True,
        line_user_id: str = ""
    ) -> Dict[str, Any]:
        gid = f"g_{uuid.uuid4().hex[:6]}"
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO family_guardians (id, name, relation, phone, line_bound, line_user_id, auto_notify_scam, created_at)
            VALUES (?, ?, ?, ?, 1, ?, ?, ?)
        """, (gid, name, relation, phone, (line_user_id or "").strip(), 1 if auto_notify_scam else 0, now_str))
        conn.commit()
        conn.close()
        return {
            "id": gid,
            "name": name,
            "relation": relation,
            "phone": phone,
            "line_bound": True,
            "line_user_id": (line_user_id or "").strip(),
            "auto_notify_scam": auto_notify_scam
        }

    def update_guardian(
        self,
        guardian_id: str,
        name: str,
        relation: str,
        phone: str,
        auto_notify_scam: bool = True,
        line_user_id: str = ""
    ) -> Optional[Dict[str, Any]]:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("SELECT name, relation FROM family_guardians WHERE id = ?", (guardian_id,))
        old_row = cur.fetchone()

        new_name = name.strip()
        new_rel = relation.strip()
        cur.execute("""
            UPDATE family_guardians
            SET name = ?, relation = ?, phone = ?, line_user_id = ?, auto_notify_scam = ?
            WHERE id = ?
        """, (new_name, new_rel, phone.strip(), (line_user_id or "").strip(), 1 if auto_notify_scam else 0, guardian_id))
        updated = cur.rowcount > 0

        # 同步更新通知紀錄中的收件人名稱與回覆人名稱
        if updated and old_row:
            old_name = old_row["name"]
            new_label = f"{new_name}（{new_rel.split('（')[0]}）"
            cur.execute("SELECT id, recipients_json, reply_sender FROM family_notifications")
            for nrow in cur.fetchall():
                recs = json.loads(nrow["recipients_json"] or "[]")
                new_recs = [new_label if (old_name in r) else r for r in recs]
                rep_sender = nrow["reply_sender"]
                if rep_sender and old_name in rep_sender:
                    rep_sender = new_label
                cur.execute(
                    "UPDATE family_notifications SET recipients_json = ?, reply_sender = ? WHERE id = ?",
                    (json.dumps(new_recs, ensure_ascii=False), rep_sender, nrow["id"])
                )

        conn.commit()
        conn.close()
        if not updated:
            return None
        return {
            "id": guardian_id,
            "name": new_name,
            "relation": new_rel,
            "phone": phone.strip(),
            "line_bound": True,
            "line_user_id": (line_user_id or "").strip(),
            "auto_notify_scam": auto_notify_scam
        }

    def delete_guardian(self, guardian_id: str) -> bool:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("SELECT name FROM family_guardians WHERE id = ?", (guardian_id,))
        old_row = cur.fetchone()
        old_name = old_row["name"] if old_row else ""

        cur.execute("DELETE FROM family_guardians WHERE id = ?", (guardian_id,))
        deleted = cur.rowcount > 0

        # 檢查剩餘守護名單人數：若已全部清除，同步清空舊的家屬通知紀錄；若仍有其他家屬，移除已刪除者的名字
        cur.execute("SELECT COUNT(*) AS cnt FROM family_guardians")
        remaining_cnt = cur.fetchone()["cnt"]
        if remaining_cnt == 0:
            cur.execute("DELETE FROM family_notifications")
        elif old_name:
            cur.execute("SELECT id, recipients_json FROM family_notifications")
            for nrow in cur.fetchall():
                recs = json.loads(nrow["recipients_json"] or "[]")
                filtered = [r for r in recs if old_name not in r]
                cur.execute(
                    "UPDATE family_notifications SET recipients_json = ? WHERE id = ?",
                    (json.dumps(filtered, ensure_ascii=False), nrow["id"])
                )

        conn.commit()
        conn.close()
        return deleted

    def delete_notification(self, notif_id: str) -> bool:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("DELETE FROM family_notifications WHERE id = ?", (notif_id,))
        deleted = cur.rowcount > 0
        conn.commit()
        conn.close()
        return deleted

    def clear_all_notifications(self) -> None:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("DELETE FROM family_notifications")
        conn.commit()
        conn.close()

    def mark_notification_line_pushed(self, notif_id: str, status_text: Optional[str] = None) -> Optional[Dict[str, Any]]:
        conn = get_db_connection()
        cur = conn.cursor()
        if status_text:
            cur.execute("""
                UPDATE family_notifications
                SET line_pushed = 1, status = ?
                WHERE id = ?
            """, (status_text, notif_id))
        else:
            cur.execute("""
                UPDATE family_notifications
                SET line_pushed = 1
                WHERE id = ?
            """, (notif_id,))
        conn.commit()
        cur.execute("SELECT * FROM family_notifications WHERE id = ?", (notif_id,))
        row = cur.fetchone()
        conn.close()
        return self._notif_row_to_dict(row) if row else None

    def send_notification(
        self,
        doc_title: str,
        doc_category: str,
        is_scam: bool,
        summary: str,
        alert_type: str = "family_share",
        suspicious_demands: Optional[List[str]] = None,
        custom_note: str = "",
        line_pushed: bool = False,
        five_questions: Optional[Dict[str, Any]] = None,
        image_source: Optional[Union[bytes, str]] = None
    ) -> Dict[str, Any]:
        now_time = datetime.now().strftime("今日 %H:%M")
        created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        img_id = self.save_shared_image(image_source)
        guardians = self.get_guardians()

        recipients = [
            f"{g['name']}（{g['relation'].split('（')[0]}）"
            for g in guardians
            if (is_scam and g.get("auto_notify_scam")) or not is_scam
        ]
        if not recipients and guardians:
            recipients = [f"{guardians[0]['name']}（{guardians[0]['relation']}）"]
        if not recipients:
            recipients = ["LINE 官方帳號全體綁定好友"]

        if line_pushed:
            status = "高風險警報已推播至真實 LINE" if is_scam else "已推播至家屬真實 LINE"
        else:
            status = "高風險警報已即時推播家屬" if is_scam else "已推播至家屬 LINE 與守護端"

        notif_id = f"notif_{uuid.uuid4().hex[:8]}"
        effective_alert_type = "scam_emergency" if is_scam else alert_type

        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO family_notifications (
                id, timestamp, doc_title, doc_category, alert_type, is_scam,
                summary, suspicious_demands_json, five_questions_json, image_id, custom_note, recipients_json,
                status, line_pushed, reply_sender, reply_time, reply_message, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, NULL, ?)
        """, (
            notif_id,
            now_time,
            doc_title,
            doc_category,
            effective_alert_type,
            1 if is_scam else 0,
            summary,
            json.dumps(suspicious_demands or [], ensure_ascii=False),
            json.dumps(five_questions or {}, ensure_ascii=False),
            img_id,
            custom_note,
            json.dumps(recipients, ensure_ascii=False),
            status,
            1 if line_pushed else 0,
            created_at
        ))
        conn.commit()

        cur.execute("SELECT * FROM family_notifications WHERE id = ?", (notif_id,))
        row = cur.fetchone()
        conn.close()
        return self._notif_row_to_dict(row)

    def reply_to_notification(self, notif_id: str, sender: str, message: str) -> Optional[Dict[str, Any]]:
        now_time = datetime.now().strftime("今日 %H:%M")
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("""
            UPDATE family_notifications
            SET status = '已由家屬確認回覆',
                reply_sender = ?,
                reply_time = ?,
                reply_message = ?
            WHERE id = ?
        """, (sender, now_time, message, notif_id))
        conn.commit()

        cur.execute("SELECT * FROM family_notifications WHERE id = ?", (notif_id,))
        row = cur.fetchone()
        conn.close()
        return self._notif_row_to_dict(row) if row else None

    # =========================================================
    # LINE 官方帳號「六宮格圖文功能選單 (Rich Menu)」自動繪製與部署（長輩友善超大字體版）
    # =========================================================
    def render_rich_menu_image(self) -> bytes:
        """
        使用 Pillow 動態繪製 2500 x 1686 高解析度「銀齡家屬守護網」長輩友善超大字體六宮格圖文選單 (PNG)
        - 移除容易產生方框亂碼 (□) 的特殊符號與 Emoji，改用純幾何向量大圖示
        - 主標題放大至 142px 粗體、副標按鈕放大至 78px 粗體，在手機螢幕上一目了然！
        """
        import io
        from PIL import Image, ImageDraw, ImageFont

        W, H = 2500, 1686
        img = Image.new("RGB", (W, H), "#0F3D3E")
        draw = ImageDraw.Draw(img)

        def load_font(size: int):
            font_paths = [
                "/System/Library/Fonts/STHeiti Medium.ttc",
                "/System/Library/Fonts/PingFang.ttc",
                "/System/Library/Fonts/Hiragino Sans GB.ttc",
            ]
            for fp in font_paths:
                if os.path.exists(fp):
                    try:
                        return ImageFont.truetype(fp, size)
                    except Exception:
                        pass
            return ImageFont.load_default()

        font_num = load_font(62)
        font_title = load_font(138)
        font_sub = load_font(76)
        font_icon_txt = load_font(74)

        def draw_centered_text(cx: int, cy: int, text: str, font, fill: str, stroke_width: int = 2):
            bbox = draw.textbbox((0, 0), text, font=font, stroke_width=stroke_width)
            tw = bbox[2] - bbox[0]
            th = bbox[3] - bbox[1]
            draw.text(
                (cx - tw // 2, cy - th // 2 - bbox[1] // 2),
                text,
                fill=fill,
                font=font,
                stroke_width=stroke_width,
                stroke_fill=fill
            )

        def draw_vector_icon(kind: str, cx: int, cy: int, color: str, bg_circle: str):
            # 大圓底 (直徑 210px)
            r = 105
            draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=bg_circle, outline=color, width=8)
            if kind == "camera":
                # 相機機身與鏡頭
                draw.rounded_rectangle([cx - 64, cy - 36, cx + 64, cy + 48], radius=16, fill=color)
                draw.polygon([(cx - 32, cy - 36), (cx - 18, cy - 58), (cx + 18, cy - 58), (cx + 32, cy - 36)], fill=color)
                draw.ellipse([cx - 28, cy - 20, cx + 28, cy + 36], fill="#FFFFFF")
                draw.ellipse([cx - 14, cy - 6, cx + 14, cy + 22], fill=color)
            elif kind == "alert":
                # 警示三角與驚嘆號
                draw.polygon([(cx, cy - 66), (cx - 66, cy + 52), (cx + 66, cy + 52)], fill=color)
                draw.rounded_rectangle([cx - 8, cy - 26, cx + 8, cy + 14], radius=4, fill="#FFFFFF")
                draw.ellipse([cx - 9, cy + 24, cx + 9, cy + 42], fill="#FFFFFF")
            elif kind == "reply":
                # 對話氣泡
                draw.rounded_rectangle([cx - 64, cy - 48, cx + 64, cy + 32], radius=28, fill=color)
                draw.polygon([(cx - 24, cy + 28), (cx - 48, cy + 60), (cx + 6, cy + 28)], fill=color)
                draw.ellipse([cx - 34, cy - 16, cx - 18, cy], fill="#FFFFFF")
                draw.ellipse([cx - 8, cy - 16, cx + 8, cy], fill="#FFFFFF")
                draw.ellipse([cx + 18, cy - 16, cx + 34, cy], fill="#FFFFFF")
            elif kind == "checklist":
                # 證件清單板
                draw.rounded_rectangle([cx - 50, cy - 58, cx + 50, cy + 58], radius=14, fill=color)
                draw.rounded_rectangle([cx - 24, cy - 70, cx + 24, cy - 44], radius=8, fill=bg_circle, outline=color, width=6)
                draw.line([(cx - 26, cy - 16), (cx + 28, cy - 16)], fill="#FFFFFF", width=10)
                draw.line([(cx - 26, cy + 12), (cx + 28, cy + 12)], fill="#FFFFFF", width=10)
                draw.line([(cx - 26, cy + 38), (cx + 14, cy + 38)], fill="#FFFFFF", width=10)
            elif kind == "phone165":
                # 165 盾牌專線
                draw_centered_text(cx, cy - 4, "165", font_icon_txt, color, stroke_width=3)
            elif kind == "family":
                # 雙人守護圖示
                draw.ellipse([cx - 46, cy - 52, cx - 6, cy - 12], fill=color)
                draw.ellipse([cx + 6, cy - 52, cx + 46, cy - 12], fill=color)
                draw.pieslice([cx - 66, cy - 4, cx + 14, cy + 80], 180, 360, fill=color)
                draw.pieslice([cx - 14, cy - 4, cx + 66, cy + 80], 180, 360, fill=color)

        # 六宮格配置 (滿版 3 欄 x 2 列，每格約 810 x 815，字體極大化)
        cells = [
            {
                "col": 0, "row": 0,
                "bg": "#F0FDFA", "border": "#0D9488", "accent": "#0F5C5C", "circle": "#CCFBF1",
                "num": "01", "icon": "camera",
                "title": "拍金融單據",
                "sub": "開啟相機拍照"
            },
            {
                "col": 1, "row": 0,
                "bg": "#FEF2F2", "border": "#DC2626", "accent": "#B91C1C", "circle": "#FEE2E2",
                "num": "02", "icon": "alert",
                "title": "防詐警報",
                "sub": "165 防詐鐵則"
            },
            {
                "col": 2, "row": 0,
                "bg": "#ECFDF5", "border": "#059669", "accent": "#047857", "circle": "#D1FAE5",
                "num": "03", "icon": "reply",
                "title": "回覆長輩",
                "sub": "傳送安心叮嚀"
            },
            {
                "col": 0, "row": 1,
                "bg": "#FFFBEB", "border": "#D97706", "accent": "#B45309", "circle": "#FEF3C7",
                "num": "04", "icon": "checklist",
                "title": "應備四寶",
                "sub": "雙證件與印章"
            },
            {
                "col": 1, "row": 1,
                "bg": "#EFF6FF", "border": "#2563EB", "accent": "#1D4ED8", "circle": "#DBEAFE",
                "num": "05", "icon": "phone165",
                "title": "撥打 165",
                "sub": "反詐騙專線"
            },
            {
                "col": 2, "row": 1,
                "bg": "#F5F3FF", "border": "#7C3AED", "accent": "#6D28D9", "circle": "#EDE9FE",
                "num": "06", "icon": "family",
                "title": "分享家人",
                "sub": "轉傳家庭群組"
            }
        ]

        col_w = W // 3
        row_h = H // 2

        for c in cells:
            x1 = c["col"] * col_w + 18
            y1 = c["row"] * row_h + 18
            x2 = (c["col"] + 1) * col_w - 18
            y2 = (c["row"] + 1) * row_h - 18
            cx = (x1 + x2) // 2

            # 卡片白亮底與高對比粗外框
            draw.rounded_rectangle([x1, y1, x2, y2], radius=44, fill=c["bg"], outline=c["border"], width=12)

            # 左上角大編號標籤
            draw.rounded_rectangle([x1 + 32, y1 + 32, x1 + 168, y1 + 124], radius=28, fill=c["accent"])
            draw_centered_text(x1 + 100, y1 + 78, c["num"], font_num, "#FFFFFF", stroke_width=2)

            # 上方中央大型向量圖示
            draw_vector_icon(c["icon"], cx + 30, y1 + 155, c["accent"], c["circle"])

            # 超大主標題 (138px 粗體，置中)
            draw_centered_text(cx, y1 + 415, c["title"], font_title, c["accent"], stroke_width=3)

            # 底部滿版高對比行動按鈕列 (76px 粗體白字)
            btn_y1 = y2 - 195
            btn_y2 = y2 - 34
            draw.rounded_rectangle([x1 + 36, btn_y1, x2 - 36, btn_y2], radius=36, fill=c["accent"])
            draw_centered_text(cx, (btn_y1 + btn_y2) // 2, c["sub"], font_sub, "#FFFFFF", stroke_width=2)

        buf = io.BytesIO()
        img.save(buf, format="PNG", optimize=True)
        return buf.getvalue()

    def build_service_menu_flex(self) -> Dict[str, Any]:
        """
        建立支援電腦版與手機版 LINE 的「銀齡家屬守護網・互動式六大功能服務選單」Flex Carousel
        """
        reassure_text = urllib.parse.quote(
            "爸／媽，我有收到「銀齡家屬守護網」的通知了！這張單子請先放在客廳桌上，千萬不要自己去匯款或給密碼，我下班回家陪您一起看！❤️"
        )
        checklist_text = urllib.parse.quote(
            "📋【銀齡金融翻譯官｜長輩臨櫃辦理必帶四寶】\n"
            "1️⃣ 本人國民身分證正本\n"
            "2️⃣ 第二證件（健保卡或駕照）\n"
            "3️⃣ 原留印鑑（開戶或保單印章）\n"
            "4️⃣ 本次收到的紙本通知書／存摺\n"
            "💡 出門前逐項核對，免白跑一趟銀行！"
        )
        antiscam_text = urllib.parse.quote(
            "🚨【銀齡金融翻譯官｜165 防詐三大鐵則】\n"
            "❌ 1. 要求「30分鐘內匯款至指定私人帳戶／安全帳戶」必為詐騙！\n"
            "❌ 2. 要求「切勿告知銀行行員或家人」必為詐騙！\n"
            "❌ 3. 索取「網銀密碼、提款卡密碼或簡訊驗證碼(OTP)」必為詐騙！\n"
            "📞 遇到可疑單據請立即撥打 165 反詐騙專線或請家人把關！"
        )
        share_system_text = urllib.parse.quote(
            "💚【銀齡金融翻譯官・家屬守護網】\n"
            "鐵三角防護：長輩操作・AI解讀・家人把關！\n"
            "長輩收到看不懂的銀行通知單、保單催告或可疑信件，拍下來即可獲得固定五題白話導讀、國台語朗讀與家屬防詐推播！"
        )

        return {
            "type": "flex",
            "altText": "📋【銀齡家屬守護網】官方帳號六大功能服務選單（電腦與手機皆可點擊操作）",
            "contents": {
                "type": "carousel",
                "contents": [
                    {
                        "type": "bubble",
                        "header": {
                            "type": "box",
                            "layout": "vertical",
                            "backgroundColor": "#0F5C5C",
                            "paddingAll": "16px",
                            "contents": [
                                {
                                    "type": "text",
                                    "text": "銀齡家屬守護網｜功能選單 (1/2)",
                                    "color": "#99F6E4",
                                    "size": "xs",
                                    "weight": "bold"
                                },
                                {
                                    "type": "text",
                                    "text": "📸 文件導讀與家屬安心聯繫",
                                    "color": "#FFFFFF",
                                    "size": "md",
                                    "weight": "bold",
                                    "margin": "xs"
                                }
                            ]
                        },
                        "body": {
                            "type": "box",
                            "layout": "vertical",
                            "spacing": "sm",
                            "contents": [
                                {
                                    "type": "text",
                                    "text": "歡迎使用「銀齡家屬守護網」官方服務選單！請直接點擊下方功能按鈕操作：",
                                    "size": "xs",
                                    "color": "#475569",
                                    "wrap": True
                                },
                                {
                                    "type": "button",
                                    "style": "primary",
                                    "color": "#0F5C5C",
                                    "height": "sm",
                                    "margin": "md",
                                    "action": {
                                        "type": "uri",
                                        "label": "📸 1. 開啟相機拍金融單據",
                                        "uri": "https://line.me/R/nv/camera/"
                                    }
                                },
                                {
                                    "type": "button",
                                    "style": "primary",
                                    "color": "#059669",
                                    "height": "sm",
                                    "action": {
                                        "type": "uri",
                                        "label": "💬 2. 一鍵傳送安心叮嚀給爸媽",
                                        "uri": f"https://line.me/R/share?text={reassure_text}"
                                    }
                                },
                                {
                                    "type": "button",
                                    "style": "secondary",
                                    "height": "sm",
                                    "action": {
                                        "type": "uri",
                                        "label": "📋 3. 轉傳「臨櫃必帶四寶清單」",
                                        "uri": f"https://line.me/R/share?text={checklist_text}"
                                    }
                                }
                            ]
                        }
                    },
                    {
                        "type": "bubble",
                        "header": {
                            "type": "box",
                            "layout": "vertical",
                            "backgroundColor": "#B91C1C",
                            "paddingAll": "16px",
                            "contents": [
                                {
                                    "type": "text",
                                    "text": "銀齡家屬守護網｜功能選單 (2/2)",
                                    "color": "#FECACA",
                                    "size": "xs",
                                    "weight": "bold"
                                },
                                {
                                    "type": "text",
                                    "text": "🚨 165 防詐攔截與家庭聯防",
                                    "color": "#FFFFFF",
                                    "size": "md",
                                    "weight": "bold",
                                    "margin": "xs"
                                }
                            ]
                        },
                        "body": {
                            "type": "box",
                            "layout": "vertical",
                            "spacing": "sm",
                            "contents": [
                                {
                                    "type": "text",
                                    "text": "遇到要求限時匯款、安全帳戶或保密之可疑單據，請立即使用以下防詐工具：",
                                    "size": "xs",
                                    "color": "#475569",
                                    "wrap": True
                                },
                                {
                                    "type": "button",
                                    "style": "primary",
                                    "color": "#DC2626",
                                    "height": "sm",
                                    "margin": "md",
                                    "action": {
                                        "type": "uri",
                                        "label": "🚨 4. 傳送「165防詐三大鐵則」",
                                        "uri": f"https://line.me/R/share?text={antiscam_text}"
                                    }
                                },
                                {
                                    "type": "button",
                                    "style": "primary",
                                    "color": "#1D4ED8",
                                    "height": "sm",
                                    "action": {
                                        "type": "uri",
                                        "label": "📞 5. 手機一鍵撥打 165 專線",
                                        "uri": "tel:165"
                                    }
                                },
                                {
                                    "type": "button",
                                    "style": "secondary",
                                    "height": "sm",
                                    "action": {
                                        "type": "uri",
                                        "label": "👨‍👩‍👧 6. 邀請家人加入守護網",
                                        "uri": f"https://line.me/R/share?text={share_system_text}"
                                    }
                                }
                            ]
                        }
                    }
                ]
            }
        }

    async def deploy_line_rich_menu(
        self,
        channel_access_token: Optional[str] = None,
        push_flex_menu: bool = True
    ) -> Dict[str, Any]:
        """
        一鍵向 LINE 官方伺服器建立六宮格圖文選單 (Rich Menu)、上傳 Pillow 繪製之高解析度超大字選單圖片、
        設為預設選單（並清除舊版選單確保手機立即刷新）！
        """
        cfg = self.get_line_config()
        token = (channel_access_token or "").strip() or cfg["_raw_token"]
        if not token:
            return {
                "ok": False,
                "error": "尚未設定 LINE Channel Access Token，請先綁定官方帳號"
            }

        reassure_uri = "https://line.me/R/share?text=" + urllib.parse.quote(
            "爸／媽，我有收到「銀齡家屬守護網」的通知了！這張單子請先放在客廳桌上，千萬不要自己去匯款或給密碼，我下班回家陪您一起看！❤️"
        )
        checklist_uri = "https://line.me/R/share?text=" + urllib.parse.quote(
            "📋【長輩臨櫃辦理必帶四寶】\n1. 身分證正本\n2. 第二證件（健保卡）\n3. 原留印鑑\n4. 紙本通知單／存摺"
        )
        antiscam_uri = "https://line.me/R/share?text=" + urllib.parse.quote(
            "🚨【銀齡家屬守護網・防詐提醒】\n凡要求「30分鐘內匯款至私人帳戶」、「切勿告知行員或家人」、「索取密碼/OTP」皆為詐騙！請立即撥打 165 查證！"
        )
        share_family_uri = "https://line.me/R/share?text=" + urllib.parse.quote(
            "💚【銀齡金融翻譯官・家屬守護網】\n鐵三角防護：長輩操作・AI解讀・家人把關！收到看不懂的銀行或保險通知單，先讓 AI 白話導讀並請家人把關！"
        )

        col_w = 2500 // 3
        row_h = 1686 // 2

        rich_menu_body = {
            "size": {"width": 2500, "height": 1686},
            "selected": True,
            "name": "銀齡家屬守護網_超大字六宮格選單",
            "chatBarText": "開啟銀齡守護功能選單 ▾",
            "areas": [
                {
                    "bounds": {"x": 0, "y": 0, "width": col_w, "height": row_h},
                    "action": {
                        "type": "uri",
                        "label": "拍金融單據",
                        "uri": "https://line.me/R/nv/camera/"
                    }
                },
                {
                    "bounds": {"x": col_w, "y": 0, "width": col_w, "height": row_h},
                    "action": {
                        "type": "uri",
                        "label": "防詐警報提醒",
                        "uri": antiscam_uri
                    }
                },
                {
                    "bounds": {"x": col_w * 2, "y": 0, "width": 2500 - col_w * 2, "height": row_h},
                    "action": {
                        "type": "uri",
                        "label": "一鍵回覆長輩",
                        "uri": reassure_uri
                    }
                },
                {
                    "bounds": {"x": 0, "y": row_h, "width": col_w, "height": 1686 - row_h},
                    "action": {
                        "type": "uri",
                        "label": "臨櫃應備四寶",
                        "uri": checklist_uri
                    }
                },
                {
                    "bounds": {"x": col_w, "y": row_h, "width": col_w, "height": 1686 - row_h},
                    "action": {
                        "type": "uri",
                        "label": "撥打165專線",
                        "uri": "tel:165"
                    }
                },
                {
                    "bounds": {"x": col_w * 2, "y": row_h, "width": 2500 - col_w * 2, "height": 1686 - row_h},
                    "action": {
                        "type": "uri",
                        "label": "分享守護給家人",
                        "uri": share_family_uri
                    }
                }
            ]
        }

        headers_json = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json"
        }

        try:
            png_bytes = self.render_rich_menu_image()
            async with httpx.AsyncClient(timeout=25.0) as client:
                # 先取得舊的 Rich Menu 列表以便稍後清理
                old_menus_resp = await client.get(
                    "https://api.line.me/v2/bot/richmenu/list",
                    headers={"Authorization": f"Bearer {token}"}
                )
                old_menu_ids = []
                if old_menus_resp.status_code == 200:
                    old_menu_ids = [m.get("richMenuId") for m in old_menus_resp.json().get("richmenus", []) if m.get("richMenuId")]

                # 1. 建立 Rich Menu 結構
                create_resp = await client.post(
                    "https://api.line.me/v2/bot/richmenu",
                    headers=headers_json,
                    json=rich_menu_body
                )
                if create_resp.status_code != 200:
                    return {
                        "ok": False,
                        "error": f"建立 Rich Menu 結構失敗 (HTTP {create_resp.status_code})：{create_resp.text[:200]}"
                    }
                rich_menu_id = create_resp.json().get("richMenuId")

                # 2. 上傳 2500x1686 PNG 選單圖片至 api-data.line.me
                upload_resp = await client.post(
                    f"https://api-data.line.me/v2/bot/richmenu/{rich_menu_id}/content",
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Content-Type": "image/png"
                    },
                    content=png_bytes
                )
                if upload_resp.status_code != 200:
                    return {
                        "ok": False,
                        "error": f"上傳 Rich Menu 圖檔失敗 (HTTP {upload_resp.status_code})：{upload_resp.text[:200]}"
                    }

                # 3. 設定為全體好友預設開啟的圖文選單
                default_resp = await client.post(
                    f"https://api.line.me/v2/bot/user/all/richmenu/{rich_menu_id}",
                    headers={"Authorization": f"Bearer {token}"}
                )
                if default_resp.status_code != 200:
                    return {
                        "ok": False,
                        "error": f"綁定預設 Rich Menu 失敗 (HTTP {default_resp.status_code})：{default_resp.text[:200]}"
                    }

                # 刪除舊版 Rich Menu 讓手機端立即強制更新為超大字版
                for old_id in old_menu_ids:
                    if old_id != rich_menu_id:
                        await client.delete(
                            f"https://api.line.me/v2/bot/richmenu/{old_id}",
                            headers={"Authorization": f"Bearer {token}"}
                        )

                # 4. 同步廣播「互動式六大功能服務選單 Flex Carousel」至聊天室
                if push_flex_menu:
                    flex_menu = self.build_service_menu_flex()
                    await client.post(
                        "https://api.line.me/v2/bot/message/broadcast",
                        headers=headers_json,
                        json={"messages": [flex_menu]}
                    )

                return {
                    "ok": True,
                    "rich_menu_id": rich_menu_id,
                    "message": "🎉 已成功將「長輩友善超大字體版・六宮格圖文選單」更新至您的 LINE 官方帳號（重新進出聊天室即可看到超大字體選單）！"
                }
        except Exception as e:
            return {
                "ok": False,
                "error": f"部署 LINE 圖文選單時發生異常：{str(e)}"
            }

    # =========================================================
    # LINE Webhook 雙向對話回覆（家屬 LINE 打字同步回長輩網頁 ＋ LINE 拍單據 AI 即時導讀）
    # =========================================================
    async def set_line_webhook_url(self, webhook_url: str, channel_access_token: Optional[str] = None) -> Dict[str, Any]:
        cfg = self.get_line_config()
        token = (channel_access_token or "").strip() or cfg["_raw_token"]
        if not token:
            return {"ok": False, "error": "尚未設定 LINE Channel Access Token"}
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json"
        }
        try:
            async with httpx.AsyncClient(timeout=12.0) as client:
                resp = await client.put(
                    "https://api.line.me/v2/bot/channel/webhook/endpoint",
                    headers=headers,
                    json={"endpoint": webhook_url.strip()}
                )
                if resp.status_code == 200:
                    return {
                        "ok": True,
                        "webhook_url": webhook_url.strip(),
                        "message": f"已成功將 LINE 官方帳號 Webhook 雙向對話網址設定為：{webhook_url.strip()}"
                    }
                return {
                    "ok": False,
                    "error": f"設定 Webhook 失敗 (HTTP {resp.status_code})：{resp.text[:200]}"
                }
        except Exception as e:
            return {"ok": False, "error": f"設定 Webhook 連線異常：{str(e)}"}

    async def _get_line_user_display_name(self, user_id: str, token: str) -> str:
        if not user_id or not token:
            return "家屬（LINE）"
        try:
            async with httpx.AsyncClient(timeout=6.0) as client:
                resp = await client.get(
                    f"https://api.line.me/v2/bot/profile/{user_id}",
                    headers={"Authorization": f"Bearer {token}"}
                )
                if resp.status_code == 200:
                    name = resp.json().get("displayName", "").strip()
                    if name:
                        return f"{name}（LINE）"
        except Exception:
            pass
        return "家屬（LINE）"

    async def _reply_line(self, reply_token: str, messages: List[Dict[str, Any]], token: str, user_id: str = "") -> None:
        if not token:
            return
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json"
        }
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                if reply_token:
                    resp = await client.post(
                        "https://api.line.me/v2/bot/message/reply",
                        headers=headers,
                        json={
                            "replyToken": reply_token,
                            "messages": messages[:5]
                        }
                    )
                    if resp.status_code == 200:
                        return
                # Fallback: 若 replyToken 逾時或失效，自動改用 Push 或 Broadcast 送達
                if user_id:
                    p_resp = await client.post(
                        "https://api.line.me/v2/bot/message/push",
                        headers=headers,
                        json={"to": user_id, "messages": messages[:5]}
                    )
                    if p_resp.status_code == 200:
                        return
                await client.post(
                    "https://api.line.me/v2/bot/message/broadcast",
                    headers=headers,
                    json={"messages": messages[:5]}
                )
        except Exception as e:
            print("LINE reply error:", e)

    async def handle_webhook_events(self, events: List[Dict[str, Any]]) -> Dict[str, Any]:
        cfg = self.get_line_config()
        token = cfg["_raw_token"]
        if not token:
            return {"status": "ignored", "reason": "no_token"}

        from scam_detector import analyze_scam_risk
        from image_processor import preprocess_and_check_image
        from ai_analyzer import analyze_financial_document
        from history_store import history_store

        processed = 0
        for ev in events:
            ev_type = ev.get("type")
            reply_token = ev.get("replyToken", "")
            source = ev.get("source") or {}
            user_id = source.get("userId", "")

            # 當家屬新加入好友 (follow) 時，自動歡迎並附上六大功能選單
            if ev_type == "follow" and reply_token:
                welcome_msg = {
                    "type": "text",
                    "text": (
                        "💚 歡迎加入【銀齡家屬守護網】！\n"
                        "您可以直接在這個聊天室：\n"
                        "1️⃣ 直接打字回覆長輩（訊息會自動同步顯示在長輩的網頁畫面上！）\n"
                        "2️⃣ 直接傳送「金融通知單照片」，AI 會立即為您做五題白話導讀與防詐把關！\n"
                        "3️⃣ 輸入「選單」或點選下方六宮格使用快捷服務。"
                    )
                }
                await self._reply_line(reply_token, [welcome_msg, self.build_service_menu_flex()], token)
                processed += 1
                continue

            if ev_type != "message":
                continue

            msg_obj = ev.get("message") or {}
            msg_type = msg_obj.get("type")

            # A. 收到文字訊息
            if msg_type == "text":
                user_text = (msg_obj.get("text") or "").strip()
                if not user_text:
                    continue

                sender_name = await self._get_line_user_display_name(user_id, token)

                # 1. 呼叫功能選單
                if user_text.lower() in ("選單", "功能", "服務", "menu", "help", "說明"):
                    await self._reply_line(reply_token, [self.build_service_menu_flex()], token)
                    processed += 1
                    continue

                # 2. 查詢臨櫃應備四寶
                if any(k in user_text for k in ("四寶", "應備", "證件", "帶什麼")):
                    checklist_reply = {
                        "type": "text",
                        "text": (
                            "📋【銀齡金融翻譯官｜長輩臨櫃辦理必帶四寶】\n"
                            "1️⃣ 本人國民身分證正本\n"
                            "2️⃣ 第二證件（健保卡或駕照）\n"
                            "3️⃣ 原留印鑑（開戶或保單印章）\n"
                            "4️⃣ 本次收到的紙本通知書／存摺\n\n"
                            "💡 提醒長輩出門前逐項勾選核對，免白跑一趟銀行！"
                        )
                    }
                    await self._reply_line(reply_token, [checklist_reply], token)
                    processed += 1
                    continue

                # 3. 若貼上可疑簡訊或詢問詐騙關鍵字（且不是回覆爸媽的叮嚀）
                scam_check = analyze_scam_risk(user_text)
                is_direct_family_reply = any(w in user_text for w in ("爸", "媽", "阿公", "阿嬤", "爺爺", "奶奶", "我下班", "我載", "幫您", "別匯款", "不要匯", "放心"))
                if scam_check.get("is_scam") and not is_direct_family_reply and len(user_text) >= 12:
                    demands = scam_check.get("suspicious_demands", [])
                    flex_alert = self.build_line_flex_message(
                        doc_title="LINE 訊息 165 防詐即時檢測",
                        doc_category="可疑文字／簡訊審查",
                        is_scam=True,
                        summary=scam_check.get("warning_banner") or "偵測到高風險詐騙話術！請切勿匯款或提供密碼，並撥打 165 查證！",
                        suspicious_demands=demands,
                        custom_note="此為您剛傳送之文字的 AI 防詐分析結果"
                    )
                    await self._reply_line(reply_token, [flex_alert], token)
                    processed += 1
                    continue

                # 4. 家屬直接打字回覆長輩 -> 自動同步寫入最新一筆通知的 family_reply！
                notifs = self.notifications
                target_notif = notifs[0] if notifs else None
                if target_notif:
                    self.reply_to_notification(
                        notif_id=target_notif["id"],
                        sender=sender_name,
                        message=user_text
                    )
                    doc_title = target_notif["doc_title"]
                else:
                    # 若尚無通知，自動建立一筆家屬主動叮嚀通知並寫入回覆
                    created = self.send_notification(
                        doc_title="家屬 LINE 主動安心叮嚀",
                        doc_category="家屬雙向互動",
                        is_scam=False,
                        summary="家屬透過 LINE 官方帳號傳送了即時關懷與叮嚀訊息。",
                        line_pushed=True
                    )
                    self.reply_to_notification(
                        notif_id=created["id"],
                        sender=sender_name,
                        message=user_text
                    )
                    doc_title = created["doc_title"]

                confirm_bubble = {
                    "type": "flex",
                    "altText": f"✅ 已將您的叮嚀同步傳回長輩畫面：「{user_text}」",
                    "contents": {
                        "type": "bubble",
                        "header": {
                            "type": "box",
                            "layout": "vertical",
                            "backgroundColor": "#059669",
                            "paddingAll": "14px",
                            "contents": [
                                {
                                    "type": "text",
                                    "text": "銀齡家屬守護網・雙向即時同步",
                                    "color": "#D1FAE5",
                                    "size": "xs",
                                    "weight": "bold"
                                },
                                {
                                    "type": "text",
                                    "text": "✅ 已同步顯示於長輩導讀畫面！",
                                    "color": "#FFFFFF",
                                    "size": "md",
                                    "weight": "bold",
                                    "margin": "xs"
                                }
                            ]
                        },
                        "body": {
                            "type": "box",
                            "layout": "vertical",
                            "spacing": "sm",
                            "contents": [
                                {
                                    "type": "text",
                                    "text": f"📄 對應單據：{doc_title}",
                                    "size": "xs",
                                    "color": "#64748B",
                                    "weight": "bold",
                                    "wrap": True
                                },
                                {
                                    "type": "text",
                                    "text": f"👤 回覆人：{sender_name}",
                                    "size": "xs",
                                    "color": "#64748B"
                                },
                                {
                                    "type": "separator",
                                    "margin": "sm"
                                },
                                {
                                    "type": "text",
                                    "text": f"「{user_text}」",
                                    "size": "md",
                                    "weight": "bold",
                                    "color": "#065F46",
                                    "wrap": True,
                                    "margin": "sm"
                                },
                                {
                                    "type": "text",
                                    "text": "💡 長輩在「銀齡金融翻譯官」網頁上已可立即看到並聽取您的安心回覆！您也可直接傳金融單據照片至此進行 AI 導讀。",
                                    "size": "xxs",
                                    "color": "#64748B",
                                    "wrap": True,
                                    "margin": "md"
                                }
                            ]
                        }
                    }
                }
                await self._reply_line(reply_token, [confirm_bubble], token)
                processed += 1

            # B. 收到照片訊息（直接在 LINE 拍金融單據 ➔ AI 辨識五題白話導讀並回覆！）
            elif msg_type == "image":
                msg_id = msg_obj.get("id")
                if not msg_id:
                    continue
                try:
                    async with httpx.AsyncClient(timeout=20.0) as client:
                        img_resp = await client.get(
                            f"https://api-data.line.me/v2/bot/message/{msg_id}/content",
                            headers={"Authorization": f"Bearer {token}"}
                        )
                    if img_resp.status_code == 200 and img_resp.content:
                        img_bytes = img_resp.content
                        preprocess_res = preprocess_and_check_image(image_bytes=img_bytes)
                        enhanced_bytes = preprocess_res.pop("enhanced_image_bytes", img_bytes)
                        analysis_res = await analyze_financial_document(
                            masked_image_url=preprocess_res["masked_image_url"],
                            image_bytes=enhanced_bytes,
                            filename=f"LINE_photo_{msg_id}.jpg"
                        )
                        history_store.add_record(
                            source_type="upload",
                            filename=f"LINE傳圖_{analysis_res['doc_title']}.jpg",
                            document_id="line_upload",
                            original_image_url=preprocess_res["enhanced_image_url"],
                            preprocessing=preprocess_res,
                            analysis=analysis_res
                        )
                        fq = analysis_res.get("five_questions") or {}
                        img_id = self.save_shared_image(img_bytes)
                        note_str = f"期限：{analysis_res.get('deadline', '請見單據')}｜下一步：{analysis_res.get('next_step_short', '')}"
                        flex_card = self.build_line_flex_message(
                            doc_title=analysis_res["doc_title"],
                            doc_category=analysis_res["doc_category"],
                            is_scam=analysis_res["is_scam"],
                            summary=analysis_res["summary_one_line"],
                            suspicious_demands=analysis_res.get("scam_analysis", {}).get("suspicious_demands", []),
                            custom_note=note_str,
                            five_questions=fq,
                            image_source=img_id
                        )
                        five_q_text = {
                            "type": "text",
                            "text": self.build_line_share_text(
                                doc_title=analysis_res["doc_title"],
                                doc_category=analysis_res["doc_category"],
                                is_scam=analysis_res["is_scam"],
                                summary=analysis_res["summary_one_line"],
                                suspicious_demands=analysis_res.get("scam_analysis", {}).get("suspicious_demands", []),
                                custom_note=note_str,
                                five_questions=fq,
                                image_source=img_id
                            )
                        }
                        await self._reply_line(reply_token, [flex_card, five_q_text], token)
                        processed += 1
                except Exception as e:
                    print("LINE image analyze error:", e)
                    await self._reply_line(
                        reply_token,
                        [{"type": "text", "text": f"⚠️ 單據影像解析時發生問題：{str(e)[:100]}"}],
                        token
                    )

        return {"status": "ok", "processed": processed}


guardian_store = FamilyGuardianStore()



