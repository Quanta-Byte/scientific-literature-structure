#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""查看一个科研阅读案例的输入：case.json 的结构、材料文件、任务说明与输出契约。

用法:
  python3 inspect_case.py [--case /input/case.json] [--task /input/task.md] [--root /input]

只读，不修改任何文件。打印内容做了截断，完整内容请自行打开原文件。
"""
import argparse
import json
import os
import re

TRUNC = 220
MATERIAL_EXT = (".pdf", ".docx", ".doc", ".txt", ".md", ".html", ".htm", ".xml", ".json", ".csv", ".xlsx")
TASK_KEY = re.compile(r"task|question|instruction|prompt|require|ask|query|问题|任务|要求|说明", re.I)
ID_KEY = re.compile(r"^(case_?id|input_?id|id|instance_?id|sample_?id)$", re.I)
CONTRACT_KEY = re.compile(r"contract|schema|output|response|deliver|answer_format", re.I)
MATERIAL_KEY = re.compile(r"pdf|paper|file|material|document|source|path|attachment|input|url", re.I)


def short(v, n=TRUNC):
    s = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
    s = s.replace("\n", "⏎")
    return s if len(s) <= n else s[:n] + " …(+%d)" % (len(s) - n)


def walk(obj, path="", depth=0, out=None, hits=None):
    """输出结构树，并收集命中的键。"""
    if out is None:
        out, hits = [], {"id": [], "contract": [], "task": [], "material": []}
    if isinstance(obj, dict):
        for k, v in obj.items():
            p = "%s.%s" % (path, k) if path else k
            if ID_KEY.match(k):
                hits["id"].append((p, v))
            if CONTRACT_KEY.search(k):
                hits["contract"].append((p, v))
            if TASK_KEY.search(k) and isinstance(v, (str, list, dict)):
                hits["task"].append((p, v))
            if MATERIAL_KEY.search(k) and isinstance(v, str):
                hits["material"].append((p, v))
            if isinstance(v, (dict, list)):
                out.append("%s%s: %s" % ("  " * depth, k, type(v).__name__))
                if depth < 4:
                    walk(v, p, depth + 1, out, hits)
            else:
                out.append("%s%s: %s" % ("  " * depth, k, short(v, 120)))
    elif isinstance(obj, list):
        out.append("%s[list len=%d]" % ("  " * depth, len(obj)))
        for i, v in enumerate(obj[:3]):
            if isinstance(v, (dict, list)):
                out.append("%s- [%d]" % ("  " * depth, i))
                walk(v, "%s[%d]" % (path, i), depth + 1, out, hits)
            else:
                out.append("%s- %s" % ("  " * depth, short(v, 120)))
        if len(obj) > 3:
            out.append("%s  …(+%d 项)" % ("  " * depth, len(obj) - 3))
    return out, hits


def list_files(root, limit=60):
    rows = []
    if not os.path.isdir(root):
        return rows
    for dp, dns, fns in os.walk(root):
        dns[:] = [d for d in dns if d not in (".git", "node_modules", "__pycache__")]
        for fn in sorted(fns):
            p = os.path.join(dp, fn)
            try:
                size = os.path.getsize(p)
            except OSError:
                size = -1
            rows.append((os.path.relpath(p, root).replace(os.sep, "/"), size))
            if len(rows) >= limit:
                rows.append(("…", -1))
                return rows
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--task", default=None, help="task.md 路径，默认取 case 同目录的 task.md")
    ap.add_argument("--root", default=None, help="列出材料文件的根目录，默认取 case 所在目录")
    a = ap.parse_args()

    report = {"case_path": a.case, "exists": os.path.exists(a.case)}
    if not report["exists"]:
        report["hint"] = "case.json 不存在；请列出输入目录确认实际文件名。"
        report["files"] = list_files(a.root or os.path.dirname(a.case) or ".")
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1

    with open(a.case, encoding="utf-8") as f:
        raw = f.read()
    try:
        case = json.loads(raw)
    except Exception as e:
        report["error"] = "case.json 不是合法 JSON: %s" % e
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1

    tree, hits = walk(case)
    report["case_bytes"] = len(raw)
    report["structure"] = tree
    report["case_id_candidates"] = [{"path": p, "value": v} for p, v in hits["id"]]
    report["output_contract"] = [{"path": p, "value": v} for p, v in hits["contract"]]
    report["task_fields"] = [{"path": p, "value": v} for p, v in hits["task"]]
    report["material_refs"] = [{"path": p, "value": v} for p, v in hits["material"]]
    report["string_leaf_top_keys"] = [k for k, v in case.items() if isinstance(v, str)]

    task_path = a.task or os.path.join(os.path.dirname(a.case) or ".", "task.md")
    report["task_md"] = {"path": task_path, "exists": os.path.exists(task_path)}
    if os.path.exists(task_path):
        with open(task_path, encoding="utf-8", errors="replace") as f:
            t = f.read()
        report["task_md"].update({"chars": len(t), "head": t[:600]})

    root = a.root or os.path.dirname(a.case) or "."
    report["files"] = list_files(root)
    res = "environment/resources.yaml"
    if os.path.exists(res):
        with open(res, encoding="utf-8", errors="replace") as f:
            report["resources_yaml_head"] = f.read()[:1500]

    print(json.dumps(report, ensure_ascii=False, indent=2))
    print("\n下一步：完整阅读 task.md 与 output_contract 指向的任何文件；材料以实际文件为准，不按标签猜测内容。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
