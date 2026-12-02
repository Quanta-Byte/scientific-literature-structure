# 示例：一次完整运行（附“错误注入”与“引文自愈”对照）

本目录是在一篇**公开论文**（arXiv 1706.03762v7，*Attention Is All You Need*，15 页）上按 `SKILL.md` 流程实际运行得到的文件，仅用于说明输入、笔记与产出的形态，**不是任何评测案例的答案**。论文 PDF 不随附。

| 文件 | 来源 | 说明 |
|---|---|---|
| `case.json` | 示例输入 | 模拟的案例描述：`case_id`、任务、材料路径、输出契约 |
| `notes.json` | 步骤 3 的产出 | 模型/人工撰写的章节笔记与论文卡片，是校验脚本的输入：10 条笔记、7 个章节 |
| `result.json` | 步骤 4 的产出 | 校验通过后的最终结果：`case_id`、契约字段、证据、校验信息 |
| `notes.md` | 步骤 4 的产出 | 由 `result.json` 渲染的可读笔记 |
| `validation_report.json` | 步骤 4 的产出 | 校验明细：0 error / 0 warning / 0 自动校正，六类字段均已记录 |
| `verify_output.txt` | 步骤 5 的产出 | `verify_result.py` 的输出：只凭 PDF 与 `result.json` 独立复核，17 项全部通过 |
| `injected_errors/` | 对照样例 | 在 `notes.json` 里故意改坏 4 处后的笔记与校验报告 |
| `self_healed/` | 对照样例 | 故意改出 5 处“转写出入”后的笔记与校验报告 |

## 复现命令

```bash
python3 scripts/extract_pdf.py paper.pdf --work work --case case.json --partial-result out
# ……阅读 work/paper.md，把笔记写成 work/notes.json……
python3 scripts/check_and_build.py --work work --out out --case case.json
python3 scripts/verify_result.py --pdf paper.pdf --result out/result.json

# 对照样例：把对应的 notes.json 换进去再校验（同一份 work/paper.md）
python3 scripts/check_and_build.py --work work --out out_errors --case case.json --notes examples/injected_errors/notes.json
python3 scripts/check_and_build.py --work work --out out_healed --case case.json --notes examples/self_healed/notes.json
```

## 看点

**正常运行**：`result.json` 的 `evidence` 记录引文 10/10、标题 7/7 命中；`sections` 按论文自身顺序、标题为原文逐字；`contract_fields` 按 `case.json` 的 `output_contract` 自动映射，`unmapped_contract_fields` 为空。论文内部的一处数字不一致（英法 big 模型 BLEU：摘要与表 2 为 41.8，正文 6.1 节为 41.0）记在 `conflicts`，没有被静默统一。

**`injected_errors/`——拦住了什么**（故意改坏 4 处，得到 3 个 error）：

| 注入的错误 | 结果 |
|---|---|
| N01 的页码 2 记成 3 | 自动改正页码，`I_AUTOFIX_PAGE` 留痕 |
| N02 的引文被换了说法 | **`E_QUOTE_NOT_FOUND`** |
| 章节标题 `3 Model Architecture` 改成 `3 Model Design` | **`E_HEADING_NOT_FOUND`** |
| 卡片 `findings` 加了一条没有笔记支撑的结论 | **`E_CARD_NO_EVIDENCE`** |

**`self_healed/`——自动校正了什么**（故意改出 5 处转写出入，最终 0 error）：

| 注入的转写出入 | 结果 |
|---|---|
| N01 引文 1 个字母写错（`Xundamental`） | 换回原文片段，重合度 0.98 |
| N03 引文句中漏了 `the standard WMT` | 换回完整原句，重合度 1.00 |
| N04 引文整句去掉标点 | 换回带标点的原句，重合度 0.98 |
| N05 页码 7 记成 9 | 改正页码 |
| 章节标题 `3 Model Architecture` 掉了一个字母 | 换回原标题，重合度 0.89 |

两份报告对照着看：**改了说法、换了词的，仍然报错**；只是抄写层面出入的，自动换回原文，并在 `auto_repairs` 里留下“原来写的 → 换成的”。

## 这些示例说明什么、不说明什么

- 说明：校验脚本确实回到原文逐条核对，引文与标题不逐字、卡片没有支撑时会被拦下；自动校正的边界划在“转写层”，并有留痕。
- 不说明：`claim` 对原文的概括是否忠实——脚本只能证明“这句话在原文、在这一页”，概括质量仍需人工对照引文确认。
- 不说明：在其他论文、其他版式的 PDF 上的表现；本示例是单栏英文预印本，PyMuPDF 后端。
