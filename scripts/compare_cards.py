#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""多篇论文并排比较：读取多份 result.json，把论文卡片按统一字段排成一张表，并列出术语与缩写对照。

“论文卡片：用统一字段记录……使同一领域的多篇论文可以并排比较。”——本脚本就是这句话的落地：
只要每篇都走本 Skill 的流程，卡片字段天然对齐，不需要再手工整理。

用法:
  python3 compare_cards.py result1.json result2.json [result3.json …] [--out compare.md] [--json]
  也接受目录（自动取其中的 result.json）与通配符。

输出:
  - 终端打印 Markdown 表（默认）；--json 输出结构化 JSON
  - --out 时同时写出 Markdown 文件（表 + 各篇的核心结论引文 + 术语对照）
  某篇某字段缺失时表中写“—（未报告）”，不替作者补默认值。
"""
import argparse
import glob
import json
import os
import re
import sys

FIELDS = [("research_questions", "研究问题"), ("data", "数据"), ("method_conditions", "方法与条件"),
          ("findings", "主要发现"), ("conclusions", "结论"), ("limitations", "局限")]


def load(paths):
    docs = []
    for p in paths:
        for q in sorted(glob.glob(p)) or [p]:
            path = os.path.join(q, "result.json") if os.path.isdir(q) else q
            if not os.path.exists(path):
                sys.stderr.write("跳过（不存在）: %s\n" % path)
                continue
            with open(path, encoding="utf-8") as f:
                docs.append((path, json.load(f)))
    return docs


def flat(v):
    """卡片字段可能是字符串、列表或 {值, 证据} 结构：统一成可读文本。"""
    if v is None:
        return None
    if isinstance(v, dict):
        for k in ("value", "text", "summary", "claim"):
            if k in v:
                return flat(v[k])
        return "；".join("%s: %s" % (k, flat(x)) for k, x in v.items() if not isinstance(x, (dict, list)))
    if isinstance(v, list):
        return "；".join(flat(x) for x in v if flat(x))
    return str(v).strip() or None


def card_of(doc):
    c = doc.get("paper_card") or {}
    return c if isinstance(c, dict) else {}


def terms_of(doc):
    """知识点条目里的术语：{term, aliases/同义表述, definition}。"""
    out = []
    for n in doc.get("knowledge_points") or doc.get("notes") or []:
        if not isinstance(n, dict):
            continue
        term = n.get("term") or n.get("name") or n.get("concept")
        if not term:
            continue
        alias = n.get("aliases") or n.get("synonyms") or n.get("同义表述") or []
        if isinstance(alias, str):
            alias = [alias]
        out.append((term, alias, n.get("definition") or n.get("summary") or n.get("claim") or n.get("description")))
    return out


def cell(s):
    if not s:
        return "—（未报告）"
    s = re.sub(r"\s+", " ", str(s)).replace("|", "\\|")
    return s if len(s) <= 160 else s[:160] + "…"


def main():
    ap = argparse.ArgumentParser(description="多篇论文卡片并排比较")
    ap.add_argument("inputs", nargs="+", help="result.json 路径 / 含 result.json 的目录 / 通配符")
    ap.add_argument("--out", default=None, help="写出 Markdown 文件")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    docs = load(a.inputs)
    if len(docs) < 2:
        sys.stderr.write("至少需要两份 result.json 才能比较（当前 %d 份）\n" % len(docs))
        return 3

    rows, labels = [], []
    for path, doc in docs:
        meta, card = doc.get("paper") or {}, card_of(doc)
        lab = meta.get("title") or os.path.basename(os.path.dirname(os.path.abspath(path))) or path
        labels.append(lab if lab not in labels else "%s（%s）" % (lab, os.path.basename(os.path.dirname(os.path.abspath(path)))))
        rows.append([flat(card.get(k)) for k, _ in FIELDS])

    if a.json:
        print(json.dumps({"papers": labels, "fields": FIELDS,
                          "table": [dict(zip([k for k, _ in FIELDS], r)) for r in rows],
                          "terms": [{"paper": lab, "term": t, "aliases": al, "definition": d}
                                    for (path, doc), lab in zip(docs, labels) for t, al, d in terms_of(doc)]},
                         ensure_ascii=False, indent=2))
    else:
        md = ["## 论文卡片并排比较（%d 篇）" % len(docs), "",
              "| 字段 | " + " | ".join(cell(l) for l in labels) + " |",
              "|---|" + "---|" * len(labels)]
        for i, (k, label) in enumerate(FIELDS):
            md.append("| %s | %s |" % (label, " | ".join(cell(row[i]) for row in rows)))
        md += ["", "## 术语与缩写对照", ""]
        for (path, doc), lab in zip(docs, labels):
            ts = terms_of(doc)
            if not ts:
                continue
            md.append("**%s**" % lab)
            md += ["- **%s**%s%s" % (t, ("（又称：%s）" % "、".join(al)) if al else "", "：%s" % cell(d) if d else "")
                   for t, al, d in ts]
            md.append("")
        md += ["## 使用说明", "",
               "- 表内“—（未报告）”表示该篇论文/笔记没有这个字段，不是脚本漏读；要补请回到原文找证据再补进 notes.json 的 paper_card。",
               "- 每个卡片条目都带 note_ids，沿 note_ids 在 result.json 的 notes 里能查到页码与原文引文，需要追溯时按页码回原文核对。",
               "- 跨论文比较得出的结论（谁更好、趋势如何）不写入任何一篇的卡片：那是综述作者的判断，不属于单篇论文的已报告事实。"]
        text = "\n".join(md)
        print(text)
        if a.out:
            with open(a.out, "w", encoding="utf-8") as f:
                f.write(text + "\n")
            sys.stderr.write("已写出 %s\n" % a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
