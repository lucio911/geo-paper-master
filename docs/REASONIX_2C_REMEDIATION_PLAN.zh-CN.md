# Geo Master Batch 2C-R 修复执行文档

## 1. 文档状态

- 执行对象：Reasonix
- 当前裁决：`CHANGES_REQUIRED`
- 当前阶段：Batch 2C-R，修复 Batch 2C 独立复审问题
- 禁止进入：Batch 2D、Stage 3、Stage 4/5
- 公开产品名称：Geo Master
- 现有 CLI/包名：暂时保留 `geo-paper-master`，本批次不做破坏性改名

## 2. 产品方向冻结

Geo Master 的首要目标是：

> 面向岩土工程科研学者的、证据可追溯的论文诊断、投稿准备、同行评审模拟和领域规则蒸馏 Skill。

“土木工程”不是无边界适用范围。交通、海洋、材料、人工智能等论文，只有研究对象或核心机制属于岩土工程时才进入 Geo Master。

后续领域路由至少包括：

1. 室内岩土试验；
2. 现场测试、勘察与监测；
3. 理论与解析研究；
4. FEM/FDM/DEM/MPM 数值模拟；
5. 隧道与地下工程；
6. 地基与基础；
7. 边坡、挡土结构与支护；
8. 动力岩土与液化；
9. 海洋岩土；
10. 岩石力学；
11. 环境岩土；
12. 岩土人工智能与数据驱动方法。

本批次只在 `SKILL.md`、README 和执行文档中冻结上述定位，不实现 Stage 3 语义规则包。

## 3. 修复前基线

已独立确认：

- `pytest`：71 passed；
- Coverage：97.39%；
- Ruff：通过；
- Mypy：通过；
- 16 份持久化 Schema 同步；
- Skill quick validation：通过；
- `git remote -v` 为空；
- 当前仓库尚无可靠的 tracked baseline，不能仅依赖 `git diff` 证明修改范围。

Reasonix 必须先增加本文件规定的攻击测试，并在未修复代码上运行，记录真实失败结果，再修改实现。不得把原 71 项测试通过解释为 2C-R 完成。

## 4. 必须修复的问题

### 4.1 参考文献标题

修复位置：

- `src/geo_paper_master/parser.py`
- `_plain_text_record`
- `_records_to_blocks` 中参考文献锚点识别

要求：

- 使用 `strip().casefold()` 识别标题；
- 至少支持 `References`、`REFERENCES`、`Bibliography`、`BIBLIOGRAPHY`、`参考文献`；
- 标题必须先被识别为参考文献区，条目中的 `[1]` 不得再次作为正文引文解析。

### 4.2 无编号作者—年份参考文献

当前解析器不能识别：

```text
Smith (2023) reported...
References
Smith, J. (2023). Article title. Journal.
```

改为参考文献区分组解析：

- 编号条目以 `[n]` 或 `n.` 开始；
- 作者—年份条目以作者文本和四位年份组合开始；
- 后续未检测到新条目起点的行，合并到当前条目；
- 无法可靠归并时产生 `REFERENCE_ENTRY_PARSE_INCONCLUSIVE`；
- 不得悄悄丢弃参考文献区中的非空文本；
- `ReferenceEntry.raw_text` 保存完整合并文本；
- anchor 指向条目首行；
- 保留 `author_key`、`year`、`year_suffix`、`doi` 和 `format_signature`。

### 4.3 统一参考文献身份

不得分别把同一条参考文献作为“编号文献”和“作者—年份文献”执行两次未引用检查。

实现内部统一身份：

```text
entry_identity = source_hash + anchor.locator + reference_key
```

处理原则：

- 数字键、作者—年份键、TeX 键只是同一 `ReferenceEntry` 的匹配入口；
- 任一入口成功匹配后，将对应 `entry_identity` 标记为已引用；
- 每个 `ReferenceEntry` 最多产生一条 `REFERENCE_NOT_CITED`；
- 重复编号和重复作者—年份键仍分别检查；
- A5 无后缀作者—年份引文遇多个带后缀条目时，继续输出 `AUTHOR_YEAR_MATCH_AMBIGUOUS`。

### 4.4 TeX citation key

本批次不扩展公开 Schema 枚举。

处理方式：

- `\cite{Smith2023}`、`\citep{Smith2023}`、`\citet{Smith2023}` 的原始键写入 `CitationOccurrence.reference_keys`；
- 对此类键使用现有 `citation_style="unknown"`；
- `\bibitem{Smith2023}` 的 `ReferenceEntry.reference_key` 必须保留 `Smith2023`；
- Sanity 对 `citation_style="unknown"` 使用原始 `reference_key` 映射；
- 不得将 `Smith2023` 强制转换成 `smith:2023` 后再匹配；
- 多键 `\cite{Smith2023,Jones2024}` 必须逐键拆分；
- `\cref{fig:a,fig:b}` 必须逐标签拆分和独立规范化；
- `fig:` 映射 Figure，`tab:`/`tbl:` 映射 Table；
- 未知命名空间继续输出 `TEX_CREF_UNKNOWN_NAMESPACE`。

### 4.5 数字方括号分类

删除“一律排除右括号或引号后方括号”的过宽逻辑。

至少区分：

- 明确正文数字引文；
- 数学索引、数组、向量和张量；
- 无法可靠判断的方括号表达。

必须满足：

```text
Prior evidence (validated)[1] supports this.  -> 引文
Prior evidence "confirmed"[2] supports this.  -> 引文
f(x)[1]                                      -> 数学索引
Matrix M [1,2]                               -> 非引文
Vector v [3]                                 -> 非引文
Tensor T [2-4]                               -> 非引文
```

对于真正无法可靠分类的表达：

- 不生成确定性引文；
- 添加带 anchor 的 `BRACKET_CITATION_AMBIGUOUS`；
- 后续 Sanity 输出 `INCONCLUSIVE/NOTE`；
- 不允许仅通过继续扩大字符黑名单修补。

### 4.6 PDF 图题分块

不得继续把整页单词合并成一个文本块。

使用 `pdfplumber.extract_words()` 的坐标：

1. 按 `top` 容差约 3 pt 聚合为文本行；
2. 同一行按 `x0` 排序；
3. 每行生成独立 block 和 bbox；
4. 在行级文本上执行 `_CAPTION_LINE`；
5. 图题首行建立 Figure/Table definition；
6. 图题续行可以保持普通段落，本批次不要求语义合并；
7. 多栏阅读顺序继续声明为 heuristic；
8. 图像占优页面继续降级为 `ocr_required`，不得执行 OCR。

必须覆盖“同一页先有正文、后有 Figure 1 图题”的真实布局。

### 4.7 Finding 原文证据

`ReviewFinding.excerpt` 不得再保存规则消息。

对可可靠定位的确定性 finding：

- `ReviewFinding.excerpt`：anchor 对应的真实稿件文本；
- `ReviewFinding.status="SUPPORTED"`；
- 第一条 `ClaimEvidence`：
  - `origin="manuscript"`；
  - `excerpt` 为真实稿件文本；
  - anchor 必须存在；
  - `support_status="supports"`；
- 第二条可选规则证据：
  - `origin="rule"`；
  - statement/excerpt 保存规则判断；
  - `support_status="supports"`；
- finding 的 claim/message 保存规则名称和判断说明；
- finding ID 公式保持不变；
- `RULES_VERSION` 不因文案变化而修改。

当 anchor 不能回读、解析状态为 `partial`，或者分类存在歧义时：

- finding 状态设为 `INCONCLUSIVE`；
- confidence 不得为 `1.0`；
- 不得伪造稿件摘录。

## 5. 最低攻击测试矩阵

至少覆盖以下独立场景：

1. `REFERENCES` 全大写；
2. `BIBLIOGRAPHY` 全大写；
3. 单行无编号 APA 文献；
4. 多行无编号作者—年份文献；
5. 带编号文献通过作者—年份引文匹配后不再产生编号未引用误报；
6. `\cite{Smith2023}` 与 `\bibitem{Smith2023}`；
7. 多键 TeX cite；
8. 多标签 TeX cref；
9. `(validated)[1]`；
10. `"confirmed"[2]`；
11. `f(x)[1]`；
12. `M [1,2]`；
13. `v [3]`；
14. `T [2-4]`；
15. 方括号歧义降级；
16. PDF 正文和图题位于同一页；
17. Figure/Table 图题分别识别；
18. finding excerpt 等于源 block 文本；
19. manuscript evidence origin 和 anchor 正确；
20. partial 或歧义 finding 不得为 `confidence=1.0`；
21. 重复 key 仍只产生唯一 finding ID；
22. 原 A5、A7、A8、A10 回归场景继续通过。

测试必须先红后绿，并在交接报告中记录修复前失败数。

## 6. Geo-first 文档调整

仅修改定位，不实现语义审稿：

- `skills/geo-paper-master/SKILL.md`
  - description 改为 geotechnical-first；
  - 说明交通、海洋、材料和 AI 只作为岩土交叉应用；
  - 保留“不宣称已完成语义审稿”的限制。
- `README.md`
  - 首段改为服务岩土工程科研学者；
  - 明确当前 2C 仍只是结构解析和 Sanity Check。
- `docs/EXECUTION_PLAN.zh-CN.md`
  - 增加十二类岩土研究路由；
  - Stage 4 语料按“期刊 × 年份 × 岩土子领域 × 研究设计”分层；
  - 不把指定期刊的全部文章都纳入岩土语料。

GitHub 项目只借鉴架构思想，不复制许可证不兼容内容：

- [K-Dense Scientific Agents](https://github.com/K-Dense-AI/scientific-agents)：借鉴岩土失败模式，MIT；
- [DeerFlow academic-paper-review](https://github.com/bytedance/deer-flow/blob/main/skills/public/academic-paper-review/SKILL.md)：借鉴单篇深读流程；
- [ai-peer-review-skill](https://github.com/AlexWortega/ai-peer-review-skill)：借鉴多审稿角色和 concern matrix；不得复制其无许可证上游内容；
- [LatteReview](https://github.com/PouriaRouzrokh/LatteReview)：只借鉴分歧仲裁思想，CC BY-NC-ND 内容不得复制或改编；
- [bedrock-ge](https://github.com/bedrock-engineer/bedrock-ge/)：仅作为后续岩土数据验证参考，本批次不集成。

如引用文字、代码或模板，必须更新 `THIRD_PARTY_NOTICES.md`；仅采用抽象设计思想时也应在交接报告中说明来源和未复制事实。

## 7. 执行顺序

1. 对将修改的文件生成修复前 SHA-256 清单；
2. 新增攻击测试；
3. 在未修改实现上运行攻击测试并保存失败证据；
4. 修复参考文献标题和条目分组；
5. 实现统一参考文献身份；
6. 修复 TeX 键和多标签；
7. 重写数字方括号分类；
8. 重构 PDF 行级分块；
9. 修复 finding 原文证据和状态语义；
10. 更新 Geo-first 文档；
11. 运行全部门禁；
12. 导出 Schema 到临时目录并与持久化 Schema 逐文件比较；
13. 生成修复后 SHA-256 和变更文件清单；
14. 生成 `.tmp/2C-R-GATE-SUMMARY.md`；
15. 停止执行，等待独立检查角色裁决。

## 8. 全量门禁

执行并保存原始输出：

```powershell
pytest -q
coverage run -m pytest
coverage report -m
ruff check .
mypy src
```

Skill 校验：

```powershell
python C:\Users\Administrator\.codex\skills\.system\skill-creator\scripts\quick_validate.py skills\geo-paper-master
```

Schema 门禁：

- 导出全部 Schema 到新的 `.tmp` 子目录；
- 与持久化 `schemas/` 逐文件 SHA-256 比较；
- 若 Schema 无计划变化，必须 0 差异；
- 禁止为了让比较通过而覆盖持久化 Schema；
- 如确有 Schema 变化，立即停止并报告，不得自行批准版本迁移。

冒烟门禁：

- TXT、Markdown、TeX、HTML 各运行一次 `inspect + sanity`；
- PDF 运行正文与图题同页 fixture；
- 每个产物通过 CLI Schema validate；
- `finding_count` 必须等于 JSONL 实际行数；
- `failed/not_run/ocr_required` 输入不得生成伪造 findings。

## 9. 验收标准

只有以下条件全部满足，才可提交独立复审：

- 原 71 项测试全部继续通过；
- 本文件攻击矩阵全部通过；
- Coverage 不低于 80%；
- Ruff、Mypy、Schema、Skill validation 全部通过；
- PDF 正文前置时仍能识别图题；
- 无编号作者—年份文献匹配闭环；
- TeX citation key 匹配闭环；
- 同一参考文献最多一条未引用 finding；
- 所有可靠 finding 均保存真实稿件 excerpt；
- 歧义和不可靠解析正确降级；
- 未执行 OCR、联网采集、TeX 编译或全文下载；
- 未初始化远程仓库、未 push、未激活规则；
- 未进入 2D、Stage 3、Stage 4/5。

Reasonix 不得自行宣布 `APPROVED_2C`。最终只能报告：

```text
READY_FOR_INDEPENDENT_REVIEW
```

由独立检查角色在攻击性复审后给出：

```text
APPROVED_2C
```

或：

```text
CHANGES_REQUIRED
```

## 10. 交接报告格式

`.tmp/2C-R-GATE-SUMMARY.md` 必须包含：

1. 修复前测试结果；
2. 每项缺陷的复现输入、原错误输出和修复后输出；
3. 修改文件清单；
4. 修复前后 SHA-256；
5. 全部门禁原始结果；
6. Schema 比较结果；
7. Skill validation 结果；
8. 冒烟产物路径；
9. 已知限制；
10. 未运行项；
11. 网络、OCR、TeX 执行、远程和规则激活状态；
12. GitHub 借鉴来源及许可证处理；
13. 最终状态 `READY_FOR_INDEPENDENT_REVIEW`。
