---
name: paper-structured-notes
description: 把一篇科研论文整理成“与原文章节对齐、六类字段齐全、每条笔记都能回链到原文页码与逐字引文”的结构化笔记（论文卡片 + 章节总结 + 知识点清单）。用于：文献总结、论文精读、章节总结、论文卡片、知识点提取、证据回链、基于论文的问答与核验；尤其用于输入为 case.json + task.md + 论文 PDF 的科研阅读任务。触发词：文献总结、结构化笔记、论文卡片、精读、总结这篇论文、带出处的阅读笔记、paper notes, literature notes, paper card。Use when asked to summarize a paper with traceable evidence.
---

# 论文结构化笔记（带可核验的来源回链）

给出论文 PDF，产出：按论文自身章节顺序的总结、六类字段的论文卡片、每条都带“页码 + 逐字引文 + 段落号”的笔记清单、检索索引，以及一份逐条回查的校验报告。

**核心约束：笔记里的每条 `quote` 与每个章节标题都必须是原文逐字片段，由脚本回查；查不到就是 error，不是“尽力而为”。**
不要凭记忆写论文内容，不要按通用摘要模板编章节，不要替作者裁决前后不一致的数值。

## 路径约定

- `SKILL_DIR`：本 SKILL.md 所在目录（脚本在 `$SKILL_DIR/scripts/`）。
- 评测环境：输入 `/input/case.json`、`/input/task.md`；工作目录 `/app/work`；输出目录 `/app/output`。其他环境用参数 `--work`、`--out`、`--case` 指定。
- 下文 `$W`=工作目录，`$O`=输出目录。Python 用 `python3`（不存在则用 `python`）。

## 流程（目标：≤ 25 次工具调用、≤ 10 分钟；全程把关键动作追加到 `$W/changes.jsonl`，每行一个 JSON：`{"step": "...", "action": "..."}`）

### 1. 看清输入（1 次调用）

```bash
python3 $SKILL_DIR/scripts/inspect_case.py --case /input/case.json --task /input/task.md
```

据输出确认三件事：① 材料是哪个文件（以实际文件为准，不按字段名猜内容）；② 任务要什么（总结 / 问答 / 翻译 / 提取 / 核验）；③ `output_contract` 列了哪些必须出现的字段。**完整读一遍 task.md**（脚本只打印开头）。若存在 `environment/resources.yaml` 或案例附带的契约文档（如 `execution-contract`、`interface-example`），读它们，输出格式以其为准。

### 2. 抽取正文并立刻落盘（1 次调用）

```bash
python3 $SKILL_DIR/scripts/extract_pdf.py <论文.pdf> --work $W --case /input/case.json --partial-result $O
```

读它的 JSON 输出，重点看：`outline`（章节大纲：页码、层级、角色）、`anomalies`（见下文“异常”）、`language`。这一步已写入一份 `partial` 状态的 `result.json`，之后每一步都只会在其基础上完善。

### 3. 分节阅读并写笔记（主要工作量，3–12 次调用）

- 阅读顺序：摘要 → 引言末段（贡献）→ 方法各节 → 结果 → 讨论 → 结论。打开 `$W/paper.md`，按 `===== PAGE n =====` 与 `##H` 标题定位；文件超过 4 万字符时分段读，不要一次读完。
- **引文直接从 `paper.md` 对应段落里逐字复制**（连同其中的数字、符号、引用编号）。不要手敲、不要润色。
- 按下面结构写 `$W/notes.json`（字段定义见 `references/schema.md`，写之前读它一次）：
  - `paper`：题名、作者、出处、年份、语言。
  - `sections`：按 `outline` 的顺序列章节，`title_verbatim` 逐字复制原标题（含编号），`page_start` 用大纲给的页码；每节写 `purpose`（要解决什么）、`summary`（做了什么、关键数值与条件）、`link_from_prev`（与上一节的承接）。
  - `notes`：每条 `{id, kind, claim, anchor:{page, quote, paragraph_id}}`，覆盖研究问题、数据、方法条件、发现、结论、局限；术语给 `term` 与 `aliases`。
  - `paper_card`：六个字段，每个条目用 `note_ids` 指向上面的笔记。
  - 原文没有的 → `not_reported`；前后不一致的 → `conflicts`；拿不准的 → `uncertainties`。
- 篇幅：常规论文 15–35 条笔记、8–15 个章节。单个文件不超过约 1.2 万字符，超了就拆成 `notes_1.json`（paper+sections）和 `notes_2.json`（notes），下一步用 `--notes` 传两份。
- 若任务要求回答具体问题，另写 `$W/answers.json`（格式见 schema.md 第 7 节）。

### 4. 校验、修复、组装（1–3 次调用）

```bash
python3 $SKILL_DIR/scripts/check_and_build.py --work $W --out $O --case /input/case.json \
    [--notes $W/notes_1.json $W/notes_2.json] [--answers $W/answers.json]
```

- 退出码 0：完成。退出码 2：按打印的 `issues` 修复（见下表），最多修 2 轮，每轮重跑本命令。
- 输出目录得到 `result.json`（含 `case_id`、`status`、主结果、`evidence`、`contract_fields`、不确定性、变更记录）、`notes.md`、`validation_report.json`、`outline.json`。
- `contract_fields_unmapped` 不为空：把案例契约要求的、脚本无法自动映射的字段写进 `$W/contract_extra.json`（`{"字段名": 取值}`）后重跑。契约对某个字段有特定形态要求（如只要一段文字概述）时，同样在该文件里按字段名给出，它的取值优先于自动映射。

| 报告项 | 含义 | 修法 |
|-|-|-|
| `E_QUOTE_NOT_FOUND` | 引文在原文找不到 | 回到 `paper.md` 逐字复制；报告会提示引文开头出现在哪一页 |
| `E_PAGE_MISMATCH` | 引文在别的页 | 把 `anchor.page` 改成报告给出的页，或换成原页的句子 |
| `E_HEADING_NOT_FOUND` / `E_HEADING_PAGE` | 章节标题不是原文或页码不对 | 逐字复制原标题、改正 `page_start` |
| `E_CARD_NO_EVIDENCE` | 卡片条目没有笔记支撑 | 补一条带锚点的笔记并在 `note_ids` 引用，或删掉该条 |
| `E_REF_ID` | 引用了不存在的笔记 id | 改成存在的 id |
| `W_SILENT_GAP` | 某字段为空且未声明 | 补笔记，或写入 `not_reported` |
| `W_NUMBERS` | claim 里的数值在证据页找不到 | 核对是否抄错数、单位换算是否成立；确认无误则在 `uncertainties` 说明 |

### 5. 收尾自查（不必额外调用，看第 4 步输出）

`anchors_verified` 与 `headings_verified` 均为 `n/n`；`coverage` 六项为 `recorded` 或 `not_reported`；`status` 与实际相符；`unmapped_contract_fields` 为空。若案例契约要求结果位于特定文件名或字段，把 `result.json` 中的 `contract_fields` 复制成契约要求的形态另存一份，并在 `changes.jsonl` 记录。

## 规则

- **先读实际材料再下笔**。文件名、领域标签、摘要都可能不准，以正文为准。
- **无法判断就不写成事实**。找不到的进 `not_reported`，拿不准的进 `uncertainties`，材料冲突的进 `conflicts` 并各留一条带锚点的笔记。
- **保留让结论成立的条件**：数据集、样本量、模型规模、评价指标、对比基线、子群体。写 `claim` 时带上这些条件词。
- **章节来自论文本身**：用 `outline` 的标题与顺序；大纲漏掉的标题按正文补，但 `title_verbatim` 必须是原文。
- **语言**：`claim`/`summary` 用任务要求的语言（未指定时与 task.md 一致）；术语、变量、数据集名保留原文；`quote` 始终是原文语言。
- **不编造**：不虚构页码、引文、数值、软件状态；不为“看起来完整”而填空。
- **预算**：模型请求与时间将尽时，立即执行第 4 步得到 `partial` 结果并落盘，再逐步补充。

## 异常处置（抽取输出 `anomalies` 的含义）

| 信号 | 处置 |
|-|-|
| `low_text_pages` / `scanned_or_image_only` | 有 OCR 工具就先 OCR 再重跑第 2 步；否则只对可读页做笔记，状态 `partial`，在 `uncertainties` 列出未覆盖页 |
| 退出码 3（`encrypted`） | 有密码先解密；无密码则 `cannot_determine`，说明受阻位置 |
| `backend_pypdf` / `backend_pdftotext` | 无版面信息：双栏顺序可能乱、标题靠正则；引文只取单栏内短句，章节以正文编号为准 |
| `few_headings` | 按正文人工划分章节，标题取原文文字 |
| `long_paper` | 按大纲精读关键节，其余写明“未细读”及原因 |
| `non_chinese` | 见“规则·语言” |
| 材料不是 PDF | 直接阅读；无 `pages.jsonl` 时不能机器回查，在 `anchor` 中用 `section` + `quote`，并在 `uncertainties` 声明 |

更多细节与已知限制见 `references/usage.md`；字段定义与示例见 `references/schema.md`；一次完整调用的输入、命令与输出见 `examples/`。

## 最小调用示例

输入：`paper.pdf`（任意有文本层的论文 PDF）。命令：

```bash
python3 scripts/extract_pdf.py paper.pdf --work work --partial-result output
# ……阅读 work/paper.md，写 work/notes.json……
python3 scripts/check_and_build.py --work work --out output
```

输出：`output/result.json`、`output/notes.md`、`output/validation_report.json`、`output/outline.json`。`examples/` 里有一份在公开论文上实际运行得到的笔记与结果，**仅作示意，不是任何评测案例的答案**。
