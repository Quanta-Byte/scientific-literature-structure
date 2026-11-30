# 结构化笔记：Attention Is All You Need

> 状态：success — 自测：结构化笔记与校验。

## 论文卡片

- **研究问题**
  - 能否去掉循环结构，仅用注意力建立全局依赖并保持/提升翻译质量？ `N01 N02`
- **数据**
  - WMT 2014 英德（约 450 万句对）与英法（3600 万句对） `N03 N04`
- **方法条件**
  - Adam(0.9, 0.98, 1e-9) + 4000 步 warmup；英法任务用 word-piece 词表 32000 `N05 N04`
- **主要发现**
  - 英德 28.4 BLEU，比已有最好结果（含集成）高 2 BLEU 以上 `N06`
  - 英法任务结果（见笔记） `N07`
- **结论**
  - Transformer 以远少于此前模型的训练时间达到新的最好翻译质量 `N08`
- **局限**
  - 仅在文本翻译任务上验证；其他模态、更大输出词表等留作未来工作 `N09`

## 章节（按论文自身顺序）

1. **Abstract**（第 1 页，abstract）
   - 目的：概述问题、方案与主要结果。
   - 内容：提出仅基于注意力的 Transformer，两个翻译任务上质量更好、更可并行、训练更省时。
2. **1 Introduction**（第 2 页，introduction）
   - 目的：说明循环网络的串行约束与注意力的现状。
   - 承接：承接摘要给出的结论，交代动机。
   - 内容：循环网络的计算不可并行；已有注意力多与循环网络结合；本文提出完全基于注意力的 Transformer。
3. **2 Background**（第 2 页，introduction）
   - 目的：说明减少串行计算的已有工作。
   - 承接：由动机转向与本工作最接近的几类模型。
   - 内容：Extended Neural GPU、ByteNet、ConvS2S 以卷积并行计算，但依赖距离仍随间隔增长。
4. **3 Model Architecture**（第 2 页，methods）
   - 目的：给出编码器—解码器结构与注意力、前馈、位置编码的设计。
   - 承接：背景说明“为什么要换一种结构”，本节给出该结构。
   - 内容：编码器和解码器各由 N=6 层堆叠；多头自注意力；残差连接与层归一化；正弦位置编码。
5. **5 Training**（第 7 页，methods）
   - 目的：说明数据、硬件、优化器与正则化设置。
   - 承接：结构确定后，说明让它训练成立的前提条件。
   - 内容：WMT 2014 英德 450 万句对、英法 3600 万句对；Adam + warmup；dropout 与 label smoothing。
6. **6 Results**（第 8 页，results）
   - 目的：报告机器翻译、模型变体与句法分析结果。
   - 承接：在训练设置下得到的实验结果。
   - 内容：big 模型英德 28.4 BLEU、英法 41.8 BLEU，均超过此前最好结果；注意头数过多或过少都会掉点。
7. **7 Conclusion**（第 10 页，conclusion）
   - 目的：总结贡献并指出未来方向。
   - 承接：由结果收束为结论与后续方向。
   - 内容：首个完全基于注意力的序列转换模型；未来计划扩展到文本以外的模态等。

## 笔记（每条可回链原文）

- **N01** [research_question] 循环网络的计算沿序列位置串行展开，无法在训练样本内部并行，这是作者要解决的核心约束。
  - 位置：第 2 页 段落 P2_2
  - 原文：「The fundamental constraint of sequential computation, however, remains.」
- **N02** [research_question] 作者提出 Transformer：完全去掉循环结构，只靠注意力机制建立输入与输出之间的全局依赖。
  - 位置：第 2 页 段落 P2_4
  - 原文：「In this work we propose the Transformer, a model architecture eschewing recurrence and instead relying entirely on an attention mechanism to draw global dependencies between input and output.」
- **N03** [method_condition] 英德翻译任务使用 WMT 2014 数据集，约 450 万句对；句对按近似长度分批。
  - 位置：第 7 页 段落 P7_6
  - 原文：「We trained on the standard WMT 2014 English-German dataset consisting of about 4.5 million sentence pairs.」
- **N04** [data] 英法翻译任务使用 WMT 2014 数据集，包含 3600 万句对，并把词表限制为 32000 个 word-piece。
  - 位置：第 7 页 段落 P7_6
  - 原文：「we used the significantly larger WMT 2014 English-French dataset consisting of 36M sentences and split tokens into a 32000 word-piece vocabulary [38].」
- **N05** [method_condition] 优化器为 Adam，β1=0.9、β2=0.98、ε=1e-9；学习率先线性 warmup 4000 步再按步数的平方根倒数衰减。
  - 位置：第 7 页 段落 P7_10
  - 原文：「We used the Adam optimizer [20] with β1 = 0.9, β2 = 0.98 and ε = 10−9.」
- **N06** [finding] 在 WMT 2014 英德任务上取得 28.4 BLEU，比包括集成模型在内的已有最好结果高出 2 BLEU 以上。
  - 位置：第 1 页 段落 P1_15
  - 原文：「Our model achieves 28.4 BLEU on the WMT 2014 Englishto-German translation task, improving over the existing best results, including ensembles, by over 2 BLEU.」
- **N07** [finding] 英法任务上 big 模型在 8 块 GPU 上训练 3.5 天后取得 41.8 BLEU，为新的单模型最好成绩。
  - 位置：第 1 页 段落 P1_15
  - 原文：「On the WMT 2014 English-to-French translation task, our model establishes a new single-model state-of-the-art BLEU score of 41.8 after training for 3.5 days on eight GPUs, a small fraction of the training costs of the best models from the literature.」
- **N08** [conclusion] Transformer 是首个完全基于注意力的序列转换模型，在两项翻译任务上以远少于之前的训练时间达到新的最好水平。
  - 位置：第 10 页 段落 P10_6
  - 原文：「In this work, we presented the Transformer, the first sequence transduction model based entirely on attention, replacing the recurrent layers most commonly used in encoder-decoder architectures with multi-headed self-attention.」
- **N09** [limitation] 作者把“扩展到文本以外的输入输出模态”等列为未来工作，即本文仅在文本翻译任务上验证。
  - 位置：第 10 页 
  - 原文：「We plan to extend the Transformer to problems involving input and output modalities other than text and to investigate local, restricted attention mechanisms to efficiently handle large inputs and outputs such as images, audio and video.」
- **N10** [finding] 正文 6.1 节称英法任务上 big 模型取得 41.0 BLEU，低于 1/4 的此前训练成本。
  - 位置：第 8 页 段落 P8_17
  - 原文：「our big model achieves a BLEU score of 41.0, outperforming all of the previously published single models, at less than 1/4 the training cost of the previous state-of-the-art model.」

## 材料冲突

- 英法 big 模型的 BLEU：摘要与表 2 为 41.8，正文 6.1 节为 41.0（N07 N10）

## 校验

- error: 0，warning: 0（详见 validation_report.json）
