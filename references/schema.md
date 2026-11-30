# 字段字典与锚点格式

本文件定义 `notes.json` 的字段。`check_and_build.py` 按此校验并组装 `result.json`。

## 目录
1. 顶层结构
2. notes[]：单条笔记
3. anchor：来源锚点
4. paper_card：论文卡片
5. sections[]：章节
6. not_reported / conflicts / uncertainties
7. 问答类任务的 answers.json
8. 输出 result.json 的字段

## 1. 顶层结构

```json
{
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

## 7. 问答类任务的 answers.json（可选）

案例若要求回答具体问题，另写 `--answers work/answers.json`：

```json
{"answers": [{"question_id": "Q1", "question": "……", "answer": "……", "note_ids": ["N03"],
              "status": "answered", "reason": null}]}
```

`status` 为 `answered` / `cannot_determine` / `not_reported`；后两者在 `reason` 里写原因与查过的位置。

## 8. 输出 result.json 的字段

| 字段 | 内容 |
|-|-|
| `schema`, `case_id`, `input_id`, `status`, `status_reason` | 输入标识与运行状态 |
| `paper` | 题名、作者、出处、语言、页数、来源文件、解析后端 |
| `sections`, `paper_card`, `notes` | 主结果；每条都带 `anchor.verified_pages` |
| `search_index`, `alias_map` | 脚本生成的检索索引：术语/别名 → 笔记 id；别名 → 规范术语 |
| `not_reported`, `conflicts`, `uncertainties` | 证据与边界 |
| `evidence` | 来源文件、抽取概况、锚点与标题的核验计数、六类字段覆盖表 |
| `validation` | error/warning 数、哪些是机器判定、哪些需人工确认 |
| `contract_fields`, `unmapped_contract_fields` | 案例输出契约的每个字段及其取值；无法映射的契约字段名列于此，需写入 `work/contract_extra.json` 后重跑 |
| `changes` | 取自 `work/changes.jsonl` 的变更记录 |
| `run` | 生成时间与工具版本 |

同目录另有：`notes.md`（给人读的笔记）、`validation_report.json`（逐条问题）、`outline.json`（抽取得到的章节大纲，用于独立复核章节切分）。
