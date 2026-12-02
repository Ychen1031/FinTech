"""
模組三：防詐警示 ＋ 台灣主要金融機構「官方客服電話白名單反查」＆「釣魚網址攔截」引擎
(Scam Detection, Official Bank Hotline Whitelist Reverse-Lookup & Phishing URL Interceptor)

負責：
1. 六大高齡金融詐騙話術規則比對（私人帳戶、限時匯款、切勿問行員、加私人 LINE、索取密碼/OTP、保證高報酬）
2. 台灣 18 大主要銀行／郵局／保險／公用事業「官方客服專線與官方網域白名單資料庫」反查
3. 單據／簡訊內電話號碼自動擷取與真偽反查（比對官方 0800／市話總機、警示 09xx 私人手機或不明專線）
4. 釣魚網址與異常短網址攔截（攔截 bit.ly / reurl.cc 等不明短網址、.top / .xyz / .vip 等高風險頂級網域與偽冒銀行網域）
"""

from typing import List, Dict, Any, Optional
import re


# =========================================================
# 台灣主要銀行、郵局、壽險與公用事業「官方白名單資料庫」
# =========================================================
TAIWAN_FINANCIAL_WHITELIST: List[Dict[str, Any]] = [
    {
        "code": "700",
        "name": "中華郵政（郵局）",
        "aliases": ["中華郵政", "郵局", "郵政儲金", "郵政"],
        "official_phones": ["0800-700-365", "(02)2721-4269"],
        "phone_digits": ["0800700365", "0227214269"],
        "official_domains": ["post.gov.tw"]
    },
    {
        "code": "004",
        "name": "臺灣銀行",
        "aliases": ["臺灣銀行", "台灣銀行", "臺銀", "台銀"],
        "official_phones": ["0800-025-168", "(02)2191-0025"],
        "phone_digits": ["0800025168", "0221910025"],
        "official_domains": ["bot.com.tw"]
    },
    {
        "code": "005",
        "name": "臺灣土地銀行",
        "aliases": ["土地銀行", "土銀"],
        "official_phones": ["0800-231-590", "(02)2314-6633"],
        "phone_digits": ["0800231590", "0223146633"],
        "official_domains": ["landbank.com.tw"]
    },
    {
        "code": "006",
        "name": "合作金庫商業銀行",
        "aliases": ["合作金庫", "合庫"],
        "official_phones": ["0800-033-175", "(04)2227-3131"],
        "phone_digits": ["0800033175", "0422273131"],
        "official_domains": ["tcb-bank.com.tw"]
    },
    {
        "code": "007",
        "name": "第一商業銀行",
        "aliases": ["第一銀行", "第一商業銀行", "一銀"],
        "official_phones": ["0800-031-111", "(02)2181-1111"],
        "phone_digits": ["0800031111", "0221811111"],
        "official_domains": ["firstbank.com.tw"]
    },
    {
        "code": "008",
        "name": "華南商業銀行",
        "aliases": ["華南銀行", "華南商業銀行", "華銀"],
        "official_phones": ["(02)2181-0101", "0800-487-888"],
        "phone_digits": ["0221810101", "0800487888"],
        "official_domains": ["hncb.com.tw"]
    },
    {
        "code": "009",
        "name": "彰化商業銀行",
        "aliases": ["彰化銀行", "彰化商業銀行", "彰銀"],
        "official_phones": ["0800-365-889", "(02)412-2222"],
        "phone_digits": ["0800365889", "024122222", "4122222"],
        "official_domains": ["bankchb.com"]
    },
    {
        "code": "012",
        "name": "台北富邦銀行／富邦人壽",
        "aliases": ["台北富邦", "富邦銀行", "富邦人壽", "富邦產險", "富邦"],
        "official_phones": ["0800-007-889", "0800-060-000", "(02)8751-6665"],
        "phone_digits": ["0800007889", "0800060000", "0287516665"],
        "official_domains": ["fubon.com"]
    },
    {
        "code": "013",
        "name": "國泰世華銀行／國泰人壽",
        "aliases": ["國泰世華", "國泰銀行", "國泰人壽", "國泰"],
        "official_phones": ["0800-818-001", "0800-036-599", "(02)2383-1000"],
        "phone_digits": ["0800818001", "0800036599", "0223831000"],
        "official_domains": ["cathaybk.com.tw", "cathaylife.com.tw", "cathayholdings.com"]
    },
    {
        "code": "017",
        "name": "兆豐國際商業銀行",
        "aliases": ["兆豐銀行", "兆豐國際商業銀行", "兆豐商銀", "兆豐"],
        "official_phones": ["0800-016-168", "(02)8982-0000"],
        "phone_digits": ["0800016168", "0289820000"],
        "official_domains": ["megabank.com.tw"]
    },
    {
        "code": "807",
        "name": "永豐商業銀行",
        "aliases": ["永豐銀行", "永豐商業銀行", "永豐"],
        "official_phones": ["0800-088-111", "(02)2505-9999"],
        "phone_digits": ["0800088111", "0225059999"],
        "official_domains": ["sinopac.com"]
    },
    {
        "code": "808",
        "name": "玉山商業銀行",
        "aliases": ["玉山銀行", "玉山商業銀行", "玉山"],
        "official_phones": ["0800-30-1313", "(02)2182-1313"],
        "phone_digits": ["0800301313", "0221821313"],
        "official_domains": ["esunbank.com", "esunbank.com.tw"]
    },
    {
        "code": "812",
        "name": "台新國際商業銀行",
        "aliases": ["台新銀行", "台新國際商業銀行", "台新"],
        "official_phones": ["0800-023-123", "(02)2655-3355"],
        "phone_digits": ["0800023123", "0226553355"],
        "official_domains": ["taishinbank.com.tw"]
    },
    {
        "code": "822",
        "name": "中國信託商業銀行",
        "aliases": ["中國信託商業銀行", "中國信託", "中信銀", "中信"],
        "official_phones": ["0800-024-365", "(02)2745-8080"],
        "phone_digits": ["0800024365", "0227458080"],
        "official_domains": ["ctbcbank.com"]
    },
    {
        "code": "103",
        "name": "臺灣新光商業銀行／新光人壽",
        "aliases": ["新光銀行", "新光人壽", "新光"],
        "official_phones": ["0800-081-108", "0800-031-115", "(02)2171-1055"],
        "phone_digits": ["0800081108", "0800031115", "0221711055"],
        "official_domains": ["skbank.com.tw", "skl.com.tw"]
    },
    {
        "code": "TAIPOWER",
        "name": "台灣電力公司（台電）",
        "aliases": ["台灣電力公司", "台電", "電費"],
        "official_phones": ["1911", "0800-031-212"],
        "phone_digits": ["1911", "0800031212"],
        "official_domains": ["taipower.com.tw"]
    },
    {
        "code": "TAIWATER",
        "name": "台灣自來水公司（台水）",
        "aliases": ["台灣自來水公司", "自來水公司", "台水", "水費"],
        "official_phones": ["1910", "0800-000-876"],
        "phone_digits": ["1910", "0800000876"],
        "official_domains": ["water.gov.tw"]
    },
    {
        "code": "165",
        "name": "內政部警政署 165 全民防騙網",
        "aliases": ["165", "反詐騙", "警政署"],
        "official_phones": ["165"],
        "phone_digits": ["165"],
        "official_domains": ["165.npa.gov.tw"]
    }
]

# 常見高風險短網址服務與釣魚頂級網域 (TLD)
SHORT_URL_DOMAINS = {
    "bit.ly", "reurl.cc", "tinyurl.com", "pse.is", "cutt.ly",
    "is.gd", "t.cn", "rb.gy", "shorturl.at", "ow.ly", "tiny.cc"
}
SUSPICIOUS_TLDS = (
    ".top", ".xyz", ".vip", ".club", ".icu", ".wang", ".work",
    ".click", ".link", ".live", ".shop", ".online", ".site", ".buzz", ".cc"
)
BANK_BRAND_KEYWORDS_IN_URL = (
    "ctbc", "cathay", "fubon", "esun", "taishin", "sinopac",
    "firstbank", "megabank", "landbank", "hncb", "post-gov", "taipower", "bank"
)


SCAM_RULES = [
    {
        "id": "private_account_transfer",
        "label": "匯款至私人指定帳戶或安全帳戶",
        "severity": "high",
        "keywords": [
            "私人指定帳戶", "指定帳戶", "驗證金", "安全帳戶", "監管帳戶",
            "保證金", "解除帳戶限制", "解除凍結", "匯入驗證"
        ],
        "description": "正式銀行或政府機關絕對不會要求民眾匯款至「私人帳戶」或繳交「驗證金／保證金」來解除帳戶凍結。"
    },
    {
        "id": "urgent_time_pressure",
        "label": "催促在極短時間內（如 30 分鐘內）完成匯款或操作",
        "severity": "high",
        "keywords": [
            "30分鐘內", "30 分鐘內", "立即匯入", "立即匯款", "限時匯款",
            "帳戶即將被凍結", "立即解除", "逾時將凍結", "兩小時內"
        ],
        "description": "詐騙集團常利用「帳戶即將凍結、限時30分鐘內處理」製造恐慌，讓長輩來不及向家人或銀行查證。"
    },
    {
        "id": "secrecy_demand",
        "label": "要求切勿向銀行人員、警方或家人詢問",
        "severity": "high",
        "keywords": [
            "切勿向銀行人員詢問", "請勿告知銀行", "偵查不公開", "不可告知他人",
            "勿向行員提及", "保密協議", "請勿向他人透露"
        ],
        "description": "要求「不要問銀行行員」是極典型的詐騙話術，目的是避開銀行臨櫃關懷提問與攔阻。"
    },
    {
        "id": "private_line_contact",
        "label": "要求加入私人 LINE 帳號或投資群組並提供金融資料",
        "severity": "high",
        "keywords": [
            "私人LINE", "私人 LINE", "加LINE", "加 LINE", "LINE ID",
            "專員LINE", "理財群組", "飆股群組", "老師帶單", "點擊連結加入"
        ],
        "description": "銀行不會要求客戶加入行員「私人 LINE」辦理帳戶審查或提供存摺、密碼等金融資料。"
    },
    {
        "id": "password_or_otp_request",
        "label": "索取網銀密碼、提款卡密碼或簡訊驗證碼 (OTP)",
        "severity": "high",
        "keywords": [
            "網銀密碼", "提款卡密碼", "驗證碼", "OTP", "安全碼",
            "提供密碼", "交付存摺與印章", "寄出提款卡"
        ],
        "description": "銀行人員在任何情況下都不會向您索取密碼、簡訊驗證碼，也不會派員到府收走您的存摺與提款卡。"
    },
    {
        "id": "high_return_guarantee",
        "label": "宣稱保證高報酬、穩賺不賠或內線抽籤",
        "severity": "high",
        "keywords": [
            "保證獲利", "穩賺不賠", "高報酬", "月息10%", "月息15%", "保本高息",
            "內線消息", "抽中股票", "保證翻倍", "零風險高收益"
        ],
        "description": "依警政署 165 統計，假投資詐騙占全國詐騙財損一半以上，凡標榜「穩賺不賠、保證高報酬」皆為高度可疑訊息。"
    }
]


def verify_phones_and_urls(text: str, issuer: str = "") -> Dict[str, Any]:
    """
    針對單據／簡訊文字與發件機構名稱，執行：
    1. 發件機構官方白名單匹配（回傳該機構之官方 0800 客服專線與官方網域）
    2. 單據內電話號碼擷取與白名單反查（區分：官方白名單總機 / 分行或承辦市話需核實 / 高風險私人手機或偽冒電話）
    3. 釣魚網址與不明短網址自動攔截
    """
    combined_context = f"{issuer or ''}\n{text or ''}"

    # 1. 匹配發件金融機構白名單
    matched_inst: Optional[Dict[str, Any]] = None
    for inst in TAIWAN_FINANCIAL_WHITELIST:
        if inst["code"] == "165":
            continue
        if any(alias in combined_context for alias in inst["aliases"]):
            matched_inst = inst
            break

    all_official_digits = {}
    all_official_domains = {}
    for inst in TAIWAN_FINANCIAL_WHITELIST:
        for d in inst["phone_digits"]:
            all_official_digits[d] = inst["name"]
        for dom in inst["official_domains"]:
            all_official_domains[dom.lower()] = inst["name"]

    # 2. 擷取文字內之電話號碼（排除像 2026-11-06 的日期或帳號遮罩 0912-***-678）
    phone_checks: List[Dict[str, Any]] = []
    seen_phones = set()

    # 匹配 0800 免付費電話、市話 (02)xxxx-xxxx / 07-xxxxxxx、手機 09xx-xxx-xxx
    phone_pattern = re.compile(
        r"(?:0800[-\s]?\d{2,3}[-\s]?\d{3,4}|\(0\d\)\s*\d{3,4}[-\s*]?\d{3,4}|0\d[-\s]\d{3,4}[-\s]\d{3,4}|09\d{2}[-\s]?\d{3}[-\s]?\d{3})"
    )
    for m in phone_pattern.finditer(text or ""):
        raw_phone = m.group(0).strip()
        digits_only = re.sub(r"\D", "", raw_phone)
        if len(digits_only) < 7 or digits_only in seen_phones:
            continue
        # 排除被遮罩的客戶本人範例電話（如 0912-***-678）
        if "*" in raw_phone:
            continue
        seen_phones.add(digits_only)

        if digits_only in all_official_digits:
            owner_name = all_official_digits[digits_only]
            phone_checks.append({
                "phone": raw_phone,
                "status": "verified_official",
                "badge": "✅ 官方白名單認證客服",
                "institution": owner_name,
                "advice": f"此號碼經比對為「{owner_name}」官方認證客服總機，可安心撥打。"
            })
        elif digits_only.startswith("09"):
            # 若單據要求撥打 09 開頭手機（或專員私人電話）
            phone_checks.append({
                "phone": raw_phone,
                "status": "suspicious_mobile",
                "badge": "🚨 警示：私人手機號碼（非銀行官方總機）",
                "institution": matched_inst["name"] if matched_inst else "不明來源",
                "advice": (
                    f"正式銀行通知不會要求客戶回撥「09 開頭私人手機」！"
                    f"請勿撥打此號碼，改撥官方客服 {matched_inst['official_phones'][0] if matched_inst else '165'} 查證。"
                )
            })
        else:
            # 一般市話或部分遮罩之承辦專線（例如 (07)xxx-xxxx 陳小姐）
            phone_checks.append({
                "phone": raw_phone,
                "status": "unverified_landline",
                "badge": "🔍 單據所載市話／承辦分機（建議先向官方總機核實）",
                "institution": matched_inst["name"] if matched_inst else "金融機構／分行",
                "advice": (
                    f"此號碼不在官方 0800 總機白名單內（可能為地方分行或委外催收／協商專線）。"
                    f"為防範偽冒通知單，撥打前建議先致電{matched_inst['name'] + '官方總機 ' + matched_inst['official_phones'][0] if matched_inst else '銀行信用卡背面官方客服或 165'} 確認是否有此承辦人員！"
                )
            })

    # 若內文有 `(07)` 等區碼加上馬賽克或承辦人員（如 `(07)****** 陳小姐`），也主動加入反查提醒！
    if not phone_checks and re.search(r"\(0\d\)", text or ""):
        area_match = re.search(r"\(0\d\)[^\s，。；\n]{0,15}", text or "")
        raw_area_phone = area_match.group(0).strip() if area_match else "(07) 承辦專線"
        phone_checks.append({
            "phone": raw_area_phone,
            "status": "unverified_landline",
            "badge": "🔍 單據所載區碼市話／承辦分機（請先向官方總機核實）",
            "institution": matched_inst["name"] if matched_inst else "發件銀行",
            "advice": (
                f"單據上載有地方區碼聯絡電話（{raw_area_phone}）。為防範詐騙集團偽造紙本通知單，"
                f"建議長輩先撥打{matched_inst['name'] + '官方客服 ' + matched_inst['official_phones'][0] if matched_inst else '存摺／信用卡背面之銀行官方客服總機'} 查證真偽，再決定是否回電！"
            )
        })

    # 3. 擷取文字內之網址 (URL / 網域) 並執行釣魚網域攔截
    url_checks: List[Dict[str, Any]] = []
    seen_urls = set()
    url_pattern = re.compile(
        r"(?:https?://[^\s，。；、）》」\"'>]+|(?:bit\.ly|reurl\.cc|tinyurl\.com|pse\.is|cutt\.ly)/[a-zA-Z0-9_-]+|[a-zA-Z0-9-]+\.(?:com\.tw|gov\.tw|org\.tw|com|net|top|xyz|vip|club|icu|cc)(?:/[^\s，。；、）》」\"'>]*)?)"
    )

    for m in url_pattern.finditer(text or ""):
        raw_url = m.group(0).strip().rstrip(".,;)")
        if raw_url.lower() in seen_urls:
            continue
        seen_urls.add(raw_url.lower())

        # 解析 host
        host = re.sub(r"^https?://", "", raw_url.lower()).split("/")[0].split("?")[0]
        if host.startswith("www."):
            host = host[4:]

        # 比對是否屬於官方白名單網域
        matched_official_owner = None
        for off_dom, owner in all_official_domains.items():
            if host == off_dom or host.endswith("." + off_dom):
                matched_official_owner = owner
                break

        if matched_official_owner:
            url_checks.append({
                "url": raw_url,
                "domain": host,
                "status": "verified_official_domain",
                "badge": f"✅ 官方認證安全網域（{matched_official_owner}）",
                "advice": f"此網址屬於「{matched_official_owner}」官方網站網域（{host}），安全無虞。"
            })
        elif host in SHORT_URL_DOMAINS:
            url_checks.append({
                "url": raw_url,
                "domain": host,
                "status": "phishing_alert",
                "badge": "🚨 已攔截：高風險不明短網址（疑似釣魚連結）",
                "advice": f"正式銀行與政府機關簡訊不會使用「{host}」等免費外部短網址要求登入或驗證！請切勿點擊！"
            })
        elif host.endswith(SUSPICIOUS_TLDS) or any(bk in host for bk in BANK_BRAND_KEYWORDS_IN_URL):
            url_checks.append({
                "url": raw_url,
                "domain": host,
                "status": "phishing_alert",
                "badge": "🚨 已攔截：偽冒金融機構／高風險釣魚網域",
                "advice": (
                    f"網址「{host}」並非台灣銀行官方網域（真實銀行官網多為 .com.tw 或官方認證網域），"
                    f"極可能為騙取網銀帳號密碼之釣魚網站，系統已自動攔截！"
                )
            })
        else:
            url_checks.append({
                "url": raw_url,
                "domain": host,
                "status": "unverified_domain",
                "badge": "⚠️ 非銀行官方白名單網域（請勿輸入帳密）",
                "advice": f"網址「{host}」不在台灣金融機構官方白名單內，請勿在此網頁輸入身分證、網銀帳密或信用卡號。"
            })

    has_phishing_url = any(u["status"] == "phishing_alert" for u in url_checks)
    has_suspicious_phone = any(p["status"] == "suspicious_mobile" for p in phone_checks)

    return {
        "matched_institution": {
            "name": matched_inst["name"],
            "code": matched_inst["code"],
            "official_phones": matched_inst["official_phones"],
            "official_domains": matched_inst["official_domains"]
        } if matched_inst else {
            "name": issuer if issuer and "不明" not in issuer else "台灣金融機構（通用防詐白名單）",
            "code": "BANK",
            "official_phones": ["165（反詐騙專線）", "0800-024-365（中信）", "0800-818-001（國泰）", "0800-700-365（郵局）"],
            "official_domains": ["165.npa.gov.tw"]
        },
        "phone_checks": phone_checks,
        "url_checks": url_checks,
        "has_phishing_url": has_phishing_url,
        "has_suspicious_phone": has_suspicious_phone,
        "whitelist_total_banks": len(TAIWAN_FINANCIAL_WHITELIST)
    }


def analyze_scam_risk(
    text: str,
    extra_demands: Optional[List[str]] = None,
    issuer: str = ""
) -> Dict[str, Any]:
    """
    對文件文字內容進行：
    1. 165 六大詐騙話術規則比對
    2. 台灣主要銀行「官方客服電話白名單反查」
    3. 「釣魚網址與不明短網址」自動攔截
    """
    normalized_text = text or ""
    matched_rules = []
    suspicious_demands = []

    for rule in SCAM_RULES:
        matched_kw = [kw for kw in rule["keywords"] if kw.lower() in normalized_text.lower()]
        if matched_kw:
            matched_rules.append({
                "rule_id": rule["id"],
                "label": rule["label"],
                "severity": rule["severity"],
                "matched_keywords": matched_kw,
                "description": rule["description"]
            })
            suspicious_demands.append(rule["label"])

    # 執行官方電話白名單反查 & 釣魚網址攔截
    whitelist_verification = verify_phones_and_urls(normalized_text, issuer=issuer)

    if whitelist_verification["has_phishing_url"]:
        phishing_urls = [u["url"] for u in whitelist_verification["url_checks"] if u["status"] == "phishing_alert"]
        label = f"攔截到高風險釣魚網址或偽冒短網址（{', '.join(phishing_urls[:2])}）"
        matched_rules.append({
            "rule_id": "phishing_url_intercepted",
            "label": label,
            "severity": "high",
            "matched_keywords": phishing_urls,
            "description": "系統比對台灣主要銀行官方網域白名單，發現非官方之可疑短網址或偽冒網域，切勿點擊或輸入網銀帳密！"
        })
        suspicious_demands.append(label)

    if whitelist_verification["has_suspicious_phone"]:
        mob_phones = [p["phone"] for p in whitelist_verification["phone_checks"] if p["status"] == "suspicious_mobile"]
        label = f"單據要求撥打非官方之私人手機號碼（{', '.join(mob_phones[:2])}）"
        matched_rules.append({
            "rule_id": "fake_hotline_intercepted",
            "label": label,
            "severity": "high",
            "matched_keywords": mob_phones,
            "description": "經比對台灣銀行官方客服白名單，正式銀行不會要求客戶回撥 09 開頭之私人手機辦理帳務解除！"
        })
        suspicious_demands.append(label)

    if extra_demands:
        for demand in extra_demands:
            if demand not in suspicious_demands:
                suspicious_demands.append(demand)

    is_scam_warning = len(matched_rules) > 0 or bool(extra_demands)
    risk_level = "high" if is_scam_warning else "low"

    inst_info = whitelist_verification["matched_institution"]
    primary_official_phone = inst_info["official_phones"][0] if inst_info.get("official_phones") else "請撥打信用卡或存摺背面官方電話"

    return {
        "is_scam_warning": is_scam_warning,
        "risk_level": risk_level,
        "headline": "請先停下，確認後再行動" if is_scam_warning else "未偵測到明顯詐騙話術，仍請留意官方管道核對",
        "suspicious_demands": suspicious_demands,
        "matched_rules": matched_rules,
        "whitelist_verification": whitelist_verification,
        "official_advice": f"請透過「{inst_info['name']}」官方認證專線（{primary_official_phone}）查證，或撥打 165 反詐騙專線確認。",
        "disclaimer": "提醒不代表已完成真偽判定。重要決定請務必向銀行官方客服或家人再次確認。",
        "emergency_contacts": [
            {"name": "內政部警政署反詐騙專線", "phone": "165", "note": "24小時全年無休免費諮詢"},
            {"name": f"{inst_info['name']} 官方白名單客服", "phone": primary_official_phone, "note": "切勿撥打可疑通知單上的私人電話"}
        ]
    }
