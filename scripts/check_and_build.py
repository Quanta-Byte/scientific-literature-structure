#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""校验结构化笔记的每条锚点能否在原文命中，并组装最终 result.json / notes.md。

用法:
  python3 check_and_build.py --work /app/work --out /app/output [--case /input/case.json]
                             [--notes work/notes.json [work/notes_part2.json ...]]
                             [--answers work/answers.json] [--md-only]

每次运行都会: 校验 → 写 validation_report.json → 重建 result.json、notes.md。
退出码: 0 无 error | 2 存在 error（按报告逐条修复后重跑）| 3 输入缺失

机器可判定的（本脚本）: 引文是否逐字命中、页码是否正确、标题是否在该页、卡片字段是否都有笔记支撑、
                        笔记 id 引用是否存在、数字是否出现在证据页、覆盖项是否声明。
必须人工/模型确认的: 概括是否忠实、章节角色与承接关系是否准确、未报告项是否确实未报告。
"""
import argparse
import glob
import json
import os
import platform
import re
import sys
import unicodedata
import warnings
from datetime import datetime, timezone

warnings.filterwarnings("ignore")

WS_RE = re.compile(r"[\s\u200b\u2060\ufeff\-‐‑‒–—―\u00ad]+")
NUM_RE = re.compile(r"\d+(?:\.\d+)?")
UNIT = {"万": 1e4, "千": 1e3, "亿": 1e8, "百": 1e2, "million": 1e6, "millions": 1e6, "billion": 1e9,
        "billions": 1e9, "thousand": 1e3, "thousands": 1e3, "hundred": 1e2, "m": 1e6, "k": 1e3, "b": 1e9}
NUM_WORDS = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
             "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
             "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30,
             "forty": 40, "fifty": 50, "hundred": 100}


def values_in(text):
    """抽出文本中的“数值”：支持单位换算（万/M/百万）、科学计数法、10 的幂与英文数词，便于按值而非字面比较。"""
    t = norm_text(text).lower().replace(",", "")
    vals = set()
    pat = (r"(\d+(?:\.\d+)?)(?:\s*(e|×\s*10\s*|10\s*[-−^]\s*|10\s*)([-−]?\d+))?\s*"
           r"(millions?|billions?|thousands?|hundred|万|千|亿|百|[mkb](?![a-z]))?")
    for m in re.finditer(pat, t):
        try:
            v = float(m.group(1))
        except (TypeError, ValueError):
            continue
        kind, exp, unit = m.group(2), m.group(3), m.group(4)
        if kind and exp:
            e = int(exp.replace("−", "-"))
            v = v if kind.strip() == "e" else v * (10 ** e)
        if unit:
            v *= UNIT.get(unit, 1)
        vals.add(round(v, 6))
    for w, n in NUM_WORDS.items():
        if re.search(r"\b%s\b" % w, t):
            vals.add(float(n))
    return vals
NOTE_KINDS = ("research_question", "data", "method_condition", "finding", "conclusion", "limitation",
              "definition", "context")
CARD_FIELDS = ("research_questions", "data", "method_conditions", "findings", "conclusions", "limitations")
CARD_LABEL = {"research_questions": "研究问题", "data": "数据", "method_conditions": "方法条件",
              "findings": "主要发现", "conclusions": "结论", "limitations": "局限"}
STATUSES = ("success", "partial", "cannot_determine", "refused")
CONTRACT_MAP = [                                  # 契约字段名 → 结果里的哪一类内容（按顺序取第一个命中）
    ("case_id", re.compile(r"(?<![a-z])(case|input_?id|instance)", re.I)),
    ("status", re.compile(r"(?<![a-z])(status|state(?![a-z]))", re.I)),
    ("answers", re.compile(r"(?<![a-z])(answer|question|qa|response)", re.I)),
    ("result", re.compile(r"(?<![a-z])(note|card|summary|result|output|finding|knowledge)", re.I)),
    ("evidence", re.compile(r"(?<![a-z])(evidence|source|citation|anchor|referenc|ref|location|page)", re.I)),
    ("uncertainties", re.compile(r"(?<![a-z])(uncertain|unknown|confidence|not_?reported|conflict|limit)", re.I)),
    ("validation", re.compile(r"(?<![a-z])(valid|check|verif)", re.I)),
    ("changes", re.compile(r"(?<![a-z])(change|log|history)", re.I)),
]


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def norm_text(s):
    s = unicodedata.normalize("NFKC", s or "")
    return s.replace("\u00ad", "").replace("\u200b", "").replace("\u2060", "").replace("\ufeff", "")


def norm_match(s):
    return WS_RE.sub("", norm_text(s).lower())


def load_pages(work):
    pages, by_page = [], {}
    path = os.path.join(work, "pages.jsonl")
    if not os.path.exists(path):
        sys.stderr.write("缺少 %s：请先运行 extract_pdf.py\n" % path)
        return None, None
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                pages.append(json.loads(line))
    for pg in pages:
        vis = [b for b in pg.get("blocks", []) if "header_footer" not in b.get("flags", [])]
        by_page[pg["page"]] = {
            "text": "\n".join(b["text"] for b in vis),
            "norm": norm_match("\n".join(b["text"] for b in vis)),
            "all_norm": norm_match("\n".join(b["text"] for b in pg.get("blocks", []))),
            "ids": {b["id"]: i for i, b in enumerate(vis)},
        }
    return pages, by_page


def load_json_list(paths):
    out = []
    for p in paths:
        if os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                out.extend(data)
            elif isinstance(data, dict):
                for k in ("answers", "items", "list"):
                    if isinstance(data.get(k), list):
                        out.extend(data[k])
                        break
    return out


def merge_notes(paths):
    base = None
    for p in paths:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        if base is None:
            base = d
            continue
        for k, v in d.items():
            if isinstance(v, list) and isinstance(base.get(k), list):
                base[k] = base[k] + v
            elif isinstance(v, dict) and isinstance(base.get(k), dict):
                base[k].update(v)
            else:
                base[k] = v
    return base


def locate(quote, by_page):
    """返回 (命中页列表, 前缀提示页列表)。"""
    q = norm_match(quote)
    if not q:
        return [], []
    hits = [p for p, d in by_page.items() if q in d["norm"]]
    if not hits:
        hits = [p for p, d in by_page.items() if q in d["all_norm"]]
    hint = []
    if not hits and len(q) >= 12:
        pre = q[:12]
        hint = [p for p, d in by_page.items() if pre in d["all_norm"]]
    return hits, hint


def check(notes, by_page, pages, summary):
    issues = []

    def add(level, code, msg, ref=None):
        issues.append({"level": level, "code": code, "message": msg, "ref": ref})

    for key in ("paper", "sections", "paper_card", "notes"):
        if key not in notes:
            add("error", "E_SCHEMA", "notes 缺少顶层字段 `%s`" % key)
    if issues:
        return issues
    if not isinstance(notes["notes"], list) or not notes["notes"]:
        add("error", "E_NO_NOTES", "notes 为空：至少需要覆盖研究问题/数据/方法/发现/结论/局限的带锚点笔记")

    ids, index, alias_map = {}, {}, {}
    for n in notes["notes"]:
        nid = n.get("id")
        if not nid:
            add("error", "E_NOTE_ID", "笔记缺少 id", n.get("claim", "")[:40])
            continue
        if nid in ids:
            add("error", "E_DUP_ID", "笔记 id 重复: %s" % nid, nid)
        ids[nid] = n
        if n.get("kind") not in NOTE_KINDS:
            add("warning", "W_KIND", "kind `%s` 不在标准取值内: %s" % (n.get("kind"), nid), nid)
        if n.get("confidence") not in (None, "high", "medium", "low"):
            add("warning", "W_CONF", "confidence 应为 high/medium/low: %s" % nid, nid)
        for term in [n.get("term")] + list(n.get("aliases") or []):
            if term:
                index.setdefault(norm_text(term).lower(), []).append(nid)
                if n.get("term") and term != n["term"]:
                    alias_map[norm_text(term).lower()] = n["term"]
        anchor = n.get("anchor") or {}
        quote = anchor.get("quote") or ""
        if not quote or len(quote) > 400:
            add("error", "E_QUOTE_LEN", "anchor.quote 必须为 1–400 字的原文逐字引文: %s" % nid, nid)
            continue
        if norm_match(quote) and len(norm_match(quote)) < 6:
            add("error", "E_QUOTE_SHORT", "anchor.quote 过短，不足以唯一定位: %s" % nid, nid)
            continue
        hits, hint = locate(quote, by_page)
        anchor["verified_pages"] = sorted(hits)
        if not hits:
            extra = "；引文开头 12 字出现在第 %s 页，可能是转写有出入" % ",".join(str(x) for x in hint[:3]) if hint else ""
            add("error", "E_QUOTE_NOT_FOUND", "引文未在原文命中（必须逐字复制，不得改写）: %s%s" % (nid, extra), nid)
        elif anchor.get("page") not in hits:
            add("error", "E_PAGE_MISMATCH",
                "引文命中第 %s 页，但 anchor.page=%s：请改正页码或换成该页的引文 (%s)"
                % (",".join(str(x) for x in hits), anchor.get("page"), nid), nid)
        pid = anchor.get("paragraph_id")
        if pid and anchor.get("page") in by_page and pid not in by_page[anchor["page"]]["ids"]:
            add("warning", "W_PARA_ID", "paragraph_id `%s` 不是第 %s 页的段落编号（见 paper.md 的 [P页_序]）" % (pid, anchor.get("page")), nid)
        claim = n.get("claim") or ""
        if not claim.strip():
            add("error", "E_CLAIM", "claim 为空: %s" % nid, nid)
        elif anchor.get("page") in by_page:
            src = values_in(by_page[anchor["page"]]["text"])
            missing = [x for x in values_in(claim)
                       if not any(abs(x - s) <= 0.02 * max(abs(s), 1e-9) for s in src)]
            if missing:
                add("warning", "W_NUMBERS", "claim 中的数值未在证据页出现（已按单位/数词等价比较），请核对转写 %s: %s"
                    % (sorted(missing)[:8], nid), nid)

    # 标题逐字命中 → 章节骨架与论文自身结构对齐
    last_page = 0
    for s in notes["sections"]:
        ref = s.get("order")
        t = s.get("title_verbatim") or ""
        if not t:
            add("error", "E_SECTION_TITLE", "section 缺少 title_verbatim（论文中的原标题）", ref)
            continue
        hits, hint = locate(t, by_page)
        s["verified_pages"] = sorted(hits)
        if not hits:
            add("error", "E_HEADING_NOT_FOUND",
                "章节标题未在原文命中，title_verbatim 必须逐字复制原标题" + ("（前缀出现在第 %s 页）" % hint if hint else ""),
                ref)
        elif s.get("page_start") not in hits:
            add("error", "E_HEADING_PAGE", "标题命中第 %s 页，但 page_start=%s" % (hits, s.get("page_start")), ref)
        if isinstance(s.get("page_start"), int):
            if s["page_start"] < last_page:
                add("warning", "W_SECTION_ORDER", "章节页码回退（%d < %d）：sections 必须按论文自身顺序排列"
                    % (s["page_start"], last_page), ref)
            last_page = max(last_page, s["page_start"])
        for k in ("purpose", "summary"):
            if not (s.get(k) or "").strip():
                add("warning", "W_SECTION_FIELD", "section 缺少 `%s`" % k, ref)
        for nid in s.get("note_ids") or []:
            if nid not in ids:
                add("error", "E_REF_ID", "section 引用了不存在的笔记 id `%s`" % nid, ref)

    card = notes["paper_card"]
    declared = {x.get("item") for x in notes.get("not_reported") or [] if isinstance(x, dict)}
    coverage = {}
    for fld in CARD_FIELDS:
        items = card.get(fld) or []
        backed = 0
        for it in items:
            refs = it.get("note_ids") or []
            if not refs:
                add("error", "E_CARD_NO_EVIDENCE", "卡片字段 `%s` 的条目没有 note_ids，每条必须由带锚点的笔记支撑: %s"
                    % (fld, (it.get("text") or "")[:40]))
            for nid in refs:
                if nid not in ids:
                    add("error", "E_REF_ID", "卡片字段 `%s` 引用了不存在的笔记 id `%s`" % (fld, nid))
            if any(nid in ids for nid in refs):
                backed += 1
        label = CARD_LABEL[fld]
        if backed:
            coverage[fld] = {"status": "recorded", "items": backed, "label": label}
        elif fld in declared or label in declared:
            coverage[fld] = {"status": "not_reported", "items": 0, "label": label}
        else:
            coverage[fld] = {"status": "missing", "items": 0, "label": label}
            add("warning", "W_SILENT_GAP", "卡片字段 `%s` 为空且未在 not_reported 中声明：要么补笔记，要么声明“原文未报告”并说明查过哪里"
                % fld)
    if not [s for s in notes["sections"] if s.get("role") in ("abstract",)] and notes["sections"]:
        add("warning", "W_ROLE", "没有 role=abstract 的章节；若论文无摘要可忽略")

    claims = {}
    for n in notes["notes"]:
        key = norm_match(n.get("claim") or "")
        if key:
            claims.setdefault(key, []).append(n.get("id"))
    for key, dup in claims.items():
        if len(dup) > 1:
            add("warning", "W_DUP_CLAIM", "claim 完全重复的笔记: %s" % dup, dup[0])

    ex = summary or {}
    if ex.get("low_text_pages"):
        add("warning", "W_LOW_TEXT", "以下页几乎无文本层，其内容（图/表/扫描页）无法由文本核实: %s"
            % ex["low_text_pages"][:15])
    for an in ex.get("anomalies") or []:
        if an.startswith("scanned") or an.startswith("backend_"):
            add("warning", "W_EXTRACTION", an)
    return issues, index, alias_map, coverage


def build_answers(ans_path, ids, issues):
    if not ans_path or not os.path.exists(ans_path):
        return None
    with open(ans_path, encoding="utf-8") as f:
        raw = json.load(f)
    items = raw.get("answers", raw) if isinstance(raw, dict) else raw
    out = []
    if isinstance(items, dict):
        items = [{"question_id": k, **(v if isinstance(v, dict) else {"answer": v})} for k, v in items.items()]
    for it in items or []:
        refs = it.get("note_ids") or []
        bad = [r for r in refs if r not in ids]
        if bad:
            issues.append({"level": "error", "code": "E_REF_ID", "message": "answers 引用了不存在的笔记 id %s" % bad,
                           "ref": it.get("question_id")})
        out.append({"question_id": it.get("question_id"), "question": it.get("question"),
                    "answer": it.get("answer"), "note_ids": [r for r in refs if r in ids],
                    "status": it.get("status", "answered"),
                    "reason": it.get("reason") if it.get("status", "answered") != "answered" else None})
    return out


def map_contract(case, result):
    fields = []
    if isinstance(case, dict):
        for k, v in case.items():
            if re.search(r"contract|schema|output|deliver|expected_artifacts|response_format", k, re.I) \
                    and not re.search(r"^input_contract$", k, re.I) and isinstance(v, (list, dict)):
                fields.extend(contract_names(v))
    fields = list(dict.fromkeys(fields))            # 去重、保持顺序
    mapped, unmapped, used = {}, [], set()
    for name in fields:
        best = None
        for target, pat in CONTRACT_MAP:
            if pat.search(name):
                best = target
                break
        if best:
            mapped[name] = best                 # 契约字段名 → 结果中的类别键
            used.add(best)
        else:
            unmapped.append(name)
    return mapped, unmapped, used


CONTAINER_KEYS = ("fields", "required", "optional", "properties", "keys", "schema", "output", "output_fields",
                  "contract", "response", "result", "expected", "must_include", "include", "items", "any", "all")


IGNORE_KEYS = ("type", "description", "title", "$schema", "default", "examples", "additionalproperties",
               "minitems", "maxitems", "minimum", "maximum", "enum", "nullable", "required_true")


def contract_names(obj, depth=0):
    """从输出契约的各种写法里取出字段名。
    支持: ["a","b"] / {"fields":[...]} / {"required":[...],"optional":[...]} /
          {"properties":{"case_id":{"type":"string"}}} / {"status":"success|partial","summary":"..."}（键名即字段名）"""
    names = []
    if depth > 4:
        return names
    if isinstance(obj, str):
        if obj and len(obj) <= 80 and "\n" not in obj:
            names.append(obj)
    elif isinstance(obj, list):
        for x in obj:
            names.extend(contract_names(x, depth + 1))
    elif isinstance(obj, dict):
        for k, v in obj.items():
            low = str(k).lower()
            if low in IGNORE_KEYS:                     # JSON-Schema 关键字，不是字段名
                continue
            if low in CONTAINER_KEYS or re.search(r"field|column|key|format|spec", low):
                names.extend(contract_names(v, depth + 1))
            else:
                names.append(str(k))
                if isinstance(v, dict) and any(kk in v for kk in ("fields", "required", "properties", "keys")):
                    names.extend(contract_names(v, depth + 1))
    return names


def write_md(out_dir, result):
    L = ["# 结构化笔记：%s" % (result["paper"].get("title") or result["paper"].get("source_file") or ""),
         "", "> 状态：%s — %s" % (result["status"], result["status_reason"]), "", "## 论文卡片", ""]
    for fld in CARD_FIELDS:
        L.append("- **%s**" % CARD_LABEL[fld])
        for it in result["paper_card"].get(fld) or []:
            L.append("  - %s `%s`" % (it.get("text"), " ".join(it.get("note_ids") or [])))
    L += ["", "## 章节（按论文自身顺序）", ""]
    for s in result["sections"]:
        L.append("%s. **%s**（第 %s 页，%s）" % (s.get("order"), s.get("title_verbatim"), s.get("page_start"), s.get("role")))
        if s.get("purpose"):
            L.append("   - 目的：%s" % s["purpose"])
        if s.get("link_from_prev"):
            L.append("   - 承接：%s" % s["link_from_prev"])
        if s.get("summary"):
            L.append("   - 内容：%s" % s["summary"])
    L += ["", "## 笔记（每条可回链原文）", ""]
    for n in result["notes"]:
        a = n.get("anchor") or {}
        L.append("- **%s** [%s] %s" % (n.get("id"), n.get("kind"), n.get("claim")))
        L.append("  - 位置：第 %s 页 %s" % (a.get("page"), ("段落 " + a["paragraph_id"]) if a.get("paragraph_id") else ""))
        L.append("  - 原文：「%s」" % a.get("quote"))
    if result.get("not_reported"):
        L += ["", "## 原文未报告", ""]
        for x in result["not_reported"]:
            L.append("- %s：查过 %s；%s" % (x.get("item"), x.get("checked_in"), x.get("note")))
    if result.get("conflicts"):
        L += ["", "## 材料冲突", ""]
        for x in result["conflicts"]:
            L.append("- %s（%s）" % (x.get("description"), " ".join(x.get("note_ids") or [])))
    L += ["", "## 校验", "", "- error: %s，warning: %s（详见 validation_report.json）"
          % (result["validation"]["errors"], result["validation"]["warnings"]), ""]
    with open(os.path.join(out_dir, "notes.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="work")
    ap.add_argument("--out", default="output")
    ap.add_argument("--case", default=None)
    ap.add_argument("--notes", nargs="*", default=None, help="notes.json，可给多份，列表字段自动合并")
    ap.add_argument("--answers", default=None, help="问答类任务的可选答案文件 work/answers.json")
    a = ap.parse_args()

    pages, by_page = load_pages(a.work)
    if pages is None:
        return 3
    paths = a.notes or [os.path.join(a.work, "notes.json")]
    paths = [p for p in paths if os.path.exists(p)] or sorted(glob.glob(os.path.join(a.work, "notes*.json")))
    if not paths:
        sys.stderr.write("找不到 notes.json\n")
        return 3
    notes = merge_notes(paths)
    summary = {}
    sp = os.path.join(a.work, "extract_summary.json")
    if os.path.exists(sp):
        with open(sp, encoding="utf-8") as f:
            summary = json.load(f)

    issues, index, alias_map, coverage = check(notes, by_page, pages, summary)
    case = {}
    if a.case and os.path.exists(a.case):
        with open(a.case, encoding="utf-8") as f:
            case = json.load(f)
    answers = build_answers(a.answers, {n.get("id") for n in notes.get("notes", [])}, issues)

    errors = [i for i in issues if i["level"] == "error"]
    warnings = [i for i in issues if i["level"] == "warning"]
    asked = notes.get("status")
    if asked in STATUSES:
        status = asked
    else:
        status = "success" if not errors else "partial"
    reason = notes.get("status_reason") or ("所有锚点均已核验命中" if status == "success" else
                                             "存在 %d 个未通过校验的 error，详见 validation" % len(errors))

    pinfo = notes.get("paper") or {}
    paper = {"title": pinfo.get("title"), "authors": pinfo.get("authors"), "venue": pinfo.get("venue"),
             "year": pinfo.get("year"), "doi": pinfo.get("doi"),
             "language": pinfo.get("language") or summary.get("language"),
             "pages": summary.get("pages"), "source_file": summary.get("source_file"),
             "extraction_backend": summary.get("backend")}
    evidence = {"source_file": summary.get("source_file"), "extraction": {k: summary.get(k) for k in
               ("backend", "pages", "chars", "language", "low_text_pages", "anomalies") if k in summary},
               "anchors_total": len(notes.get("notes", [])),
               "anchors_verified": sum(1 for n in notes.get("notes", []) if (n.get("anchor") or {}).get("verified_pages")),
               "headings_total": len(notes.get("sections", [])),
               "headings_verified": sum(1 for s in notes.get("sections", []) if s.get("verified_pages")),
               "coverage": coverage}
    validation = {"errors": len(errors), "warnings": len(warnings), "report_file": "validation_report.json",
                  "machine_checked": ["quote_verbatim_hit", "anchor_page", "heading_page", "card_items_backed_by_notes",
                                      "note_id_references", "numbers_in_claim_present_in_source", "declared_gaps"],
                  "human_or_model_checked": ["fidelity of paraphrase", "section roles and links", "unreported items truly absent"]}
    tools = {"python": platform.python_version()}
    for m in ("pymupdf", "pypdf", "pdfplumber", "fitz"):
        try:
            tools[m] = getattr(__import__(m), "__version__", "present")
        except Exception:
            pass
    changes = []
    cp = os.path.join(a.work, "changes.jsonl")
    if os.path.exists(cp):
        with open(cp, encoding="utf-8") as f:
            changes = [json.loads(ln) for ln in f if ln.strip()]

    case_id = None
    for cand in (case, case.get("meta") if isinstance(case.get("meta"), dict) else {}):
        case_id = cand.get("case_id") or cand.get("id") or cand.get("input_id")
        if case_id:
            break
    contract_fields, unmapped, _ = map_contract(case, notes)
    values = {"case_id": case_id, "status": status, "answers": answers, "validation": validation, "changes": changes}
    result_core = {"paper": paper, "sections": notes.get("sections", []), "paper_card": notes.get("paper_card", {}),
                   "notes": notes.get("notes", []), "search_index": index, "alias_map": alias_map,
                   "not_reported": notes.get("not_reported", []), "conflicts": notes.get("conflicts", []),
                   "uncertainties": notes.get("uncertainties", [])}
    for name, target in contract_fields.items():
        if target in values:
            contract_fields[name] = values[target]
        elif target == "result":
            contract_fields[name] = result_core
        elif target == "evidence":
            contract_fields[name] = evidence
        elif target == "uncertainties":
            contract_fields[name] = {"not_reported": result_core["not_reported"], "conflicts": result_core["conflicts"],
                                     "uncertainties": result_core["uncertainties"]}
    extra = os.path.join(a.work, "contract_extra.json")      # 契约要求特定形态时，由笔记作者按字段名给出值，优先于自动映射
    if os.path.exists(extra):
        with open(extra, encoding="utf-8") as f:
            for k, v in json.load(f).items():
                if k in contract_fields or k in unmapped:
                    contract_fields[k] = v
                    if k in unmapped:
                        unmapped.remove(k)

    result = {"schema": "paper-structured-notes/v1", "case_id": case_id, "input_id": case_id, "status": status,
              "status_reason": reason}
    result.update(result_core)
    result.update({"evidence": evidence, "validation": validation, "contract_fields": contract_fields,
                   "unmapped_contract_fields": unmapped, "changes": changes,
                   "run": {"generated_at": now_iso(), "tools": tools}})
    if answers is not None:
        result["answers"] = answers
    for name, val in contract_fields.items():      # 契约字段同时按原名出现在顶层，便于按顶层键名检查
        if name not in result or result[name] is None:
            result[name] = val
    result["contract_fields"] = contract_fields

    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "validation_report.json"), "w", encoding="utf-8") as f:
        json.dump({"generated_at": now_iso(), "errors": errors, "warnings": warnings, "coverage": coverage},
                  f, ensure_ascii=False, indent=2)
    op = os.path.join(a.work, "outline.json")
    if os.path.exists(op):
        with open(op, encoding="utf-8") as f:
            outline = json.load(f)
        with open(os.path.join(a.out, "outline.json"), "w", encoding="utf-8") as f:
            json.dump(outline, f, ensure_ascii=False, indent=2)
    with open(os.path.join(a.out, "result.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    write_md(a.out, result)

    print(json.dumps({"status": status, "errors": len(errors), "warnings": len(warnings),
                      "anchors_verified": "%d/%d" % (evidence["anchors_verified"], evidence["anchors_total"]),
                      "headings_verified": "%d/%d" % (evidence["headings_verified"], evidence["headings_total"]),
                      "coverage": {k: v["status"] for k, v in coverage.items()},
                      "contract_fields_unmapped": unmapped,
                      "outputs": ["result.json", "notes.md", "validation_report.json", "outline.json"],
                      "issues": [dict(level=i["level"], code=i["code"], ref=i["ref"], message=i["message"][:160])
                                 for i in errors + warnings][:40]}, ensure_ascii=False, indent=2))
    return 0 if not errors else 2


if __name__ == "__main__":
    sys.exit(main())
