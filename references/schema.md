# 字段字典与锚点格式

本文件定义 `notes.json` 的字段。`check_and_build.py` 按此校验并组装 `result.json`。

## 目录
1. 顶层结构
2. notes[]：单条笔记
3. anchor：来源锚点
4. paper_card：论文卡片
5. sections[]：章节
6. not_reported / conflicts / uncertainties
7. 任务输出 task_output.json（问答 / 翻译 / 提取 / 核验）
8. 自动校正（引文自愈）的留痕
9. 输出 result.json 的字段

## 1. 顶层结构

```json
{
  "overview": "3–5 句全文概述（可选）：研究什么、怎么做、最主要的一两个结果、适用边界",
  "paper": {"title": "", "authors": "", "venue": "", "year": "", "doi": "", "language": "zh|en|mixed"},
  "status": "success | partial | cannot_determine | refused",
  "status_reason": "非 success 时必填：原因与可人工接管的位置",
  "paper_card": {},
  "sections": [],
  "notes": [],
  "not_reported": [],
  "conflicts": [],
  "uncertainties": []
}
```

- `status` 取值：`success`（全部完成并通过校验）/ `partial`（部分完成，写明缺什么）/ `cannot_determine`（材料不足以回答）/ `refused`（不应回答并说明原因）。省略时由校验结果决定。
- `overview` 只是导语：其中出现的说法必须能在 `notes` 里找到对应条目，不引入没有笔记支撑的新结论。
- 单个文件写不下时可拆成多份（如 `notes_1.json` 写 paper/sections，`notes_2.json` 写 notes），用 `--notes a b` 传入；列表字段自动拼接。

## 2. notes[]：单条笔记

| 字段 | 必需 | 说明 |
|-|-|-|
| `id` | 是 | 稳定编号，如 `N01`。卡片、章节、答案都用它引用 |
| `kind` | 是 | `research_question` / `data` / `method_condition` / `finding` / `conclusion` / `limitation` / `definition` / `context` |
| `claim` | 是 | 用一两句话陈述这条笔记。其中出现的数值必须能在证据页找到（脚本按数值等价比较） |
| `anchor` | 是 | 见第 3 节 |
| `term` | 否 | 本条涉及的核心术语（规范写法），进入检索索引 |
| `aliases` | 否 | 同义/缩写/中英对照，如 `["大语言模型", "LLM"]`，用于把不同说法归并到同一术语 |
| `confidence` | 否 | `high` / `medium` / `low`。转写可能有出入、或原文表述模糊时降低 |
| `conditions` | 否 | 让该结论成立的前提（数据集、模型规模、评价指标、子样本等），是“留得住”的关键 |

写作规则：
- 一条笔记只记一件事；相近但页码不同的内容拆成多条，不要合并成没有锚点的概括。
- 不要写“论文提出了一种新方法”这类没有信息量的条目。
- 局限（limitation）既包括作者自述的不足与未来工作，也包括任务要求的“未报告”项——后者放进 `not_reported`。

## 3. anchor：来源锚点

```json
"anchor": {"page": 7, "quote": "We used the Adam optimizer [20] with β1 = 0.9, β2 = 0.98 and ε = 10−9.", "paragraph_id": "P7_10"}
```

| 字段 | 必需 | 说明 |
|-|-|-|
| `page` | 是 | PDF 物理页码（从 1 起，按文件页序，不是论文印刷页码） |
| `quote` | 是 | 该页原文的**逐字连续片段**，15–300 字符。不改写、不翻译、不省略中间文字；含数字、变量、条件词的那一句最好 |
| `paragraph_id` | 建议 | `paper.md` 中方括号里的段落号 `P页_序`，给出段落级定位 |
| `figure_or_table` | 否 | 当证据在图表中，写图表编号，如 `"Table 2"`；引文可取图表题注 |
| `equation` | 否 | 证据为公式时写公式编号，如 `"(3)"` |

脚本的判定：`quote` 归一化后（忽略大小写、空白与连字符）必须能在 `page` 指定的页命中；命中别的页会报 `E_PAGE_MISMATCH`。标题同理（`title_verbatim` 必须在 `page_start` 命中）。

归一化忽略大小写、空白与各类连字符，所以换行、断词连字符、全半角差异不算转写出入。除此之外的出入（错字、漏词、去标点、页码记错）由脚本尝试自动校正，见第 8 节；换了说法的改写一律 `E_QUOTE_NOT_FOUND`。

## 4. paper_card：论文卡片（六个字段，可跨论文并排比较）

```json
"paper_card": {
  "research_questions": [{"text": "……", "note_ids": ["N01", "N02"]}],
  "data":                [{"text": "……", "note_ids": ["N03"]}],
  "method_conditions":   [{"text": "……", "note_ids": ["N05"]}],
  "findings":            [{"text": "……", "note_ids": ["N06"]}],
  "conclusions":         [{"text": "……", "note_ids": ["N08"]}],
  "limitations":         [{"text": "……", "note_ids": ["N09"]}]
}
```

每个条目必须通过 `note_ids` 指向带锚点的笔记（否则 `E_CARD_NO_EVIDENCE`）。某字段原文确实没有时留空数组，并在 `not_reported` 中声明。

## 5. sections[]：章节（按论文自身顺序）

| 字段 | 必需 | 说明 |
|-|-|-|
| `order` | 是 | 从 1 起，按论文出现顺序 |
| `title_verbatim` | 是 | 原标题逐字复制（含编号，如 `"3 Model Architecture"`） |
| `page_start` | 是 | 标题所在页 |
| `role` | 是 | `title` / `abstract` / `introduction` / `methods` / `results` / `discussion` / `conclusion` / `references` / `other` |
| `purpose` | 是 | 这一节要解决/说明什么（一句话） |
| `summary` | 是 | 这一节实际做了什么、得到了什么（含关键数值与条件） |
| `link_from_prev` | 第一节可为空 | 与上一节的承接关系（一句话） |
| `note_ids` | 否 | 属于该节的笔记 |
| `paragraph_id` | 否 | 标题所在段落号 |

一级与二级章节都要列（三级及以下可并入其父节）；参考文献、附录若未细读，写明 `summary` 为“未细读”并说明原因。

## 6. not_reported / conflicts / uncertainties

```json
"not_reported": [{"item": "局限", "checked_in": "Conclusion 全节、Discussion 第 3 段", "note": "原文未陈述任何局限性"}],
"conflicts":     [{"description": "摘要称 41.8，正文 6.1 节称 41.0", "note_ids": ["N07", "N10"]}],
"uncertainties": [{"item": "……", "reason": "扫描页 OCR 可能出错 / 图表数值只能近似读取"}]
```

- `not_reported` 的 `item` 使用卡片字段的中文名之一：研究问题 / 数据 / 方法条件 / 主要发现 / 结论 / 局限。声明后该项在覆盖表中记为 `not_reported`，而不是 `missing`。
- “无法判断”不写成事实：拿不准的内容放进 `uncertainties`，不要写进 `claim`。

## 7. 任务输出 task_output.json（问答 / 翻译 / 提取 / 核验，可选）

案例除了“结构化笔记”之外还要求回答问题、翻译、提取字段或核验说法时，另写 `work/task_output.json`，用 `--task-output` 传入。结果进入 `result.json` 的 `task_output`（问答类同时写入 `answers`），并生成 `notes.md` 最前面的“任务输出”一节。

```json
{"type": "answers",
 "items": [{"item_id": "Q1", "question": "原文的问题", "answer": "回答", "page": 7,
            "quote": "该页原文逐字片段", "note_ids": ["N05"], "status": "answered", "reason": null}]}
```

| 字段 | 必需 | 说明 |
|-|-|-|
| `type` | 是 | `answers`（问答）/ `translation`（翻译）/ `extraction`（提取）/ `verification`（核验） |
| `item_id` | 是 | 条目编号，与任务里的问题/句段/字段一一对应 |
| `question` | 是 | 任务原文的问题、待译句段、待提取字段名或待核验的说法 |
| `answer` | 是 | 答案 / 译文 / 提取值 / 核验结论 |
| `page` + `quote` | 二选一至少 | 证据页与该页原文逐字片段；`quote` 的校验与回链规则和笔记完全相同 |
| `note_ids` | 二选一至少 | 也可改为引用已有笔记；两者都没有时 `W_TASK_NO_EVIDENCE` |
| `status` | 否 | 见下表；`answered` 等价于“已给出答案”，缺省即此值 |
| `reason` | 否 | 未回答、原文没有、原文冲突时写原因与查过的位置 |

`status` 的取值按类型：

| 类型 | 可取值 |
|-|-|
| 问答 `answers` | `answered` / `cannot_determine` / `not_reported` |
| 核验 `verification` | `supported`（原文支持）/ `contradicted`（原文与之矛盾）/ `not_reported`（原文未提及） |
| 提取 `extraction` | `extracted` / `not_reported` |
| 翻译 `translation` | `translated`（一般可省略） |

机器判定与人工确认的分工：`quote` 能否回链、`note_ids` 是否存在、该答的是否答了，由脚本判定（`E_QUOTE_NOT_FOUND` / `E_REF_ID` / `E_TASK_OUTPUT`）；答案内容对不对、译文质量、核验结论是否恰当，脚本不管，必须由人对照原文确认。旧的 `--answers work/answers.json`（`{"answers":[…]}`）仍然可用，等价于 `type=answers`。

## 8. 自动校正（引文自愈）的留痕

`check_and_build.py` 默认开启自动校正（`--strict` 关闭）。只处理“转写层出入”，且必须在原文中**唯一定位**：

| 情况 | 脚本动作 | 留痕 |
|-|-|-|
| 引文逐字命中，但只在别的页 | 改正 `anchor.page` | `anchor.page_as_written`（原来写的页码） |
| 引文有错字、漏词、去标点等，重合度 ≥ 0.80 | 把 `quote` 换成原文逐字片段 | `anchor.quote_as_written`、`anchor.match: "fuzzy"` |
| 标题掉了字母等，重合度 ≥ 0.75，且编号相同 | 把 `title_verbatim` 换成原标题 | `title_as_written`、`match: "fuzzy"` |
| 标题逐字命中但页码不对 | 改正 `page_start` | `page_start_as_written` |

不会被自动校正、仍然报 error：换了说法的引文；章节编号写错（如 `9 Model Architecture`）；标题换成了别的词；在原文中出现多次而无法唯一定位。引文类校正后保留你原来的写法（`*_as_written`），结果里可追溯。

每条校正同时写入三处：`work/auto_repairs.json`、`result.json` 的 `evidence.auto_repairs`、`validation_report.json` 的 `auto_repairs`。每条形如 `{"id": "N01", "fix": "quote", "similarity": 0.98, "as_written": "你原来写的", "to": "原文片段"}`；`fix` 取 `page` / `quote` / `heading_page` / `heading_text`（章节的 `id` 是其 `order`，页码类校正的字段名是 `from` 而不是 `as_written`）。`status_reason` 追加“其中 n 处由脚本自动校正”；`notes.md` 校验段逐条列出校正前后。`I_AUTOFIX_*` 是 info 级，不计入 error/warning。完整样例见 `examples/self_healed/validation_report.json`。

| 字段 | 内容 |
|-|-|
| `schema`, `case_id`, `input_id`, `status`, `status_reason` | 输入标识与运行状态 |
| `paper` | 题名、作者、出处、语言、页数、来源文件、解析后端 |
| `overview` | 全文概述（`notes.json` 给了才有） |
| `sections`, `paper_card`, `notes` | 主结果；每条都带 `anchor.verified_pages` |
| `task_output`, `answers` | 任务输出（`--task-output` 给了才有）；每条带 `quote_verified` |
| `search_index`, `alias_map` | 脚本生成的检索索引：术语/别名 → 笔记 id；别名 → 规范术语 |
| `not_reported`, `conflicts`, `uncertainties` | 证据与边界 |
| `evidence` | 来源文件、抽取概况、锚点与标题的核验计数、六类字段覆盖表、`auto_repairs`（自动校正清单） |
| `validation` | error/warning 数、哪些是机器判定、哪些需人工确认 |
| `contract_fields`, `unmapped_contract_fields` | 案例输出契约的每个字段及其取值；无法映射的契约字段名列于此，需写入 `work/contract_extra.json` 后重跑 |
| `changes` | 取自 `work/changes.jsonl` 的变更记录 |
| `run` | 生成时间与工具版本 |

同目录另有：`notes.md`（给人读的笔记）、`validation_report.json`（逐条问题，含 `auto_repairs`）、`outline.json`（抽取得到的章节大纲，用于独立复核章节切分）。

`result.json` 可以交给 `scripts/verify_result.py` 做独立复核：只凭 PDF 与 `result.json` 重新抽取并逐条回查，不依赖工作目录。
