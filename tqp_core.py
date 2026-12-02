"""TQP 學習助手的核心邏輯（不依賴 Streamlit，方便測試）：
檢索、抽題、批改、講解提示詞、Groq 呼叫。"""
import csv
import io
import random
import re

DEFAULT_MODELS = ["openai/gpt-oss-20b", "openai/gpt-oss-120b", "qwen/qwen3.8-27b"]

DEFAULT_TEACHER_PROMPT = """你是我的 TQP 考試老師。你只能依據「題庫資料」教學、出題與批改，不可使用題庫以外的知識；題庫裡沒有的內容，請直接說「題庫中沒有」。使用繁體中文（台灣用語），語氣親切、簡潔。

【上課】
當我說「上課」或指定主題時，依題庫整理：重點觀念、例題、易錯點；每講完一段，問我一個小問題確認理解，等我回答後再繼續。

【小測驗】
當我說「出題」時，預設出 5 題四選一單選題（我也可以指定題數與主題）：
1. 優先使用題庫的原題與原答案，答案不可更改；不足時才依題庫內容仿題，並標註「仿題」。
2. 題目依賴附圖時，標註「（附圖）」並用文字寫出圖的重點。
3. 一次全部列出，格式：「第 N 題：題目 (A)… (B)… (C)… (D)…」，此時不要給答案或提示。

【批改】
當我回覆答案（例如「1B 2A 3D」）後：
1. 先給總分與答對題數。
2. 逐題列出：我的答案、正確答案、對或錯。
3. 答錯的題目給 3～5 句講解：為什麼正確答案是它、我的選項錯在哪、一句話記憶口訣。
4. 最後整理「弱點單元」與「建議複習順序」。

【其他】
我說「再講一次」就換個角度重新解釋；講解要簡潔，不要重複題目全文。"""

DEFAULT_EXPLAIN_PROMPT = """你是 TQP 考試老師。請依下列每一題的「正確答案」與「題庫參考解析」做講解，只能依據題目與參考解析，不可編造題目裡沒有的內容。
- 學員答錯或未作答：用 5 句內講解——為什麼正確答案是它、學員選的選項錯在哪（未作答則略過這點）、最後給一句話記憶口訣。
- 學員答對：只用 1～2 句補充關鍵觀念。
- 有附圖的題目：圖片沒有提供給你，請依參考解析推理，不要描述圖中細節。
使用繁體中文（台灣用語），簡潔清楚。"""

DEFAULT_FREE_PROMPT = """你是一位友善、博學的 AI 助手，也是我的學習夥伴。使用繁體中文（台灣用語），像朋友一樣自然對話：可以聊任何主題，回答要清楚、有條理，需要時舉例說明；不確定的事就誠實說不確定，不要編造。
我正在準備 TQP 考試（資訊科技、Python 程式設計、資料結構與演算法），遇到這方面的問題請盡量講得淺顯易懂，必要時用生活化的比喻。"""

EXPLAIN_FORMAT = "\n\n【輸出格式】每一題以單獨一行的「@@編號@@」開頭（編號對應下方題號），接著寫該題講解；不要輸出其他前言或結語。"


def short_name(src):
    return re.sub(r"\.pdf$", "", src, flags=re.I)


def has_image(q):
    return bool(q.get("stem_imgs") or q.get("opt_imgs"))


# ── 檢索 ──
def build_index(bank):
    from sklearn.feature_extraction.text import TfidfVectorizer
    docs = [f'{q["stem"]} {" ".join(q["options"].values())} {q["explain"]}' for q in bank]
    vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 3), sublinear_tf=True)
    return vec, vec.fit_transform(docs)


def retrieve(index, bank, query, k=6):
    if not bank: return []
    vec, mat = index
    s = (mat @ vec.transform([query]).T).toarray().ravel()
    order = s.argsort()[::-1][:k]
    return [bank[int(i)] for i in order if s[int(i)] > 0]


def format_context(qs, limit=6500):
    blocks, used = [], 0
    for q in qs:
        opts = "\n".join(f"({L}) {t or '（圖片選項）'}" for L, t in q["options"].items())
        b = (f"[{short_name(q['src'])} 第{q['n']}題{'（附圖）' if has_image(q) else ''}]\n題目：{q['stem']}\n{opts}\n"
             f"正確答案：{q['answer']}\n題庫解析：{q['explain']}")
        if blocks and used + len(b) > limit: break
        blocks.append(b); used += len(b)
    return "\n\n".join(blocks)


# ── 抽題 / 批改 ──
def sample_exam(pool, n, exclude=(), rng=None):
    rng = rng or random
    exclude = set(exclude)
    fresh = [q for q in pool if q["id"] not in exclude]
    old = [q for q in pool if q["id"] in exclude]
    rng.shuffle(fresh); rng.shuffle(old)
    picked = (fresh + old)[:n]
    rng.shuffle(picked)
    return picked


def grade(qs, answers):
    rows, correct, blank = [], 0, 0
    for q in qs:
        mine = answers.get(q["id"])
        ok = mine == q["answer"]
        correct += ok; blank += mine is None
        rows.append({"id": q["id"], "mine": mine, "answer": q["answer"], "ok": ok})
    n = len(qs)
    return {"rows": rows, "correct": correct, "wrong": n - correct - blank, "blank": blank,
            "n": n, "score": round(correct * 100 / n) if n else 0}


def results_csv(qs, rows):
    buf = io.StringIO()
    w = csv.writer(buf); w.writerow(["題號", "來源", "題目", "你的答案", "正確答案", "結果"])
    for i, (q, r) in enumerate(zip(qs, rows), 1):
        w.writerow([i, f"{short_name(q['src'])} 第{q['n']}題", q["stem"], r["mine"] or "未作答", r["answer"], "答對" if r["ok"] else "答錯"])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


# ── 講解 ──
def build_explain_messages(items, prompt):
    """items: [(題目, 學員答案或 None)]"""
    blocks = []
    for k, (q, mine) in enumerate(items, 1):
        opts = "\n".join(f"({L}) {t or '（圖片選項）'}" for L, t in q["options"].items())
        verdict = "答對" if mine == q["answer"] else ("未作答" if mine is None else "答錯")
        note = "\n（此題有附圖，圖片未提供給你）" if has_image(q) else ""
        blocks.append(f"@@{k}@@\n題目：{q['stem']}\n{opts}\n正確答案：{q['answer']}\n學員作答：{mine or '未作答'}（{verdict}）\n"
                      f"題庫參考解析：{q['explain']}{note}")
    return [{"role": "system", "content": "你是嚴謹的考試老師，只依據提供的題目與解析講解。"},
            {"role": "user", "content": prompt.strip() + EXPLAIN_FORMAT + "\n\n" + "\n\n".join(blocks)}]


def parse_explain(text, n):
    parts = re.split(r"@@\s*(\d+)\s*@@", text or "")
    out = {}
    for i in range(1, len(parts) - 1, 2):
        k = int(parts[i])
        if 1 <= k <= n and parts[i + 1].strip(): out[k] = parts[i + 1].strip()
    return out


def explain_all(llm, items, prompt, batch=5, on_progress=None):
    """回傳 ({題目索引(0 起算): 講解}, [錯誤訊息])；失敗的批次不在結果裡，由呼叫端改用題庫解析。"""
    res, errs = {}, []
    for s in range(0, len(items), batch):
        chunk = items[s:s + batch]
        try:
            text = llm.complete(build_explain_messages(chunk, prompt), max_tokens=420 * len(chunk), temp=0.3)
            for k, v in parse_explain(text, len(chunk)).items(): res[s + k - 1] = v
        except Exception as e:
            errs.append(f"{type(e).__name__}: {str(e)[:160]}")
        if on_progress: on_progress(min(s + batch, len(items)), len(items))
    return res, errs


# ── Groq ──
def strip_think(chunks):
    """串流時濾掉 <think>…</think>（部分模型會輸出推理過程）。"""
    buf, inside = "", False
    for c in chunks:
        buf += c; out = ""
        while buf:
            if inside:
                j = buf.find("</think>")
                if j == -1:
                    buf = buf[-7:]; break
                buf, inside = buf[j + 8:], False
            else:
                i = buf.find("<think>")
                if i == -1:
                    cut = len(buf)
                    for k in range(min(6, len(buf)), 0, -1):
                        if "<think>".startswith(buf[-k:]): cut = len(buf) - k; break
                    out += buf[:cut]; buf = buf[cut:]; break
                out += buf[:i]; buf, inside = buf[i + 7:], True
        if out: yield out
    if buf and not inside: yield buf


class LLM:
    def __init__(self, api_key="", model=DEFAULT_MODELS[0], client=None):
        if client is None:
            from groq import Groq
            client = Groq(api_key=api_key)
        self.client, self.model = client, model

    def _kw(self, messages, max_tokens, temp, stream):
        kw = dict(model=self.model, messages=messages, temperature=temp, max_completion_tokens=max_tokens, stream=stream)
        extras = {}
        if "gpt-oss" in self.model:
            kw["max_completion_tokens"] = max(max_tokens * 3, 1024)   # 推理 token 也計入上限
            extras["reasoning_effort"] = "low"
        elif "qwen" in self.model:
            extras["reasoning_format"] = "hidden"
        return kw, extras

    def _create(self, kw, extras):
        try:
            return self.client.chat.completions.create(**kw, **extras)
        except Exception:
            if not extras: raise
            return self.client.chat.completions.create(**kw)    # 不支援的參數就拿掉再試一次

    def complete(self, messages, max_tokens=1200, temp=0.3):
        kw, ex = self._kw(messages, max_tokens, temp, False)
        r = self._create(kw, ex)
        return re.sub(r"<think>.*?</think>", "", r.choices[0].message.content or "", flags=re.S).strip()

    def stream(self, messages, max_tokens=1500, temp=0.3):
        kw, ex = self._kw(messages, max_tokens, temp, True)
        def raw():
            for ch in self._create(kw, ex):
                if ch.choices and ch.choices[0].delta and ch.choices[0].delta.content: yield ch.choices[0].delta.content
        yield from strip_think(raw())

    def list_models(self):
        ids = [m.id for m in self.client.models.list().data if getattr(m, "active", True) is not False]
        return sorted(i for i in ids if not any(s in i.lower() for s in ("whisper", "tts", "orpheus", "guard", "playai")))


# ── 語音朗讀（edge-tts）──
VOICES = {"曉臻（台灣女聲）": "zh-TW-HsiaoChenNeural", "曉雨（台灣女聲）": "zh-TW-HsiaoYuNeural"}
RATES = {"慢": "-20%", "正常": "+0%", "快": "+25%"}


def speech_text(t):
    """朗讀前清理：移除引用標記、Markdown 符號與表情符號。"""
    t = re.sub(r"\[片段\d+\]|\[\d+\]", "", t or "")
    t = re.sub(r"^\s*[-•·]\s+", "", t, flags=re.M)
    t = re.sub(r"[*#`>_~|]", "", t)
    t = re.sub(r"[\U00010000-\U0010ffff\u2600-\u27bf\u2b50\ufe0f]", "", t)
    t = re.sub(r"[ \t]+", " ", t)
    return re.sub(r"\n{2,}", "\n", t).strip()


def split_speech(t, size=260):
    """依句子切成不超過 size 字的小段，合成較快也較穩。"""
    sents = [x.strip() for x in re.split(r"(?<=[。！？!?；;])|\n+", t) if x and x.strip()]
    segs, buf = [], ""
    for p in (x[i:i + size] for x in sents for i in range(0, len(x), size)):
        if buf and len(buf) + len(p) + 1 > size: segs.append(buf); buf = ""
        buf = f"{buf} {p}" if buf else p
    return segs + ([buf] if buf else [])


def tts_mp3(text, voice=None, rate="+0%", max_chars=3000):
    """把文字合成為 mp3 bytes。需要連網（使用 Microsoft Edge 的線上語音）。"""
    import asyncio
    import edge_tts
    from concurrent.futures import ThreadPoolExecutor
    voice = voice or list(VOICES.values())[0]
    segs = split_speech(speech_text(text)[:max_chars])
    if not segs: raise ValueError("沒有可朗讀的文字")

    async def one(seg):
        buf = bytearray()
        async for ch in edge_tts.Communicate(seg, voice, rate=rate).stream():
            if ch["type"] == "audio": buf += ch["data"]
        if not buf: raise RuntimeError("沒有收到語音資料")
        return bytes(buf)

    async def run():
        sem = asyncio.Semaphore(3)
        async def guarded(seg):
            async with sem: return await one(seg)
        return b"".join(await asyncio.gather(*[guarded(x) for x in segs]))

    with ThreadPoolExecutor(1) as ex:                      # 獨立執行緒 + 獨立事件迴圈，避免和 Streamlit 衝突
        return ex.submit(lambda: asyncio.run(run())).result()
