# ═══ TQP 考古題模擬考 + AI 老師 ═══  Streamlit 版
# 流程：上傳考古題 PDF → 自動拆題（含附圖）→ 模擬考 20 題 → 交卷批改 → AI 逐題講解；另有 AI 上課 / 問答分頁
import io
import random
import re
import uuid

import streamlit as st
from PIL import Image

import tqp_core as C
from tqp_parser import parse_pdf

st.set_page_config(page_title="TQP 考古題學習", page_icon="📘", layout="centered")
st.markdown("""
<style>
.badge{display:inline-block;padding:2px 12px;border-radius:999px;font-size:.85rem;font-weight:600;margin:0 6px}
.badge.ok{background:#dbeafe;color:#1d4ed8}
.badge.no{background:#e5e7eb;color:#111827}
.src{color:#6b7280;font-size:.8rem}
</style>
""", unsafe_allow_html=True)

ss = st.session_state
for k, v in {"exam": None, "used": set(), "chat": [], "models": C.DEFAULT_MODELS, "last_wrong": [], "pending": None,
             "teacher_prompt": C.DEFAULT_TEACHER_PROMPT, "explain_prompt": C.DEFAULT_EXPLAIN_PROMPT,
             "free_prompt": C.DEFAULT_FREE_PROMPT, "free_chat": []}.items():
    ss.setdefault(k, v)


def esc(t):
    """避免題目裡的 * _ $ 等符號被當成 Markdown / LaTeX。"""
    return re.sub(r"([\\`*_~#$<>\[\]|])", r"\\\1", t or "")


def img(data, cap=None, maxw=640):
    w = Image.open(io.BytesIO(data)).size[0]
    st.image(data, caption=cap, width=min(w, maxw))


@st.cache_resource(show_spinner="拆題中…（每份約需幾秒）", max_entries=8)
def load_pdf(name, data):
    return parse_pdf(data, name)


@st.cache_data(show_spinner=False, max_entries=60)
def tts_cached(text, voice, rate):
    return C.tts_mp3(text, voice, rate)


def speak_button(text, key):
    """「🔊 朗讀」按鈕：按下後合成語音並顯示播放器（同一時間只保留一個）。"""
    clicked = st.button("🔊 朗讀", key=f"spk_{key}")
    if clicked: ss.tts_key = key
    if ss.get("tts_key") == key:
        try:
            with st.spinner("語音生成中…"):
                audio = tts_cached(text, C.VOICES[voice_name], C.RATES[rate_name])
            try: st.audio(audio, format="audio/mp3", autoplay=clicked)
            except TypeError: st.audio(audio, format="audio/mp3")
        except Exception as e:
            st.caption(f"朗讀失敗：{type(e).__name__}（需要連網；若持續失敗，可能是雲端主機被語音服務拒絕）")


def secret_key():
    try: return st.secrets.get("GROQ_API_KEY", "")
    except Exception: return ""


# ───────── 側邊欄 ─────────
sb = st.sidebar
sb.title("📘 TQP 考古題學習")
files = sb.file_uploader("上傳考古題 PDF（可多份）", type="pdf", accept_multiple_files=True)
bank, warns = [], []
for f in files or []:
    qs, w = load_pdf(f.name, f.getvalue())
    bank += qs; warns += w
if bank:
    sb.caption(f"已載入 {len(files)} 份，共 {len(bank)} 題；其中 {sum(C.has_image(q) for q in bank)} 題含附圖")
if warns:
    with sb.expander(f"⚠ 拆題警告（{len(warns)}）"): st.write("\n".join(warns))

sb.divider()
key = sb.text_input("Groq API Key", type="password", value=secret_key(), help="可改放在 Streamlit 的 Secrets（GROQ_API_KEY），就不用每次輸入")
if sb.button("驗證並載入模型清單", disabled=not key):
    try:
        ss.models = C.LLM(key).list_models() or C.DEFAULT_MODELS
        sb.caption(f"✓ Key 有效 · {len(ss.models)} 個模型")
    except Exception as e:
        sb.caption(f"✗ 驗證失敗：{type(e).__name__}")
model = sb.selectbox("模型", ss.models)
explain_src = sb.radio("考後講解來源", ["AI 講解", "題庫內建解析（不耗 token）"], help="AI 額度用完時，可改用題庫內建解析")
llm = C.LLM(key, model) if key else None

sb.divider()
voice_name = sb.selectbox("🔊 朗讀聲音", list(C.VOICES))
rate_name = sb.selectbox("朗讀語速", list(C.RATES), index=1)
sb.caption("朗讀需要連網；按講解 / 回覆旁邊的「🔊 朗讀」播放。")

with sb.expander("📝 老師 Prompt（可修改、可下載）"):
    st.text_area("聊天老師 Prompt", key="teacher_prompt", height=260)
    st.text_area("考後講解 Prompt", key="explain_prompt", height=180)
    st.text_area("自由聊天 Prompt", key="free_prompt", height=140)
    st.download_button("下載三份 Prompt", f"【聊天老師 Prompt】\n{ss.teacher_prompt}\n\n【考後講解 Prompt】\n{ss.explain_prompt}\n\n【自由聊天 Prompt】\n{ss.free_prompt}",
                       file_name="TQP_prompts.txt")
    if st.button("還原預設 Prompt"):
        ss.teacher_prompt, ss.explain_prompt, ss.free_prompt = C.DEFAULT_TEACHER_PROMPT, C.DEFAULT_EXPLAIN_PROMPT, C.DEFAULT_FREE_PROMPT
        st.rerun()

st.title("TQP 考古題")
NEED_BANK = "請先在左側上傳考古題 PDF（每天上傳一次即可，題庫不會永久保存）。自由聊天分頁不需要上傳。"
by_id = {q["id"]: q for q in bank}
tab_exam, tab_chat, tab_free = st.tabs(["📝 模擬考", "💬 AI 上課 / 問答", "🗣 自由聊天"])


# ───────── 題目顯示 ─────────
def show_body(q):
    st.markdown(esc(q["stem"]))
    for d in q["stem_imgs"]: img(d)
    letters = list(q["options"])
    if q["opt_imgs"]:
        for c, L in zip(st.columns(len(letters)), letters):
            with c:
                if L in q["opt_imgs"]: img(q["opt_imgs"][L], cap=L, maxw=200)
    return letters


def ask_question(q, i, key):
    st.markdown(f"**第 {i} 題**")
    letters = show_body(q)
    st.radio(f"第 {i} 題作答", letters, index=None, key=key, label_visibility="collapsed",
             format_func=lambda L: f"{L}. {esc(q['options'][L])}" if q["options"][L] else L)


def show_result(q, i, r, explain):
    with st.container(border=True):
        label = "答對" if r["ok"] else ("未作答" if r["mine"] is None else "答錯")
        st.markdown(f"**第 {i} 題**<span class='badge {'ok' if r['ok'] else 'no'}'>{label}</span>"
                    f"<span class='src'>{C.short_name(q['src'])} 第{q['n']}題</span>", unsafe_allow_html=True)
        letters = show_body(q)
        lines = []
        for L in letters:
            tag = "　✔ 正確答案" if L == q["answer"] else ("　✘ 你的選擇" if L == r["mine"] else "")
            bold = "**" if L == q["answer"] else ""
            lines.append(f"- {bold}{L}. {esc(q['options'][L]) or '（圖片選項）'}{tag}{bold}")
        st.markdown("\n".join(lines))
        st.markdown(f"你的答案：**{r['mine'] or '未作答'}**　正確答案：**{q['answer']}**")
        st.caption("講解")
        st.markdown(explain)
        speak_button(explain, f"ex_{q['id']}")


# ───────── 模擬考 ─────────
def start_exam(qs):
    ss.exam = {"uid": uuid.uuid4().hex[:8], "ids": [q["id"] for q in qs], "done": False}
    ss.used |= {q["id"] for q in qs}
    st.rerun()


def make_explanations(qs, answers):
    items = [(q, answers[q["id"]]) for q in qs]
    res, errs, note = {}, [], ""
    if explain_src == "AI 講解" and llm:
        bar = st.progress(0.0, text="AI 正在逐題講解…")
        res, errs = C.explain_all(llm, items, ss.explain_prompt,
                                  on_progress=lambda a, b: bar.progress(a / b, text=f"AI 正在逐題講解… {a}/{b}"))
        bar.empty()
    elif explain_src == "AI 講解":
        note = "尚未設定 Groq API Key，以下改用題庫內建解析。"
    return {qs[i]["id"]: t for i, t in res.items()}, errs, note


with tab_exam:
    ex = ss.exam
    if ex and any(i not in by_id for i in ex["ids"]):
        ss.exam = ex = None          # 題庫更換了，舊考卷作廢

    if not bank:
        st.info(NEED_BANK)
    elif not ex:
        all_src = sorted({q["src"] for q in bank})
        scope = st.multiselect("考試範圍", all_src, default=all_src, format_func=C.short_name)
        pool = [q for q in bank if q["src"] in scope]
        n = st.slider("題數", 5, 40, 20)
        avoid = st.checkbox("優先出還沒考過的題目", True)
        c1, c2 = st.columns(2)
        if c1.button("開始模擬考", type="primary", disabled=not pool, use_container_width=True):
            start_exam(C.sample_exam(pool, min(n, len(pool)), ss.used if avoid else ()))
        wrong_pool = [by_id[i] for i in ss.last_wrong if i in by_id]
        if wrong_pool and c2.button(f"只考上次答錯的 {len(wrong_pool)} 題", use_container_width=True):
            start_exam(C.sample_exam(wrong_pool, len(wrong_pool)))
        if len(pool) < n: st.caption(f"所選範圍只有 {len(pool)} 題，將全部出題。")

    elif not ex["done"]:
        qs = [by_id[i] for i in ex["ids"]]
        st.caption(f"共 {len(qs)} 題，作答完畢後按最下方「交卷」。未作答的題目以答錯計算。")
        with st.form(f"exam_{ex['uid']}"):
            for i, q in enumerate(qs, 1):
                ask_question(q, i, f"a_{ex['uid']}_{q['id']}")
                st.divider()
            submitted = st.form_submit_button("交卷", type="primary")
        if submitted:
            ex["answers"] = {q["id"]: ss.get(f"a_{ex['uid']}_{q['id']}") for q in qs}
            ex["done"] = True
            st.rerun()
        if st.button("放棄這次考試"):
            ss.exam = None
            st.rerun()

    else:
        qs = [by_id[i] for i in ex["ids"]]
        g = C.grade(qs, ex["answers"])
        if "explain" not in ex:
            ex["explain"], ex["errs"], ex["note"] = make_explanations(qs, ex["answers"])
            ss.last_wrong = [r["id"] for r in g["rows"] if not r["ok"]]
        c = st.columns(4)
        c[0].metric("分數", g["score"]); c[1].metric("答對", f"{g['correct']}/{g['n']}")
        c[2].metric("答錯", g["wrong"]); c[3].metric("未作答", g["blank"])
        if ex.get("note"): st.caption(ex["note"])
        if ex.get("errs"):
            st.caption("部分講解生成失敗，已改用題庫解析：" + "；".join(sorted(set(ex["errs"]))[:2]))
        only_wrong = st.checkbox("只看答錯 / 未作答的題目", value=False)
        for i, (q, r) in enumerate(zip(qs, g["rows"]), 1):
            if only_wrong and r["ok"]: continue
            show_result(q, i, r, ex["explain"].get(q["id"]) or esc(q["explain"]) + "（題庫解析）")
        st.download_button("下載成績（CSV）", C.results_csv(qs, g["rows"]), file_name="TQP_成績.csv", mime="text/csv")
        if st.button("再考一次", type="primary"):
            ss.exam = None
            st.rerun()


# ───────── AI 上課 / 問答 ─────────
def retrieval_index():
    key_ = tuple(q["id"] for q in bank)
    if ss.get("idx_key") != key_:
        ss.idx, ss.idx_key = C.build_index(bank), key_
    return ss.idx


with tab_chat:
    if not bank:
        st.info(NEED_BANK)
    else:
        st.caption("老師只根據你上傳的題庫回答；你可以直接說「上課」「出題」，作答時回「1B 2A 3D」。")
        b1, b2, b3 = st.columns(3)
        if b1.button("📖 開始上課", use_container_width=True):
            ss.pending = "請開始上課：先簡短列出題庫涵蓋的單元，再從第一個單元開始講解。"
        if b2.button("📝 出 5 題小測驗", use_container_width=True):
            ss.pending = "出題：請出 5 題小測驗。"
        if ss.last_wrong and b3.button("🔎 講解我考錯的題", use_container_width=True):
            items = [by_id[i] for i in ss.last_wrong if i in by_id][:5]
            ss.pending = "請依題庫逐題講解我剛考錯的題目：\n" + "\n".join(f"- {C.short_name(q['src'])} 第{q['n']}題：{q['stem'][:60]}" for q in items)

        for idx, m in enumerate(ss.chat):
            with st.chat_message(m["role"], avatar="👨‍🏫" if m["role"] == "assistant" else "🧑‍🎓"):
                st.markdown(m["content"])
                if m["role"] == "assistant": speak_button(m["content"], f"chat_{idx}")
                refs = [by_id[i] for i in m.get("refs", []) if i in by_id and C.has_image(by_id[i])]
                if refs:
                    with st.expander(f"相關題目附圖（{len(refs)}）"):
                        for q in refs:
                            st.caption(f"{C.short_name(q['src'])} 第{q['n']}題")
                            show_body(q)

        text = st.chat_input("向老師提問、回答小測驗…", key="teacher_in") or ss.pop("pending", None)
        if text:
            with st.chat_message("user", avatar="🧑‍🎓"): st.markdown(text)
            if not llm:
                st.info("請先在左側輸入 Groq API Key。")
            else:
                refs = C.retrieve(retrieval_index(), bank, text, 6)
                if re.search(r"出.{0,3}題|測驗|考我|小考|上課|開始", text):       # 沒有明確主題時，補幾題隨機題當素材
                    refs += random.sample(bank, min(4, len(bank)))
                seen = {q["id"] for q in refs}
                for m in ss.chat[-4:]:                                            # 帶入前兩輪用過的題目，批改時才有答案可對
                    for i in m.get("refs", []):
                        if i in by_id and i not in seen: refs.append(by_id[i]); seen.add(i)
                refs = refs[:10]
                system = ss.teacher_prompt + "\n\n【題庫資料】（以下為本次可用的題庫內容，僅能依此作答）\n" + C.format_context(refs)
                msgs = [{"role": "system", "content": system}] + [{"role": m["role"], "content": m["content"]} for m in ss.chat[-10:]]
                msgs.append({"role": "user", "content": text})
                with st.chat_message("assistant", avatar="👨‍🏫"):
                    try:
                        reply = st.write_stream(llm.stream(msgs, max_tokens=1500))
                    except Exception as e:
                        reply = None
                        st.error(f"AI 回覆失敗：{type(e).__name__}: {str(e)[:200]}")
                if reply:
                    ss.chat += [{"role": "user", "content": text},
                                {"role": "assistant", "content": reply, "refs": [q["id"] for q in refs]}]
                    st.rerun()        # 重新整理畫面，讓新回覆也出現「🔊 朗讀」按鈕
        if ss.chat and st.button("清除對話"):
            ss.chat = []
            st.rerun()


# ───────── 自由聊天 ─────────
with tab_free:
    st.caption("不限題庫的自由聊天：可以問任何問題，像一般的 AI 對話。")
    use_bank = st.checkbox("回答時參考我上傳的題庫（有上傳才有效）", value=False, disabled=not bank)
    for idx, m in enumerate(ss.free_chat):
        with st.chat_message(m["role"], avatar="👨‍🏫" if m["role"] == "assistant" else "🧑‍🎓"):
            st.markdown(m["content"])
            if m["role"] == "assistant": speak_button(m["content"], f"free_{idx}")

    ftext = st.chat_input("想聊什麼都可以…", key="free_in")
    if ftext:
        with st.chat_message("user", avatar="🧑‍🎓"): st.markdown(ftext)
        if not llm:
            st.info("請先在左側輸入 Groq API Key。")
        else:
            system = ss.free_prompt
            if use_bank and bank:
                hits = C.retrieve(retrieval_index(), bank, ftext, 4)
                if hits:
                    system += "\n\n【可參考的題庫資料】（與問題有關時可引用，不相關就忽略，也不必受限於此）\n" + C.format_context(hits, 4000)
            msgs = [{"role": "system", "content": system}] + [{"role": m["role"], "content": m["content"]} for m in ss.free_chat[-14:]]
            msgs.append({"role": "user", "content": ftext})
            with st.chat_message("assistant", avatar="👨‍🏫"):
                try:
                    reply = st.write_stream(llm.stream(msgs, max_tokens=1500))
                except Exception as e:
                    reply = None
                    st.error(f"AI 回覆失敗：{type(e).__name__}: {str(e)[:200]}")
            if reply:
                ss.free_chat += [{"role": "user", "content": ftext}, {"role": "assistant", "content": reply}]
                st.rerun()
    if ss.free_chat and st.button("清除自由聊天", key="clear_free"):
        ss.free_chat = []
        st.rerun()
