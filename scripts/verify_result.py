#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""独立复核：只凭「论文 PDF + result.json」，从零重新抽取文本，逐条核对引文、标题、页码是否真的回到原文。

不读取生成该结果时的工作目录，也不信任结果里自带的校验结论——用来让第三方（或评审）确认一份笔记是否可信。

用法:
  python3 verify_result.py --pdf paper.pdf --result result.json [--json]
  退出码: 0 全部通过 | 1 有未通过项 | 3 输入缺失或无法抽取

判定口径与 check_and_build.py 相同：忽略大小写、空白与连字符后逐字命中。输出里同时列出
result.json 自己声称的结果（evidence.anchors_verified 等）与本次独立复核的结果，二者不一致即说明有问题。
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import check_and_build as cb          # noqa: E402  复用同一套归一化与定位口径
import extract_pdf as ex              # noqa: E402


def main():
    ap = argparse.ArgumentParser(description="独立复核 result.json 中的引文、标题与页码")
    ap.add_argument("--pdf", required=True)
    ap.add_argument("--result", required=True)
    ap.add_argument("--json", action="store_true", help="输出 JSON（默认输出可读表格）")
    a = ap.parse_args()
    if not os.path.exists(a.pdf) or not os.path.exists(a.result):
        sys.stderr.write("找不到 --pdf 或 --result 指定的文件\n")
        return 3
    with open(a.result, encoding="utf-8") as f:
        result = json.load(f)
    backend, pages = None, None
    for fn in (ex.extract_pymupdf, ex.extract_pypdf, ex.extract_pdfplumber, ex.extract_pdftotext, ex.extract_builtin):
        try:
            backend, pages = fn(a.pdf)
            break
        except ex.Encrypted:
            sys.stderr.write("PDF 已加密，无法独立复核\n")
            return 3
        except Exception:
            continue
    if pages is None:
        sys.stderr.write("无法抽取 PDF 文本\n")
        return 3
    for pg in pages:
        pg.setdefault("blocks", [])
        for i, b in enumerate(pg["blocks"]):
            b.setdefault("flags", [])
            b.setdefault("id", "P%d_%d" % (pg["page"], i))
        pg.setdefault("layout", "unknown")
    _, by_page = cb.load_pages_from_pages(pages)
    fails, total = [], 0

    def check(text, page, label, kind):
        nonlocal total
        total += 1
        v = cb.verify_text(text, page, by_page, None, kind, auto_repair=False)
        ok = bool(v["hits"]) and page in v["hits"]
        if not ok:
            fails.append({"item": label, "claimed_page": page, "found_on_pages": v["hits"],
                          "problem": "not_found" if not v["hits"] else "page_mismatch", "text": text[:80]})
        return ok

    for n in result.get("notes") or []:
        an = n.get("anchor") or {}
        check(an.get("quote") or "", an.get("page"), "note %s" % n.get("id"), "quote")
    for s in result.get("sections") or []:
        check(s.get("title_verbatim") or "", s.get("page_start"), "section %s" % (s.get("order"),), "heading")
    to = result.get("task_output")
    for it in (to.get("items") if isinstance(to, dict) else None) or []:
        if it.get("quote"):
            check(it["quote"], it.get("page"), "task_output %s" % it.get("item_id"), "quote")
    claimed = (result.get("evidence") or {})
    summary = {"backend": backend, "checked": total, "passed": total - len(fails), "failed": len(fails),
               "claimed_by_result": {"anchors": "%s/%s" % (claimed.get("anchors_verified"), claimed.get("anchors_total")),
                                     "headings": "%s/%s" % (claimed.get("headings_verified"), claimed.get("headings_total"))},
               "fails": fails}
    if a.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print("独立复核  后端=%s  共 %d 项  通过 %d  未通过 %d" % (backend, total, total - len(fails), len(fails)))
        print("result.json 自称：引文 %s，标题 %s" % (summary["claimed_by_result"]["anchors"], summary["claimed_by_result"]["headings"]))
        for x in fails:
            print("  ✗ %-18s 第 %s 页  %s  「%s」  实际命中页: %s" % (x["item"], x["claimed_page"], x["problem"],
                                                                x["text"], x["found_on_pages"]))
        if not fails:
            print("  ✓ 全部引文与标题都能按页码在原文逐字找到")
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
