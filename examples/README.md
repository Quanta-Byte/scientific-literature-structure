# 示例：一次完整运行

本目录是在一篇**公开论文**（arXiv 1706.03762v7，*Attention Is All You Need*）上按 `SKILL.md` 流程实际运行得到的文件，仅用于说明输入、中间稿与产出的形态，**不是任何评测案例的答案**。论文 PDF 不随附。

| 文件 | 来源 | 说明 |
|---|---|---|
| `case.json` | 示例输入 | 模拟的案例描述：`case_id`、任务、材料路径、输出契约 |
| `notes.json` | 步骤 3 的产出 | 模型/人工撰写的章节笔记与论文卡片，是校验脚本的输入；每个引文、页码、标题都对应原文 |
| `result.json` | 步骤 4 的产出 | 脚本校验通过后生成的最终结果，含 `case_id`、契约字段、证据、校验信息 |
| `notes.md` | 步骤 4 的产出 | 由 `result.json` 渲染的可读笔记 |
| `validation_report.json` | 步骤 4 的产出 | 校验明细（0 error / 0 warning，六类信息均已记录） |

## 复现命令

```bash
python scripts/extract_pdf.py paper.pdf --work work --case case.json --partial-result out
python scripts/check_and_build.py --work work --out out --case case.json
```

## 看点

- `notes.json` 中每条笔记的 `anchors` 都是**逐字引文 + 页码**；`check_and_build.py` 会回到原文逐条核对，错一个字符即报错。
- `result.json` 的 `evidence` 区记录锚点命中数（10/10）与标题命中数（7/7）；`sections` 按论文自身顺序排列，标题为原文逐字。
- `contract_fields` 区是按 `case.json` 的 `output_contract` 自动映射出的字段，`unmapped_contract_fields` 为空。
- 论文内部的一处数字不一致（英法 big 模型 BLEU：摘要与表 2 为 41.8，正文 6.1 节为 41.0）记录在 `conflicts`，而不是被静默改写。
