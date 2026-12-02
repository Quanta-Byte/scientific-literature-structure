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
    report["materials"] = materials(report["files"], report["material_refs"], root)
    res = "environment/resources.yaml"
    if os.path.exists(res):
        with open(res, encoding="utf-8", errors="replace") as f:
            report["resources_yaml_head"] = f.read()[:1500]

    task_text = "\n".join(str(v) for _, v in hits["task"])
    if report["task_md"].get("head"):
        task_text += "\n" + report["task_md"]["head"]
    report["task_types"] = task_types(task_text)

    report["next_step"] = ("完整阅读 task.md 与 output_contract 指向的任何文件；材料以实际文件为准，不按标签猜测内容。"
                          "识别结果只是关键词命中，以 task.md 原文为准。")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


TYPE_RULES = [
    # (类型, task_output.json 的 type, 关键词, 本 Skill 对应的做法)
    ("translation", "translation", r"翻译|译文|translate|translation",
     "逐句/逐段翻译写入 work/task_output.json（type=translation），每条带 page + 原文 quote；术语保留原文并统一"),
    ("verification", "verification", r"核验|核实|核对|验证.*(说法|结论|是否)|判断.*是否|verify|fact[- ]?check|validate",
     "每条待核验说法写入 work/task_output.json（type=verification）：status=supported|contradicted|not_reported + 证据引文与页码"),
    ("extraction", "extraction", r"提取|抽取|抽出|列出.*(参数|字段|指标)|extract",
     "提取结果写入 work/task_output.json（type=extraction），每条带 page + quote；原文没有的写 not_reported，不补默认值"),
    ("answers", "answers", r"问答|回答|回答以下|简答|解答|问[:：]|question|answer",
     "逐题作答写入 work/task_output.json（type=answers），每条 answer 后面跟 page + quote + note_ids"),
]


def task_types(text):
    """从任务说明里识别任务类型。可多选；识别不到时按“结构化笔记”处理。"""
    found = []
    for name, ttype, pat, how in TYPE_RULES:
        m = re.search(pat, text, re.I)
        if m:
            found.append({"type": name, "task_output_type": ttype, "evidence": m.group(0), "how": how})
    return {
        "detected": found,
        "notes_always_required": True,
        "advice": ("任务同时包含 %s；notes.json 的章节总结/论文卡片/知识点照常完成，任务输出另写 work/task_output.json。"
                   % " + ".join(x["type"] for x in found)) if found else
                  ("未识别出翻译/核验/提取/问答字样：按“文献总结与结构化笔记”完成 notes.json 即可；"
                   "若 task.md 另有要求，以其原文为准并对照 output_contract 逐字段核对。"),
        "contract_note": "output_contract 里出现、而本 Skill 产物没有同名字段的，由 check_and_build.py 按契约映射自动填入；"
                         "提交前用 result.json 逐字段对照 output_contract，缺的字段补齐，不要留空壳。",
    }


def materials(files, refs, root):
    pdfs = [n for n, _ in files if n.lower().endswith(".pdf")]
    for p, v in refs:
        if isinstance(v, str) and v.lower().endswith(".pdf"):
            name = os.path.basename(v.replace("\\", "/"))
            if name and name not in pdfs:
                pdfs.append(name)
    others = [n for n, _ in files if n.lower().endswith(MATERIAL_EXT) and not n.lower().endswith(".pdf")]
    return {"pdf_count": len(pdfs), "pdfs": pdfs, "other_materials": others[:20],
            "advice": ("多篇材料：每篇各建一个工作目录（work/<论文名>/）分别抽取与校验，"
                       "再用 scripts/compare_cards.py 把论文卡片并排比较" if len(pdfs) > 1 else
                       "单篇材料：按 SKILL.md 标准流程处理" if len(pdfs) == 1 else
                       "输入目录里没有 PDF：确认材料是否为文本/Office 文件，或路径是否在 case.json 的字段里给出")}


if __name__ == "__main__":
    raise SystemExit(main())
