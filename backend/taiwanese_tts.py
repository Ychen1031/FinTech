"""
台語道地口語改寫 ＋ 真人級自然語音合成模組 (taiwanese_tts.py)

解決兩大痛點：
1. 「文字與語氣不像台語」：
   透過 to_taiwanese_colloquial() 將國語句式轉換為台灣長輩日常道地台語漢字（教育部臺灣台語推薦用字）：
   - 帳戶 ➔ 銀行戶頭、存摺 ➔ 銀行簿仔、右下角 ➔ 正手爿下跤、印章 ➔ 印仔、蓋章 ➔ 頓印仔
   - 打電話 ➔ 敲電話、帶去 ➔ 紮去、拿去 ➔ 提去、不用 ➔ 免、不要 ➔ 毋通、家人/兒女 ➔ 厝內的序細
   - 金額「元」➔「箍」、醫院 ➔ 病院、幫忙 ➔ 鬥相共
2. 「播放聲音像機器人且台語被用國語唸」：
   - 國語（mandarin）：採用 Microsoft Neural 台灣在地溫柔女聲 (zh-TW-HsiaoChenNeural)，自然親切無機器音。
   - 台語（taiwanese）：採用「意傳科技 鬥拍字台羅標音 (hokbu.ithuan.tw/tau) ➔ 媠聲台語神經語音合成 (hapsing.ithuan.tw/bangtsam)」，
     真正以台灣台語母語發音與變調朗讀！
   - 內建磁碟快取 (data/tts_cache) 與啟動背景預熱，常用範例點擊即 0 秒秒播。
"""

import asyncio
import hashlib
import os
import re
from typing import List, Optional

import httpx

from database import DATA_DIR

TTS_CACHE_DIR = os.path.join(DATA_DIR, "tts_cache")
os.makedirs(TTS_CACHE_DIR, exist_ok=True)

MANDARIN_VOICE = "zh-TW-HsiaoChenNeural"
ITHUAN_TAU_URL = "https://hokbu.ithuan.tw/tau"
ITHUAN_TTS_URL = "https://hapsing.ithuan.tw/bangtsam"
# hapsing 超長或超流時的固定提示音檔大小與 MD5（必須攔截不可寫入快取）
ITHUAN_ERROR_AUDIO_LEN = 75501
ITHUAN_ERROR_AUDIO_MD5 = "554ef3ccee34b5bf8bdb39dcfb3eab28"

# =========================================================
# 一、國語腔 ➔ 道地台灣台語口語漢字改寫規則
# =========================================================

_PROTECTED_TERMS = [
    "給付", "供給", "配給", "自給", "沒收", "沒入", "在地", "現在起", "存在",
    "要件", "要求", "要約", "重要", "主要", "摘要", "必要", "需要帶",
    "還款", "償還", "退還", "返還", "歸還", "繳還", "還清", "還本",
    "身分證", "台語", "國語", "信用卡", "定期定額", "反詐騙", "網路銀行",
]

_REPLACE_RULES = [
    # 稱呼與親切問候
    ("阿公阿嬤您好", "阿公阿媽平安"),
    ("阿公阿嬤", "阿公阿媽"),
    ("您好", "平安"),
    ("我們", "阮"),
    ("咱們", "咱"),
    ("他們", "𪜶"),
    ("她們", "𪜶"),
    ("兒女們", "囝兒序細"),
    ("孩子們", "囝兒序細"),
    ("子女", "囝兒序細"),
    ("兒女", "囝兒序細"),
    ("小孩", "囡仔"),
    ("家人", "厝內的序細"),
    # 金融與方位日常台語詞
    ("右下角", "正手爿下跤"),
    ("左下角", "倒手爿下跤"),
    ("右上角", "正手爿頂頭"),
    ("左上角", "倒手爿頂頭"),
    ("銀行存摺", "銀行簿仔"),
    ("存摺", "銀行簿仔"),
    ("原留印鑑", "開戶彼粒印仔"),
    ("印鑑", "印仔"),
    ("蓋章", "頓印仔"),
    ("印章", "印仔"),
    ("私人指定帳戶", "私人戶頭"),
    ("私人帳戶", "私人戶頭"),
    ("銀行帳戶", "銀行戶頭"),
    ("帳戶裡", "戶頭內底"),
    ("帳戶", "戶頭"),
    ("這張通知單", "這張單仔"),
    ("這張單子", "這張單仔"),
    ("通知書", "通知單"),
    ("單子", "單仔"),
    ("醫院", "病院"),
    ("半毛錢", "半角銀"),
    ("一毛錢", "半角銀"),
    # 否定與能願
    ("千萬不要", "千萬毋通"),
    ("千萬不通", "千萬毋通"),
    ("絕對不會", "絕對袂"),
    ("完全不需要", "完全免"),
    ("不需要", "免"),
    ("不必", "免"),
    ("不用", "免"),
    ("不可以", "袂使"),
    ("不能", "袂使"),
    ("不會", "袂"),
    ("不要", "毋通"),
    ("不通", "毋通"),
    ("不是", "毋是"),
    ("不知道", "毋知影"),
    ("沒辦法", "無法度"),
    ("沒關係", "無要緊"),
    ("沒有", "無"),
    ("還沒", "猶未"),
    ("可以", "會使"),
    ("能夠", "會當"),
    # 疑問詞
    ("為什麼", "是按怎"),
    ("怎麼辦", "欲按怎辦"),
    ("怎麼樣", "按怎"),
    ("怎麼", "按怎"),
    ("什麼", "啥物"),
    ("多少錢", "偌濟錢"),
    ("多少", "偌濟"),
    ("哪裡", "佗位"),
    ("哪一格", "佗一格"),
    ("誰", "啥人"),
    # 時間與方位
    ("現在", "這馬"),
    ("今天", "今仔日"),
    ("明天", "明仔載"),
    ("昨天", "昨昏"),
    ("早上", "透早"),
    ("下午", "下晡"),
    ("晚上", "暗時"),
    ("每個月", "逐個月"),
    ("每天", "逐工"),
    ("時候", "時陣"),
    ("馬上", "隨"),
    ("趕快", "緊"),
    ("盡快", "趁早"),
    ("以前", "進前"),
    ("之前", "進前"),
    ("裡面", "內底"),
    ("上面", "頂頭"),
    ("下面", "下跤"),
    # 常用動作
    ("知道", "知影"),
    ("打電話給", "敲電話予"),
    ("打電話", "敲電話"),
    ("帶著", "紮"),
    ("攜帶", "紮"),
    ("帶去", "紮去"),
    ("拿去", "提去"),
    ("拿到", "提著"),
    ("收到", "收著"),
    ("擔心", "煩惱"),
    ("幫忙", "鬥相共"),
    ("幫您", "共恁鬥"),
    ("一起", "做伙"),
    ("看看", "看覓"),
    ("小心", "細膩"),
    ("告訴", "共伊講"),
    ("說", "講"),
    # 代詞、連接詞與語助詞
    ("東西", "物件"),
    ("地方", "所在"),
    ("這個", "這个"),
    ("那個", "彼个"),
    ("非常", "誠"),
    ("很", "真"),
    ("都", "攏"),
    ("也", "嘛"),
    ("還是", "抑是"),
    ("或是", "抑是"),
    ("或者", "抑是"),
    ("而且", "閣"),
    ("還有", "閣有"),
    ("跟", "佮"),
    ("和", "佮"),
    ("給您", "予恁"),
    ("給你", "予你"),
    ("給", "予"),
    ("您的", "恁的"),
    ("您", "恁"),
    ("在", "佇"),
    ("就", "就"),
    ("他", "伊"),
    ("她", "伊"),
]

_DIGIT_TW = "空一二三四五六七八九"
_DIGIT_ZH = "零一二三四五六七八九"


def _int_to_chinese(n: int) -> str:
    """將整數轉成自然口語中文數字（20000 -> 兩萬、528000 -> 五十二萬八千）"""
    if n == 0:
        return "零"
    units = [(100000000, "億"), (10000, "萬"), (1000, "千"), (100, "百"), (10, "十")]
    out = ""
    zero_pending = False
    for val, name in units:
        q, n = divmod(n, val)
        if q:
            if zero_pending and out:
                out += "零"
            prefix = _int_to_chinese(q) if q >= 10 else _DIGIT_ZH[q]
            if q == 2 and name in ("萬", "千", "百", "億"):
                prefix = "兩"
            if q == 1 and name == "十" and not out:
                prefix = ""
            out += prefix + name
            zero_pending = False
        elif out:
            zero_pending = True
    if n:
        if zero_pending and out:
            out += "零"
        out += _DIGIT_ZH[n]
    return out


def _normalize_numbers(text: str, is_taiwanese: bool = False) -> str:
    """電話逐碼唸、金額轉中文數字（台語將「元」轉為「箍」）"""
    digit_map = _DIGIT_TW if is_taiwanese else _DIGIT_ZH

    if is_taiwanese:
        # 台語將「500 元 / 五百元」口語化為「箍」
        text = re.sub(r"(\d|[零一二兩三四五六七八九十百千萬億])\s*元整?", r"\1箍", text)
        text = re.sub(r"\bNT\$\s*", "", text)
        text = re.sub(r"\bLINE\b", "賴", text, flags=re.IGNORECASE)
        text = re.sub(r"\bATM\b", "提款機", text, flags=re.IGNORECASE)
        text = re.sub(r"\bApp\b", "手機軟體", text, flags=re.IGNORECASE)
        text = re.sub(r"\bKYC\b", "資料審查", text, flags=re.IGNORECASE)

    def phone_repl(m: re.Match) -> str:
        raw_p = m.group(0)
        chunks = [re.sub(r"\D", "", c) for c in re.split(r"[-\s()（）]", raw_p)]
        chunks = [c for c in chunks if c]
        if not chunks:
            return raw_p
        return "，".join("".join(digit_map[int(d)] for d in c) for c in chunks)

    # 電話號碼：0800-024-365、(02)2745-8080、0988-168-999
    text = re.sub(r"[（(]?0\d{1,3}[)）]?[-\s]?\d{3,4}[-\s]?\d{3,4}", phone_repl, text)
    # 165 / 110 / 1999 專線逐字唸
    text = re.sub(
        r"\b(165|110|119|1999|1911|1910)\b",
        lambda m: "".join(digit_map[int(d)] for d in m.group(1)),
        text
    )

    # 時間 09:00 -> 九點、15:30 -> 三點半
    def time_repl(m: re.Match) -> str:
        hh, mm = int(m.group(1)), int(m.group(2))
        h_str = _int_to_chinese(hh) + "點"
        if mm == 0:
            return h_str
        if mm == 30:
            return h_str + "半"
        return h_str + _int_to_chinese(mm) + "分"

    text = re.sub(r"\b(\d{1,2}):(\d{2})\b", time_repl, text)

    # 一般數字與千分位金額
    def amount_repl(m: re.Match) -> str:
        raw = m.group(0).replace(",", "")
        try:
            return _int_to_chinese(int(raw))
        except ValueError:
            return m.group(0)

    text = re.sub(r"\d{1,3}(?:,\d{3})+|\d+", amount_repl, text)
    return text


def to_taiwanese_colloquial(text: str) -> str:
    """把國語腔講稿改寫成道地的台灣台語口語漢字（已是台語的詞彙不受影響）"""
    if not text:
        return text
    t = text.strip()
    placeholders = {}
    for i, term in enumerate(_PROTECTED_TERMS):
        if term in t:
            key = f"\u0000{i}\u0000"
            placeholders[key] = term
            t = t.replace(term, key)

    for src, dst in _REPLACE_RULES:
        if src != dst and src in t:
            t = t.replace(src, dst)

    for key, term in placeholders.items():
        t = t.replace(key, term)

    # 將金額「元」改為道地台語「箍」
    t = re.sub(r"(\d|[零一二兩三四五六七八九十百千萬億])\s*元整?", r"\1箍", t)
    # 清理重複贅字
    t = (
        t.replace("免免", "免")
        .replace("攏攏", "攏")
        .replace("嘛嘛", "嘛")
        .replace("閣閣", "閣")
        .replace("佇佇", "佇")
    )
    return t


# =========================================================
# 二、語音合成與磁碟快取
# =========================================================
def _cache_path(kind: str, text: str) -> str:
    h = hashlib.md5(f"v2|{kind}|{text}".encode("utf-8")).hexdigest()
    return os.path.join(TTS_CACHE_DIR, f"{kind}_{h}.mp3")


async def synthesize_mandarin(text: str) -> bytes:
    """Microsoft Neural 台灣華語溫柔女聲（zh-TW-HsiaoChenNeural）"""
    import edge_tts

    clean_text = _normalize_numbers(text.strip(), is_taiwanese=False)
    clean_text = re.sub(r"[「」『』【】《》〈〉]", "", clean_text)
    path = _cache_path("zh_neural", clean_text)
    if os.path.exists(path) and os.path.getsize(path) > 1000:
        with open(path, "rb") as f:
            return f.read()

    # 使用 -8% 自然放緩的親切語氣，前端可再依長輩選擇調整 playbackRate
    communicate = edge_tts.Communicate(clean_text, MANDARIN_VOICE, rate="-8%", pitch="-1Hz")
    chunks: List[bytes] = []
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            chunks.append(chunk["data"])
    audio = b"".join(chunks)
    if len(audio) > 1000:
        with open(path, "wb") as f:
            f.write(audio)
    return audio


# 意傳台羅標音常見多音字／專有名詞精準校正
_KIP_FIXES = [
    (r"\ba b[óo]\b", "a-má"),
    (r"\bA b[óo]\b", "A-má"),
    (r"\bpíng tsà-phiàn\b", "huán-tsà-phiàn"),
    (r"\bthîr-thiok\b", "thû-thiok"),
    (r"\btn̂g kenn\b", "Tiông-king"),
    (r"\btiàng hōo\b", "hōo-thâu"),
    (r"\bâng khong á\b", "âng-khing-á"),
    (r"\bsuat tiâu bé\b", "sàu tiâu-bé"),
    (r"\bLINE\b", "Lài"),
]


async def _han_to_kip(client: httpx.AsyncClient, han: str) -> str:
    resp = await client.post(ITHUAN_TAU_URL, data={"taibun": han}, timeout=25.0)
    resp.raise_for_status()
    kip = " ".join((k.get("KIP") or "").strip() for k in resp.json().get("kiatko", []))
    for pat, rep in _KIP_FIXES:
        kip = re.sub(pat, rep, kip)
    return kip.strip()


def _chunk_kip_sentences(kip_text: str, max_kip_len: int = 165) -> List[str]:
    """將 KIP 台羅字串依句號／驚嘆號／問號切分為不超過上限的段落，確保合成穩定且最少請求次數"""
    raw_parts = re.split(r"(?<=[.!?])\s*", kip_text)
    chunks: List[str] = []
    buf = ""
    for part in raw_parts:
        part = part.strip()
        if not part:
            continue
        if len(part) > max_kip_len:
            if buf:
                chunks.append(buf)
                buf = ""
            # 若單句過長，再依逗號細切
            sub_parts = re.split(r"(?<=,)\s*", part)
            sub_buf = ""
            for sp in sub_parts:
                sp = sp.strip()
                if not sp:
                    continue
                if len(sub_buf) + len(sp) + 1 <= max_kip_len:
                    sub_buf = f"{sub_buf} {sp}".strip() if sub_buf else sp
                else:
                    if sub_buf:
                        chunks.append(sub_buf)
                    sub_buf = sp
            if sub_buf:
                chunks.append(sub_buf)
        elif len(buf) + len(part) + 1 <= max_kip_len:
            buf = f"{buf} {part}".strip() if buf else part
        else:
            if buf:
                chunks.append(buf)
            buf = part
    if buf:
        chunks.append(buf)
    return chunks


def _is_ithuan_error_audio(content: bytes) -> bool:
    if not content or len(content) < 800:
        return True
    if len(content) == ITHUAN_ERROR_AUDIO_LEN:
        if hashlib.md5(content).hexdigest() == ITHUAN_ERROR_AUDIO_MD5:
            return True
    return False


async def _fetch_kip_audio(client: httpx.AsyncClient, kip_chunk: str) -> bytes:
    resp = await client.get(ITHUAN_TTS_URL, params={"taibun": kip_chunk}, timeout=45.0)
    resp.raise_for_status()
    if not _is_ithuan_error_audio(resp.content):
        return resp.content

    # 若單段因字數邊界觸發限制，自動依逗號對半拆開重試
    sub_clauses = [s.strip() for s in kip_chunk.split(",") if s.strip()]
    if len(sub_clauses) <= 1:
        raise RuntimeError("台語語音合成伺服器忙碌中")
    mid = max(1, len(sub_clauses) // 2)
    left_kip = ", ".join(sub_clauses[:mid]) + ","
    right_kip = ", ".join(sub_clauses[mid:])
    out_parts: List[bytes] = []
    for sub_k in (left_kip, right_kip):
        await asyncio.sleep(0.4)
        r_sub = await client.get(ITHUAN_TTS_URL, params={"taibun": sub_k}, timeout=45.0)
        r_sub.raise_for_status()
        if not _is_ithuan_error_audio(r_sub.content):
            out_parts.append(r_sub.content)
    if not out_parts:
        raise RuntimeError("台語語音合成伺服器忙碌中")
    return b"".join(out_parts)


async def synthesize_taiwanese(text: str) -> bytes:
    """正港台灣台語母語發音：道地台語漢字 ➔ 台羅 KIP 標音 ➔ 媠聲台語神經語音合成"""
    tw_han = _normalize_numbers(to_taiwanese_colloquial(text), is_taiwanese=True)
    tw_han = re.sub(r"[「」『』【】《》〈〉\"'（）()]", "，", tw_han)
    tw_han = re.sub(r"，+", "，", tw_han).strip("， ")

    path = _cache_path("tw_suisiann", tw_han)
    if os.path.exists(path) and os.path.getsize(path) > 1000:
        with open(path, "rb") as f:
            cached = f.read()
        if not _is_ithuan_error_audio(cached):
            return cached

    headers = {"User-Agent": "Mozilla/5.0 SilverFinanceTranslator/1.2"}
    async with httpx.AsyncClient(timeout=60.0, headers=headers) as client:
        # 1. 一次整段轉為台羅 KIP（僅需 1 次 API 呼叫，速度快且連讀變調最自然）
        full_kip = await _han_to_kip(client, tw_han)
        if not full_kip:
            raise RuntimeError("無法轉換台羅標音")

        # 2. 按安全長度分段合成 MP3 並串接
        kip_chunks = _chunk_kip_sentences(full_kip, max_kip_len=165)
        audio_parts: List[bytes] = []
        for idx, k_chunk in enumerate(kip_chunks):
            if idx > 0:
                await asyncio.sleep(0.35)
            part_bytes = await _fetch_kip_audio(client, k_chunk)
            audio_parts.append(part_bytes)

    audio = b"".join(audio_parts)
    if len(audio) < 1000:
        raise RuntimeError("台語語音合成服務暫時無回應")

    with open(path, "wb") as f:
        f.write(audio)
    return audio


async def synthesize_speech(text: str, lang: str = "mandarin") -> bytes:
    if lang == "taiwanese":
        return await synthesize_taiwanese(text)
    return await synthesize_mandarin(text)


async def prewarm_sample_tts_cache() -> None:
    """後端啟動時於背景預熱內建範例文件的國語與台語語音快取，點擊立即 0 秒秒播！"""
    from sample_generator import SAMPLE_DOCUMENTS

    await asyncio.sleep(1.5)
    for doc in SAMPLE_DOCUMENTS.values():
        m_text = doc.get("tts_mandarin") or ""
        t_text = doc.get("tts_taiwanese") or ""
        if m_text:
            try:
                await synthesize_mandarin(m_text)
            except Exception:
                pass
        if t_text:
            try:
                # 若尚未快取才呼叫外部合成，避免重啟時重複佔用配額
                await synthesize_taiwanese(t_text)
                await asyncio.sleep(2.5)
            except Exception:
                pass
