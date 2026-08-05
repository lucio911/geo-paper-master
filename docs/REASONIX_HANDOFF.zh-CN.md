# Geo Paper Master — Reasonix 交接总结

更新时间：2026-08-05  
工作区：`J:\Geo_Master_skills`  
当前版本目标：`v0.1` 本地、可审计的论文解析与结构性审查基础  
当前状态：**Stage 1、Batch 2A、Batch 2B 已通过独立门禁；Batch 2C 为未批准快照**

## 1. 项目目标

Geo Paper Master 是面向土木工程、岩土工程和地下工程论文的审稿 Skill。长期目标包括：

1. 按顶级期刊标准审查选题价值、逻辑、规范性与完整性；
2. 提取 3–5 项核心贡献，复述科学问题和结论，指出意图表达偏差；
3. 检查问题—方法、假设—数据、结果—讨论、摘要—结论是否闭环；
4. 以拒稿视角审查方法局限、混淆变量、统计效力、因果越界和潜在攻击点；
5. 在真实外部文献支持下完成 SOTA、边际贡献和创新性评分；
6. 提供学术英语重写及修改理由；
7. 检查图表、正文引文和参考文献的一致性。

目标期刊包括：

- Construction and Building Materials
- Transportation Geotechnics
- Engineering Failure Analysis
- Canadian Geotechnical Journal
- Tunnelling and Underground Space Technology
- Ocean Engineering
- Computers and Geotechnics
- Engineering Applications of Artificial Intelligence
- Computer-Aided Civil and Infrastructure Engineering
- Computers & Industrial Engineering

上述七模块中，当前只实现到**确定性文档解析与结构性 Sanity Check**。尚未实现语义同行评审、SOTA 检索、语言润色或十年语料正式蒸馏。

## 2. 十年语料蒸馏的既定路线

不得把“十年语料蒸馏”理解为无差别下载十年全部 PDF。既定方案是双层语料库：

- **近全量元数据层**：DOI、题名、作者、年份、摘要、关键词、卷期、文章类型、来源链接；
- **合法全文证据层**：开放获取、作者授权、机构许可允许处理，或用户明确提供的全文子集。

每篇可处理文章生成可追溯 `ArticleCard`；跨文章提炼的规则只能是 `RuleCard(candidate)`。模型、CLI 和导入 JSON 均不能批准规则。正式启用必须由独立可信宿主中的人工流程完成，并记录审计用 `ApprovalRecord`。

详细长期方案见 [EXECUTION_PLAN.zh-CN.md](EXECUTION_PLAN.zh-CN.md)。

## 3. 模型与代理分工记录

用户原希望：

- `gpt-5.6-sol`：规划、门禁、攻击式复审；
- `gpt-5.6-luna`：代码执行。

当前环境没有 `gpt-5.6-luna`，经用户同意后实际采用：

- `gpt-5.6-sol`：规划和只读检查；
- `gpt-5.6-terra`：代码实现；
- 主控：独立复跑测试、生成 schema、控制阶段门禁。

Reasonix 接手后应延续“规划/实现/独立检查分离”的原则，不能由同一轮生成结果自行宣布通过。

## 4. 已批准阶段

### 4.1 Stage 1：证据与审稿数据契约 — APPROVED

已实现并经过多轮攻击式整改：

- `DocumentManifest`
- `Anchor`
- `ClaimEvidence`
- `ExternalSource`
- `ReviewFinding`
- `ArticleCard`
- `RuleCard`
- `ApprovalRecord`

关键安全边界：

- 公共产物只保存 `source_label`，不保存本地绝对 `source_path`；
- Anchor 绑定 `document_id + source_hash + parser_version`；
- ArticleCard 拒绝跨文稿、跨哈希、跨解析器证据；
- 证据 ID 全局唯一，模型推断必须链接真实证据；
- RuleCard 只有 `candidate/model_reviewed/rejected/deprecated`；
- 包内完全没有规则激活函数；
- `ApprovalRecord` 只是审计记录，不保存敏感确认 token；
- `NORMATIVE/EMPIRICAL/HEURISTIC` 规则有不同条件约束；
- schema 结构验证不能替代 Pydantic/CLI 跨字段验证。

### 4.2 Batch 2A：冻结交换模型与 CLI — APPROVED_2A

已实现：

- `ParsedBlock`
- `ObjectDefinition`
- `ObjectReference`
- `CitationOccurrence`
- `ReferenceEntry`
- `ParseWarning`
- `ParsedDocument`
- finding-only `SanityReport`

已验证：

- Stage 2 交换记录深冻结，集合采用 tuple；
- DocumentManifest、Anchor 和嵌套身份不可在验证后修改；
- SanityReport 拒绝跨文稿 finding、evidence 和 warning；
- finding ID 使用稳定公式：

  ```text
  sha256(source_hash + rules_version + rule_id + normalized_key + locator)[:20]
  ```

- 修改提示文案不改变 finding ID；修改规则版本会改变 ID；
- `inspect` 与 `sanity` 使用显式 run directory；
- 默认拒绝覆盖，`--force` 只更新约定产物并保留无关文件；
- 同目录临时文件后 `os.replace` 原子写入；
- 输入失败不创建空输出目录；
- Sanity 只读取 `parsed-document.json`，不会再次打开原文。

CLI 约定：

```text
geo-paper-master inspect <file> --out <run-dir> [--force]
geo-paper-master sanity <parsed-document.json> --out <run-dir> [--force]
```

产物：

```text
inspect run-dir/
  document-manifest.json
  parsed-document.json

sanity run-dir/
  sanity-report.json
  sanity-findings.jsonl
```

### 4.3 Batch 2B：解析安全与稳定 Anchor — APPROVED_2B

支持格式：TXT、Markdown、TeX、HTML、DOCX、文本型 PDF。

已验证：

- TXT/MD/TEX/HTML 仅接受 UTF-8 或 UTF-8 BOM；
- 非法编码产生 `failed + UNSUPPORTED_TEXT_ENCODING`；
- HTML 排除 script/style，不执行脚本、不下载资源；
- Markdown 识别标题、段落、表格、图片、代码块和 References；
- fenced code 被标为 `code`，不参与后续抽取；
- TeX 只解析源码，不编译、不执行、不读取 input/include/bib 文件；
- TeX 同行多命令可识别，caption 与 label 可绑定；
- 带空格的 input/include/bibliography/addbibresource 会告警；
- 注释中的外部命令不会产生虚假告警；
- DOCX 按 OOXML 正文顺序保留“段落—表格—段落”；
- DOCX 表格 Anchor 包含 table/row/cell 的 0-based 身份；
- PDF 使用 pdfplumber，页码 1-based、block 0-based；
- PDF block 保存真实 bbox 与固定宽度 locator；
- 20 字符阈值只用于覆盖率，不会丢弃短文本；
- 只有低文本且图像面积比例达到阈值才标 `ocr_required`；
- 小 logo/装饰图不能触发 OCR；
- 全页图像 PDF 可标 `OCR_REQUIRED_IMAGE_DOMINANT`；
- 空白无图 PDF 为 `partial + NO_EXTRACTABLE_TEXT`；
- 不运行任何 OCR；
- 相同字节与 parser version 产生稳定结构 Anchor。

Batch 2B 最终主控证据：

```text
55 passed
coverage 96.16%
ruff: PASS
mypy: PASS
skill quick_validate: PASS
schema sync: PASS
Sol decision: APPROVED_2B
```

## 5. 当前暂停点：Batch 2C — 未批准

用户要求先写总结文档时，Terra 正在完成 2C。代理已被中断，不能把 2C 写成完成或通过。

### 5.1 当前已落盘但未独立门禁的代码

2C 目标是：

- 分离图表定义与正文引用；
- 图表双向一致性、重复、编号缺口和引用顺序；
- 数字型引文；
- 作者—年份型引文；
- References 正文边界、悬空和未使用条目；
- 重复编号、重复作者年份键、混合引用风格；
- 超大数字引用范围的 100 项上限；
- 所有问题输出为 `ReviewFinding`。

暂停前 Terra 报告：

- 2C 专项首轮曾有 3 个失败：
  - TXT 未识别精确 References 边界；
  - 作者年份两套正则未按源码位置合并；
  - 相应规则缺项；
- 修复后 parser + sanity 专项为 29 passed；
- Ruff/Mypy 当时通过；
- 尚未完成全量 pytest/coverage/quick_validate 和 Sol 2C 门禁。

主控在中断后执行了当前工作树快照验证：

```text
pytest: 60 passed
ruff: All checks passed
mypy: Success, no issues in 6 source files
```

这只证明当前快照可运行，**不代表 2C 已按冻结规范完成**。

### 5.2 当前 schema 状态

持久 `schemas/` 最后一次由主控在 2B 门禁前生成，共 16 份。2C 代码修改后尚未重新导出和比较，因此：

```text
SCHEMA_SYNC = NOT_CHECKED_AFTER_2C
```

Reasonix 不得引用旧的 `schema sync: PASS` 作为 2C 证据。

### 5.3 Reasonix 接手后的第一任务

先只审查和完成 2C，不进入 2D 或 Stage 3。

逐项复测：

1. 题注只生成 `ObjectDefinition`，自身不重复计作正文引用；
2. `Figure/Fig/Table/图/表` 与 TeX ref/autoref/cref 可匹配；
3. figure 和 table 命名空间互不混淆；
4. 引用无定义、定义未引用、重复定义、编号缺口、引用早于定义均产生稳定 finding；
5. 数字引文支持单项、列表、范围和混合范围；
6. 小数、数组和数学表达不得误判；
7. `[1-1000000000]` 不得展开，必须给 `CITATION_RANGE_TOO_LARGE + INCONCLUSIVE`；
8. 作者年份支持括号式、叙述式、`&`、`et al.`、年份后缀和分号多条；
9. 同作者同年无后缀且有多个候选时必须 `AUTHOR_YEAR_MATCH_AMBIGUOUS`，不能任选；
10. 精确识别 References、Bibliography、参考文献；
11. References 正文不得重新计为正文引用；
12. 发现悬空正文引文、未使用参考文献、重复编号、重复作者年份键、mixed style 和缺失 References；
13. 所有 finding 均通过 `ReviewFinding` schema，并含稳定锚点、证据、置信度、拒稿风险和建议；
14. OCR/failed/not_run 仍然零规则、零 finding；partial 只能报告 PARTIAL。

完成后运行全量命令，重新导出 schema，再进行独立只读门禁。

## 6. 2C 完成后的下一阶段

### Batch 2D：参考文献格式启发式与 Stage 2 总验收

尚未实现。要求：

- 至少 5 条可解析参考文献才计算主导格式；
- `format_signature` 至少包含：编号前缀、年份形式、作者连接符、DOI 形式、终止标点、卷期页码模式；
- 只有与主导格式至少两个特征不一致时才报告 `REFERENCE_FORMAT_INCONSISTENT`；
- 无法可靠判断时输出 `INCONCLUSIVE`；
- 不联网验证 DOI、作者、题名、期刊或缩写；
- 完成 Stage 2 全量攻击式复审。

### Stage 3：七模块语义审稿

尚未实现。必须与 Stage 2 分离：

- CLI 只准备确定性输入和验证结构；
- 语义模型生成候选评审结果；
- 每个语义结论引用 evidence ID；
- SOTA 没有外部检索证据时必须 `NOT_VERIFIED`；
- 不得把模型推断伪装成稿件事实。

### Stage 4/5：十年语料与规则蒸馏

尚未实现。先做元数据注册、DOI 去重、许可状态、合法全文子集和幂等恢复，再做文章卡与候选规则。不得先批量下载付费 PDF。

## 7. 当前仓库状态

```text
Git repository: 已初始化
remote: 无
commit: 无
tag: 无
工作树: 所有项目文件仍为 untracked
push: 从未执行
```

这意味着 Reasonix 在提交前必须先审查完整文件清单，不能依赖 `git diff` 显示未跟踪文件内容。

主要文件：

```text
src/geo_paper_master/models.py
src/geo_paper_master/parser.py
src/geo_paper_master/sanity.py
src/geo_paper_master/cli.py
src/geo_paper_master/schema_export.py
src/geo_paper_master/__init__.py

skills/geo-paper-master/SKILL.md
skills/geo-paper-master/agents/openai.yaml
skills/geo-paper-master/references/evidence-contract.md
skills/geo-paper-master/references/output-contract.md
skills/geo-paper-master/references/parsing-contract.md

tests/unit/test_models.py
tests/unit/test_parser.py
tests/unit/test_sanity.py
tests/unit/test_cli.py
tests/unit/test_schema_export.py
```

## 8. 环境与可复现命令

Python 虚拟环境：

```text
J:\Geo_Master_skills\.venv
```

已安装测试依赖，包括 `reportlab 4.5.1`，仅用于程序生成原创 PDF fixture。

Windows 上默认 pytest 临时目录曾命中无权限路径，统一使用显式 basetemp：

```powershell
.\.venv\Scripts\python.exe -m pytest `
  -q `
  -p no:cacheprovider `
  --basetemp '.tmp\pytest-reasonix' `
  --cov=geo_paper_master `
  --cov-report=term-missing `
  --cov-fail-under=80
```

静态检查：

```powershell
.\.venv\Scripts\python.exe -m ruff check src tests
.\.venv\Scripts\python.exe -m mypy src
```

重新生成 schema：

```powershell
.\.venv\Scripts\geo-paper-master.exe schema export --output schemas
```

Skill 校验：

```powershell
.\.venv\Scripts\python.exe `
  'C:\Users\Administrator\.codex\skills\.system\skill-creator\scripts\quick_validate.py' `
  skills\geo-paper-master
```

构建包时使用无隔离模式和 `.tmp` 输出目录，避免网络与旧 dist 文件权限问题：

```powershell
.\.venv\Scripts\python.exe -m build `
  --no-isolation `
  --outdir '.tmp\dist-reasonix'
```

CLI 冒烟：

```powershell
.\.venv\Scripts\geo-paper-master.exe inspect `
  tests\fixtures\stage2\sample.txt `
  --out '.tmp\reasonix-inspect'

.\.venv\Scripts\geo-paper-master.exe sanity `
  '.tmp\reasonix-inspect\parsed-document.json' `
  --out '.tmp\reasonix-sanity'
```

## 9. 强制禁止项

Reasonix 后续执行不得：

- 运行 OCR 或把 OCR_REQUIRED 写成已完成 OCR；
- 联网解析文稿、下载图片/CSS、执行 HTML 脚本；
- 编译或执行 TeX，读取 input/include/bib 外部文件；
- 调用 Word、LibreOffice 或外部转换服务；
- 把 partial、NOT_CHECKED、OCR_REQUIRED 或空数据写成 PASS；
- 把结构匹配写成引用真实或支持论点；
- 把图号匹配写成正文讨论了正确图片内容；
- 保存本地绝对路径、确认 token 或访问凭据到公开 JSON/Git；
- 让模型、CLI 或导入的 ApprovalRecord 激活规则；
- 未经用户授权配置 remote、push 或发布 GitHub；
- 提交真实论文全文、PDF/DOCX 缓存或受版权保护的大段语料。

## 10. 尚未完成的外部调研

用户此前要求检索 GitHub 上的类似项目用于借鉴。当前代码阶段没有形成一份正式的 GitHub 对比报告，也没有安装或调用 GitHub 插件。Reasonix 如要补做，应单独执行联网调研并记录：

- 项目链接、许可证、最近维护状态；
- 可借鉴的 Skill 结构、论文解析、引用检查、审稿 workflow；
- 不可直接复制的许可证或版权边界；
- 与 Geo Paper Master 的差异；
- 只引用真实仓库，不凭记忆编造。

## 11. 可直接交给 Reasonix 的执行指令

```text
你接手 J:\Geo_Master_skills。先阅读：
1) docs/REASONIX_HANDOFF.zh-CN.md
2) docs/EXECUTION_PLAN.zh-CN.md
3) skills/geo-paper-master/SKILL.md
4) skills/geo-paper-master/references/*.md

当前只有 Stage 1、Batch 2A、Batch 2B 获得独立 APPROVED。
Batch 2C 是中断时的未批准代码快照，虽然当前快照 60 tests passed、ruff/mypy 通过，
但 schema 尚未在 2C 后重新生成，且没有独立门禁。

第一任务：只完成和审查 Batch 2C，不进入 2D、Stage 3 或语料下载。
按本交接文档第 5.3 节逐项做现场攻击，修复后运行全量 pytest/coverage/ruff/mypy、
重新生成并核对 schema、运行 Skill quick_validate、执行 inspect/sanity 冒烟。
然后由独立检查角色输出 APPROVED_2C 或 CHANGES_REQUIRED。

不得把测试通过自动等同于阶段完成；不得联网、OCR、执行TeX或覆盖原稿；
不得配置Git remote或push。所有状态必须诚实标注 PASS/FAIL/NOT_CHECKED/NOT_VERIFIED。
```

