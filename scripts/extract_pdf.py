#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""论文 PDF → 按页、按阅读顺序的段落块 + 章节大纲（供结构化笔记使用）。

用法:
  python3 extract_pdf.py PAPER.pdf --work /app/work [--case /input/case.json] [--partial-result /app/output]

输出（写入 --work 目录）:
  pages.jsonl           每行一页: {page, layout, blocks:[{id, text, flags:[heading|header_footer|caption]}]}
  outline.json          检测到的章节标题（含页码、层级、推测角色）
  paper.md              带页码与段落编号（P页_序）的可读全文
  extract_summary.json  统计与异常，供后续脚本和人工复核

解析后端按顺序尝试: PyMuPDF(fitz) → pypdf/PyPDF2 → pdfplumber → pdftotext 命令行。
只有 PyMuPDF 能拿到字号与版面，可做双栏排序和样式级标题识别；其余后端只靠正则。

退出码: 0 成功 | 2 没有可用解析后端 | 3 文件打不开或已加密
"""
import argparse
import importlib
import json
import os
import re
import shutil
import subprocess
import sys
import unicodedata
import warnings
from collections import Counter
from datetime import datetime, timezone

warnings.filterwarnings("ignore")   # 部分 PyMuPDF 版本对 import fitz 打印废弃警告

CJK_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf]")
NUM_HEAD = re.compile(r"^\s*(\d+(?:\.\d+)*)\.?\s+(?=[A-Z\u4e00-\u9fff“《（(])", re.S)
NUM_HEAD_LOOSE = re.compile(r"^\s*(\d+\.\d+(?:\.\d+)*)\.?\s+(?=[A-Za-z])")
CN_HEAD = re.compile(
    r"^\s*((?:[一二三四五六七八九十]+、)|(?:第[一二三四五六七八九十]+[章节部分])|"
    r"(?:[（(][一二三四五六七八九十]+[)）]))\s*(\S.*)$", re.S)
CAPTION = re.compile(r"^\s*(Supplementa[l]?|Table|Fig(ure)?\.?|图|表|Algorithm|Scheme|Box)\s*S?\d", re.I)
END_PUNCT = re.compile(r"[.,;:，。；、]$")
KEYWORD_HEAD = re.compile(
    r"(abstract|a\.?\s?k\.?\s?a\.?|keywords?|index terms|highlights|general terms|摘要|关键词|目录|contents|"
    r"references|bibliography|acknowledg(e)?ments?|appendix|supplementary(?:\s+materials?)?)", re.I)
WS_RE = re.compile(r"[\s\u200b\u2060\ufeff\-‐‑‒–—―\u00ad]+")
DIGIT_RE = re.compile(r"\d")

ROLE_PATTERNS = [
    ("abstract", r"abstract|摘要"),
    ("references", r"reference|bibliograph|参考文献|literature cited|acknowledg"),
    ("introduction", r"introduction|related work|background|motivation|引言|绪论|背景|相关工作"),
    ("conclusion", r"conclusion|concluding|summary|limitations?|结论|总结|结语|不足与展望"),
    ("discussion", r"discussion|讨论"),
    ("results", r"result|experiment|evaluation|finding|analysis|performance|ablation|why self|"
                r"结果|实验|评估|分析|消融"),
    ("methods", r"method|material|approach|model|dataset|data|procedure|setup|baseline|design|framework|"
                r"encoder|decoder|stack|attention|architecture|training|optimization|regulari[sz]ation|"
                r"position|embedding|layer|network|loss|hyper|methodology|方法|模型|数据|材料|实验设置|实验方法|"
                r"网络结构|训练"),
]


class Encrypted(Exception):
    pass


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def norm_text(s):
    s = unicodedata.normalize("NFKC", s or "")
    return s.replace("\u00ad", "").replace("\u200b", "").replace("\u2060", "").replace("\ufeff", "")


def norm_match(s):
    """用于“引文是否能在原文命中”的宽松归一：NFKC、小写、去掉空白与各类连字符。"""
    return WS_RE.sub("", norm_text(s).lower())


def join_lines(lines):
    out = ""
    for ln in lines:
        ln = norm_text(ln).strip()
        if not ln:
            continue
        if not out:
            out = ln
        elif out.endswith("-") and ln[:1].islower():
            out = out[:-1] + ln            # 英文断词连字符
        elif CJK_RE.search(out[-1:]) or CJK_RE.search(ln[:1]):
            out += ln                      # 中文行间不加空格
        else:
            out += " " + ln
    return out


def regex_flags(text):
    """不依赖字号的标题判断（pypdf / pdftotext 后端，以及 PyMuPDF 的补充）。"""
    first = text.strip().split("\n")[0].strip()
    flags = []
    one = join_lines([first])
    if _looks_non_heading(one):
        return flags
    if CAPTION.match(first):
        return ["caption"]
    if KEYWORD_HEAD.fullmatch(one):
        flags.append("heading")
    elif (is_numbered(one) or CN_HEAD.match(one)) and len(one) <= 90 and not END_PUNCT.search(one):
        flags.append("heading")
    elif (len(one) <= 60 and not END_PUNCT.search(one) and not DIGIT_RE.search(one[-3:])
          and (CJK_RE.search(one) or _title_case(one))):
        flags.append("heading")
    return flags


def is_numbered(t):
    return bool(NUM_HEAD.match(t) or NUM_HEAD_LOOSE.match(t))


def numbering(t):
    m = NUM_HEAD.match(t) or NUM_HEAD_LOOSE.match(t)
    return m.group(1) if m else None


def _is_formula(t):
    """公式行特征：等号/关系符，或“Where …”开头的公式说明。以编号开头的公式行（“2 R …”）也算。"""
    return bool(re.search(r"[=∑∏∫≈≤≥←→∈]|\bwhere\b", t, re.I))


def _looks_non_heading(t):
    """公式行、表格数字行、作者行等常因字号/加粗被误判为标题的块。公式特征对编号块同样生效。"""
    if _is_formula(t):
        return True
    if is_numbered(t) or CN_HEAD.match(t):
        return False
    if t.count("(") >= 3 and t.count(")") >= 3:       # 复杂度表格行（O(n) O(1) …）不是标题
        return True
    if "@" in t or any(ch in t for ch in "∗†‡"):
        return True
    digits = len(re.findall(r"\d", t))
    return bool(digits) and digits / max(1, len(t)) > 0.3


def _title_case(s):
    words = [w for w in re.split(r"\s+", s) if len(w) > 3]
    if len(words) < 2:
        return False
    return sum(1 for w in words if w[:1].isupper()) >= max(1, int(0.6 * len(words)))


# ---------------------------------------------------------------- backends

def extract_pymupdf(path):
    mod = None
    for name in ("pymupdf", "fitz"):
        try:
            mod = importlib.import_module(name)
            break
        except Exception:
            mod = None
    if mod is None:
        raise RuntimeError("PyMuPDF not installed")
    doc = mod.open(path)
    if doc.needs_pass:
        raise Encrypted("PDF 已加密，需要密码")
    pages = []
    for pno in range(len(doc)):
        page = doc[pno]
        w, h = page.rect.width, page.rect.height
        blocks = []
        for b in page.get_text("dict").get("blocks", []):
            if b.get("type") != 0:
                continue
            lines = b.get("lines", [])
            spans = [s for ln in lines for s in ln.get("spans", [])]
            chars = sum(len(s["text"]) for s in spans) or 1
            text = join_lines(["".join(s["text"] for s in ln.get("spans", [])) for ln in lines])
            if not text.strip():
                continue
            size = max((s["size"] for s in spans if s["text"].strip()), default=0.0)
            bold = sum(len(s["text"]) for s in spans
                       if (s.get("flags", 0) & 16) or "bold" in s.get("font", "").lower()) / chars
            blocks.append({"bbox": list(b["bbox"]), "text": text, "size": round(size, 1), "bold": round(bold, 2)})
        blocks = order_columns(blocks, w, h)
        pages.append({"page": pno + 1, "width": w, "height": h, "blocks": blocks})
    return "pymupdf", pages


def order_columns(blocks, w, h):
    """双栏版面：左栏自上而下、再右栏。跨中线的块按中心点归栏。"""
    if not blocks:
        return blocks
    mid = w / 2.0
    tol = w * 0.03
    body = [b for b in blocks if b["bbox"][1] > 0.12 * h and b["bbox"][3] < 0.90 * h]
    left = [b for b in body if b["bbox"][2] < mid + tol]
    right = [b for b in body if b["bbox"][0] > mid - tol]
    double = len(left) >= 3 and len(right) >= 3 and (len(left) + len(right)) >= 0.6 * max(1, len(body))
    for b in blocks:
        x0, _, x1, _ = b["bbox"]
        cx = (x0 + x1) / 2.0
        if not double:
            b["_col"] = 0
        elif x1 <= mid + tol:
            b["_col"] = 0
        elif x0 >= mid - tol:
            b["_col"] = 1
        else:
            b["_col"] = 0 if cx < mid else 1
            # 页眉页脚与通栏图注置顶优先，避免被排到右栏末尾
            if b["bbox"][1] <= 0.12 * h or b["bbox"][3] >= 0.90 * h:
                b["_col"] = 0 if b["bbox"][1] <= 0.12 * h else 1
    ordered = sorted(blocks, key=lambda b: (b["_col"], round(b["bbox"][1] / 4.0), b["bbox"][0]))
    for b in ordered:
        b.pop("_col", None)
    return ordered


def _line_blocks(text):
    blocks = []
    paras = [p for p in re.split(r"\n\s*\n", text) if p.strip()]
    if len(paras) <= 2 and sum(1 for ln in text.split("\n") if ln.strip()) > 12:
        paras = [ln for ln in text.split("\n") if ln.strip()]
    for p in paras:
        lines = [ln for ln in p.split("\n") if ln.strip()]
        blocks.append({"bbox": [], "text": join_lines(lines), "size": None, "bold": None})
    return blocks


def extract_pypdf(path):
    try:
        mod = importlib.import_module("pypdf")
    except Exception:
        mod = importlib.import_module("PyPDF2")
    reader = mod.PdfReader(path)
    if getattr(reader, "is_encrypted", False):
        try:
            reader.decrypt("")
        except Exception:
            raise Encrypted("PDF 已加密，空密码无法打开")
    pages = []
    for i, page in enumerate(reader.pages):
        try:
            text = page.extract_text() or ""
        except Exception:
            text = ""
        pages.append({"page": i + 1, "width": None, "height": None, "blocks": _line_blocks(text)})
    return "pypdf", pages


def extract_pdfplumber(path):
    mod = importlib.import_module("pdfplumber")
    pages = []
    with mod.open(path) as pdf:
        for i, page in enumerate(pdf.pages):
            text = page.extract_text() or ""
            pages.append({"page": i + 1, "width": page.width, "height": page.height,
                          "blocks": _line_blocks(text)})
    return "pdfplumber", pages


def extract_pdftotext(path):
    exe = shutil.which("pdftotext")
    if not exe:
        raise RuntimeError("pdftotext not found")
    out = subprocess.run([exe, "-enc", "UTF-8", path, "-"], capture_output=True)
    text = out.stdout.decode("utf-8", "replace")
    pages = []
    for i, chunk in enumerate(text.split("\f")):
        if not chunk.strip() and i == len(text.split("\f")) - 1:
            continue
        pages.append({"page": i + 1, "width": None, "height": None, "blocks": _line_blocks(chunk)})
    return "pdftotext", pages


def extract_builtin(path):
    """零依赖后端（minipdf.py，只用标准库）：任何 Python 3 环境可用，作为最后的兜底。"""
    try:
        import minipdf
    except ImportError:
        raise RuntimeError("minipdf.py 不在 extract_pdf.py 同目录")
    try:
        return minipdf.extract_builtin(path)
    except minipdf.Encrypted as e:
        raise Encrypted(str(e))


# ---------------------------------------------------------------- post-process

def mark_headers_footers(pages):
    seen = {}
    for pg in pages:
        for b in pg["blocks"]:
            key = re.sub(r"\d+", "", norm_match(b["text"]))
            if key:
                seen.setdefault(key, set()).add(pg["page"])
    n = len(pages)
    for pg in pages:
        h = pg.get("height") or 0
        for b in pg["blocks"]:
            key = re.sub(r"\d+", "", norm_match(b["text"]))
            repeat = len(seen.get(key, ())) if key else 0
            top = h and b["bbox"] and b["bbox"][1] < 0.07 * h
            bottom = h and b["bbox"] and b["bbox"][3] > 0.93 * h
            short = len(b["text"]) <= 90
            pagepat = re.fullmatch(r"\s*(page\s*)?\d+(\s*(of|/)\s*\d+)?\s*", b["text"], re.I)
            if (repeat >= max(3, int(0.3 * n))) or (short and (pagepat or (repeat >= 2 and (top or bottom)))) \
                    or (short and (top or bottom) and pagepat):
                b.setdefault("flags", []).append("header_footer")


def mark_headings(pages, backend):
    counter = Counter()
    for pg in pages:
        for b in pg["blocks"]:
            if "caption" in regex_flags(b["text"]):
                b["flags"] = ["caption"]
            elif "header_footer" in b.get("flags", []):
                continue
            else:
                for f in regex_flags(b["text"]):
                    b.setdefault("flags", []).append(f)
            if "header_footer" in b.get("flags", []) or "caption" in b.get("flags", []):
                continue
            counter[b.get("size") or 0] += len(b["text"])
    body_size = counter.most_common(1)[0][0] if counter else 0
    if body_size:
        for pg in pages:
            for b in pg["blocks"]:
                flags = b.get("flags", [])
                if "header_footer" in flags or "caption" in flags or "margin" in flags or not b.get("size"):
                    continue
                t = b["text"].strip()
                too_long = len(t) > 120 or len(t.split()) > 22
                styled = (b["size"] >= 1.08 * body_size or (b.get("bold") or 0) >= 0.6)
                t_rule = b["text"].strip()
                if _looks_non_heading(t_rule):
                    b["flags"] = [f for f in flags if f != "heading"]
                    flags = b["flags"]
                if "heading" in flags and styled and too_long and not is_numbered(t):
                    flags.remove("heading")      # 过长的加粗段不是标题
    drop_table_headers(pages)


def mark_margins(pages):
    """竖排/页边长注记与 arXiv 侧栏、首页版权声明：不作标题，排到该页末尾。"""
    for pg in pages:
        moved = []
        w = pg.get("width") or 0
        for b in pg["blocks"]:
            x0, y0, x1, y1 = b.get("bbox") or [0, 0, 0, 0]
            t = b["text"]
            tall = x1 > x0 and (y1 - y0) > 2.5 * (x1 - x0) and len(t) > 80
            sidebar = w and x1 < 0.09 * w and (y1 - y0) > 2.5 * max(1.0, x1 - x0)
            boiler = bool(re.search(r"arXiv:\d|provided proper attribution|creative commons|this work is licensed|"
                                     r"doi\.org/10\.", t, re.I)) and len(t) < 900
            if tall or sidebar or boiler:
                b.setdefault("flags", []).append("margin")
                b["flags"] = [f for f in b["flags"] if f != "heading"]
                moved.append(b)
        if moved:
            pg["blocks"] = [b for b in pg["blocks"] if b not in moved] + moved


def drop_table_headers(pages):
    """无编号、紧邻高数字占比块（表格主体）或图表题注的加粗短行，多为表头而非标题。"""
    for pg in pages:
        blocks = [b for b in pg["blocks"] if "header_footer" not in b.get("flags", [])]
        for i, b in enumerate(blocks):
            flags = b.get("flags", [])
            if "heading" not in flags or is_numbered(b["text"]) or CN_HEAD.match(b["text"]):
                continue
            nxt = " ".join(x["text"] for x in blocks[i + 1:i + 4])
            nums = len(re.findall(r"\d+(?:\.\d+)?", nxt))
            toks = max(1, len(nxt.split()))
            cap = any("caption" in x.get("flags", []) for x in blocks[i + 1:i + 3])
            kw = KEYWORD_HEAD.fullmatch(join_lines([b["text"].strip().split("\n")[0]]))
            if not kw and (cap or (nums >= 6 and nums / toks > 0.25)):
                b["flags"] = [f for f in flags if f != "heading"] + ["table_header"]


def drop_front_matter(pages):
    """首页摘要之前的无编号“标题”多为标题页信息（作者、单位、邮箱）：只保留第一个为论文标题。"""
    if not pages:
        return
    first = pages[0]["blocks"]
    heads = [b for b in first if "heading" in b.get("flags", [])]
    seen_abs = False
    for b in first:
        if "heading" not in b.get("flags", []):
            continue
        if re.match(r"\s*abstract\b|^\s*摘要", b["text"], re.I):
            seen_abs = True
            continue
        if seen_abs or b is heads[0] or is_numbered(b["text"]) or CN_HEAD.match(b["text"]):
            continue
        b["flags"] = [f for f in b["flags"] if f != "heading"] + ["front_matter"]


def assign_ids_and_outline(pages):
    outline = []
    for pg in pages:
        k = 0
        for b in pg["blocks"]:
            b["id"] = "P%d_%d" % (pg["page"], k)
            k += 1
            if "heading" in b.get("flags", []) and "header_footer" not in b.get("flags", []):
                outline.append({"page": pg["page"], "id": b["id"], "text": b["text"].strip(),
                                "size": b.get("size")})
    levels = []
    for o in outline:
        t = o["text"]
        num = numbering(t)
        level = None
        if num:
            level = min(3, num.count(".") + 1)
        elif CN_HEAD.match(t):
            level = 2 if CN_HEAD.match(t).group(1).startswith(("（", "(")) else 1
        if level is None:
            sizes = sorted({x["size"] for x in outline if x.get("size")}, reverse=True)
            level = 1 if (o.get("size") and sizes and o["size"] >= sizes[0] - 0.3) else 2
        low = t.lower()
        role = "other"
        head = re.sub(r"^\s*[\d.一二三四五六七八九十、（）()第章节部分]+\s*", "", low)
        if outline.index(o) == 0 and o["page"] == 1 and not num:
            role = "title"
        for name, pat in (ROLE_PATTERNS if role != "title" else []):
            if re.match(pat, head):
                role = name
                break
        o["level"] = level
        o["role"] = role
        levels.append(level)
    for o in outline:
        o.pop("size", None)
    return outline


def build(pages, backend, path):
    mark_headers_footers(pages)
    mark_margins(pages)
    mark_headings(pages, backend)
    drop_front_matter(pages)
    outline = assign_ids_and_outline(pages)
    for pg in pages:
        pg["layout"] = "unknown"
        for b in pg["blocks"]:
            b.setdefault("flags", [])
            b.pop("bold", None)
            b["bbox"] = [round(x, 1) for x in b["bbox"]] if b.get("bbox") else []
    total_chars = 0
    cjk = latin = 0
    low_pages = []
    md = ["# %s" % os.path.basename(path), "",
          "> 由 extract_pdf.py 生成。`P页_序` 为段落编号，`##H` 行为检测到的标题。", ""]
    for pg in pages:
        visible = [b for b in pg["blocks"] if "header_footer" not in b["flags"]]
        chars = sum(len(b["text"]) for b in visible)
        total_chars += chars
        if chars < 80:
            low_pages.append(pg["page"])
        text = "\n".join(b["text"] for b in visible)
        cjk += len(CJK_RE.findall(text))
        latin += len(re.findall(r"[A-Za-z]", text))
        md.append("")
        md.append("===== PAGE %d =====" % pg["page"])
        for b in visible:
            if "heading" in b["flags"]:
                md.append("")
                md.append("##H [%s] %s" % (b["id"], b["text"].strip()))
            elif "caption" in b["flags"]:
                md.append("")
                md.append("[CAPTION %s] %s" % (b["id"], b["text"].strip()))
            else:
                md.append("")
                md.append("[%s] %s" % (b["id"], b["text"].strip()))
    return outline, total_chars, cjk, latin, low_pages, "\n".join(md) + "\n"


def main():
    ap = argparse.ArgumentParser(description="论文 PDF → 段落块/章节大纲/可读全文")
    ap.add_argument("pdf")
    ap.add_argument("--work", default="work", help="工作目录（默认 ./work）")
    ap.add_argument("--case", default=None, help="case.json 路径，仅用于读取 case_id 写入早期结果")
    ap.add_argument("--partial-result", default=None, help="抽取后立即写入一份 partial 状态的 result.json 到此目录")
    a = ap.parse_args()

    os.makedirs(a.work, exist_ok=True)
    summary = {"tool": "extract_pdf.py", "generated_at": now_iso(), "source_file": a.pdf,
               "file_bytes": os.path.getsize(a.pdf) if os.path.exists(a.pdf) else None}
    if not os.path.exists(a.pdf):
        summary.update({"status": "failed", "reason": "file_not_found",
                        "detail": "找不到 PDF；请核对 case.json 中的材料路径与当前目录"})
        _dump(os.path.join(a.work, "extract_summary.json"), summary)
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        if a.partial_result:
            write_partial(a, "cannot_determine", "找不到输入 PDF：%s，未能读取正文。" % a.pdf, summary)
        return 3

    backend, pages, error = None, None, None
    order = (extract_pymupdf, extract_pypdf, extract_pdfplumber, extract_pdftotext, extract_builtin)
    if os.environ.get("PAPER_NOTES_BACKEND"):        # 测试/排障用：强制指定后端 pymupdf|pypdf|pdfplumber|pdftotext
        order = tuple(f for f in order if f.__name__ == "extract_" + os.environ["PAPER_NOTES_BACKEND"]) or order
    for fn in order:
        try:
            backend, pages = fn(a.pdf)
            break
        except Encrypted as e:
            error = str(e)
            break
        except Exception:
            continue

    if error:                                   # 加密
        summary.update({"status": "failed", "reason": "encrypted", "detail": error})
        _dump(os.path.join(a.work, "extract_summary.json"), summary)
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        if a.partial_result:
            write_partial(a, "cannot_determine", "PDF 已加密或受权限保护，未能读取正文。" + error, summary)
        return 3
    if backend is None:
        summary.update({"status": "failed", "reason": "no_pdf_backend",
                        "detail": "未找到 PyMuPDF/pypdf/pdfplumber/pdftotext；请安装其一，例如 pip install pymupdf"})
        _dump(os.path.join(a.work, "extract_summary.json"), summary)
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 2

    outline, total, cjk, latin, low_pages, paper_md = build(pages, backend, a.pdf)
    language = "zh" if cjk > 3 * latin else ("en" if latin > 3 * cjk else "mixed")
    with open(os.path.join(a.work, "pages.jsonl"), "w", encoding="utf-8") as f:
        for pg in pages:
            f.write(json.dumps(pg, ensure_ascii=False) + "\n")
    with open(os.path.join(a.work, "outline.json"), "w", encoding="utf-8") as f:
        json.dump(outline, f, ensure_ascii=False, indent=2)
    with open(os.path.join(a.work, "paper.md"), "w", encoding="utf-8") as f:
        f.write(paper_md)

    anomalies = []
    if backend == "builtin":
        anomalies.append("backend_builtin: 环境里没有 PyMuPDF/pypdf/pdfplumber/pdftotext，已用零依赖解析。"
                         "空格为启发式恢复、双栏未重排、个别连字与数学符号可能显示为乱码；引文请从 paper.md 原样复制，"
                         "短句为主；章节以正文编号为准。若有网络可 `pip install pymupdf` 后重跑本步")
    elif backend != "pymupdf":
        anomalies.append("backend_%s: 无版面/字号信息，标题仅靠正则识别，需人工核对章节" % backend)
    if low_pages:
        anomalies.append("low_text_pages %s: 这些页几乎无文本层，可能是扫描图/整页图表，需 OCR 或看图" % low_pages[:20])
        if len(low_pages) >= 0.5 * max(1, len(pages)):
            anomalies.append("scanned_or_image_only: 过半页面无文本层，建议先 OCR（如 ocrmypdf / paddleocr / tesseract）")
    headings = [o for o in outline]
    if len(headings) < 3:
        anomalies.append("few_headings: 仅识别到 %d 个标题，章节结构可能未被识别，需按正文内容人工划分" % len(headings))
    if len(pages) > 40:
        anomalies.append("long_paper: 共 %d 页，按大纲分节阅读，勿一次性读入全文" % len(pages))
    if language != "zh":
        anomalies.append("non_chinese: 论文语言判定为 %s，笔记语言与原文术语需保留原文用语" % language)

    summary.update({
        "status": "ok", "backend": backend, "pages": len(pages), "chars": total, "language": language,
        "headings": len(headings), "low_text_pages": low_pages, "anomalies": anomalies,
        "files": ["pages.jsonl", "outline.json", "paper.md", "extract_summary.json"],
    })
    _dump(os.path.join(a.work, "extract_summary.json"), summary)

    shown = dict(summary)
    shown["outline"] = [{"page": o["page"], "level": o["level"], "role": o["role"], "text": o["text"][:70]}
                        for o in outline[:60]]
    if len(outline) > 60:
        shown["outline_truncated"] = "共 %d 个标题，完整见 outline.json" % len(outline)
    print(json.dumps(shown, ensure_ascii=False, indent=2))

    if a.partial_result:
        note = "已完成正文抽取（%d 页），章节笔记尚未生成。" % len(pages)
        if anomalies:
            note += " 异常：" + "；".join(anomalies)
        write_partial(a, "partial", note, summary)
    return 0


def _dump(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def write_partial(a, status, reason, summary):
    os.makedirs(a.partial_result, exist_ok=True)
    case_id = None
    try:
        if a.case and os.path.exists(a.case):
            cj = json.load(open(a.case, encoding="utf-8"))
            case_id = cj.get("case_id") or cj.get("id") or cj.get("input_id")
    except Exception:
        case_id = None
    out = {"schema": "paper-structured-notes/v1", "case_id": case_id, "status": status,
           "status_reason": reason, "paper": {"source_file": a.pdf, "pages": summary.get("pages"),
                                               "language": summary.get("language")},
           "sections": [], "paper_card": {}, "notes": [], "not_reported": [], "conflicts": [], "uncertainties": [],
           "evidence": {"extraction": summary}, "validation": {"errors": None, "warnings": None},
           "run": {"generated_at": now_iso(), "stage": "extract"}}
    _dump(os.path.join(a.partial_result, "result.json"), out)


if __name__ == "__main__":
    sys.exit(main())
