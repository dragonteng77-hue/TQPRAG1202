"""TQP 考古題 PDF 拆題器：把整份 PDF 拆成一題一題（題幹、選項、答案、解析、附圖）。
不呼叫任何 AI；答案與解析直接取自 PDF 本身。"""
import io
import re

import pdfplumber

ANS_RE = re.compile(r"正確解答為\s*[：:]\s*([A-D])\s*TNO\s*[：:]\s*(\S+)")
OPT_RE = re.compile(r"^([A-D])(?:\s+(.*))?$")
EXPL_RE = re.compile(r"^題目解析\s*[：:]\s*(.*)$")
LETTERS = "ABCD"


def _clean(t):
    t = re.sub(r"<\s*span.*", "", t)          # PDF 裡偶爾夾帶的網頁殘留標籤
    return re.sub(r"\s+", " ", t).strip()


def _join(lines):
    """中英文混排時不插入多餘空白，其餘用空格連接。"""
    out = ""
    for l in lines:
        if not l: continue
        if out and re.search(r"[A-Za-z0-9,.)\]]$", out) and re.match(r"^[A-Za-z0-9(\[]", l): out += " "
        out += l
    return out.strip()


def parse_pdf(src, name="", dpi=110):
    """src: 檔案路徑或 bytes。回傳 (題目清單, 警告清單)。
    每題：{id, src, n, tno, stem, options{A..D}, answer, explain, stem_imgs[png bytes], opt_imgs{A: png}, page}"""
    data = src if isinstance(src, (bytes, bytearray)) else None
    pdf = pdfplumber.open(io.BytesIO(data) if data is not None else src)
    items, warns = [], []
    try:
        for pi, page in enumerate(pdf.pages):
            for l in page.extract_text_lines():
                items.append(("t", pi, l["top"], l["x0"], l["text"].strip(), None))
            for im in page.images:
                bb = (max(0, im["x0"]), max(0, im["top"]), min(page.width, im["x1"]), min(page.height, im["bottom"]))
                if bb[2] - bb[0] >= 8 and bb[3] - bb[1] >= 8:
                    items.append(("i", pi, bb[1], bb[0], "", bb))
        items.sort(key=lambda x: (x[1], x[2], 0 if x[0] == "t" else 1))

        qs, cur, expect = [], None, 1
        for kind, pi, top, x0, text, bb in items:
            if kind == "t" and text.isdigit() and 270 <= x0 <= 320 and int(text) == expect:
                cur = {"n": expect, "page": pi, "state": "stem", "stem": [], "opts": {}, "last": None,
                       "answer": None, "tno": "", "expl": [], "imgs": [], "optlines": {}}
                qs.append(cur); expect += 1
                continue
            if cur is None: continue
            if kind == "i":
                cur["imgs"].append((pi, bb)); continue
            if not text: continue
            st = cur["state"]
            m = ANS_RE.search(text)
            if m and st in ("stem", "opts"):
                cur["answer"], cur["tno"], cur["state"] = m.group(1), m.group(2), "after"; continue
            if st in ("stem", "opts"):
                om = OPT_RE.match(text)
                nxt = LETTERS[len(cur["opts"])] if len(cur["opts"]) < 4 else None
                if om and om.group(1) == nxt:
                    cur["opts"][nxt] = [om.group(2) or ""]; cur["last"] = nxt; cur["state"] = "opts"
                    cur["optlines"][nxt] = (pi, top); continue
                if st == "opts": cur["opts"][cur["last"]].append(text)
                else: cur["stem"].append(text)
                continue
            em = EXPL_RE.match(text)
            if st == "after" and em:
                cur["state"] = "expl"
                if em.group(1): cur["expl"].append(em.group(1))
                continue
            if st in ("after", "expl"):
                cur["state"] = "expl"; cur["expl"].append(text)

        # ── 附圖歸屬：緊貼在「只有字母的選項」上方 → 選項圖；其餘 → 題幹圖 ──
        renders = {}

        def render(pi, bb):
            if pi not in renders: renders[pi] = pdf.pages[pi].to_image(resolution=dpi).original
            s = dpi / 72.0
            return renders[pi].crop(tuple(int(v * s) for v in bb))

        def png(im):
            buf = io.BytesIO(); im.convert("RGB").save(buf, "PNG", optimize=True); return buf.getvalue()

        out = []
        for q in qs:
            opts = {k: _clean(_join(v)) for k, v in q["opts"].items()}
            stem_imgs, opt_imgs, used = [], {}, set()
            for pi, bb in q["imgs"]:
                owner, best = None, 1e9
                for k, (lp, lt) in q["optlines"].items():   # 字母標籤緊貼在圖的下緣（可能略微重疊）
                    d = lt - bb[3]
                    if lp == pi and not opts.get(k) and k not in used and -30 <= d <= 30 and abs(d) < best: owner, best = k, abs(d)
                if owner: used.add(owner)
                im = png(render(pi, bb))
                if owner: opt_imgs[owner] = im
                else: stem_imgs.append(im)
            rec = {"id": f"{name}#{q['n']}", "src": name, "n": q["n"], "tno": q["tno"], "stem": _clean(_join(q["stem"])),
                   "options": opts, "answer": q["answer"], "explain": _clean(_join(q["expl"])),
                   "stem_imgs": stem_imgs, "opt_imgs": opt_imgs, "page": q["page"] + 1}
            problems = []
            if not rec["answer"]: problems.append("找不到正確解答")
            if len(opts) != 4: problems.append(f"選項只有 {len(opts)} 個")
            if any(not opts.get(k) and k not in opt_imgs for k in opts): problems.append("有選項沒有文字也沒有圖")
            if rec["answer"] and rec["answer"] not in opts: problems.append("答案不在選項中")
            if problems: warns.append(f"{name} 第 {q['n']} 題：" + "、".join(problems))
            out.append(rec)
        return out, warns
    finally:
        pdf.close()
