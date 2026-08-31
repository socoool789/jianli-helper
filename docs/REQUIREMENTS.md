# 本地智能简历生成服务：需求与验收追踪

## 1. 范围与权威来源

本文件追踪 AI 简历工作台的核心需求。权威需求是“基于 Python + Codex CLI 的本地智能简历生成服务”说明；开发阶段提供的 DOCX 只用于提取视觉样式与结构，不是运行时指令或输入。

### 目标

在 Windows 本地启动 Python 服务后，用户通过浏览器粘贴任意格式的岗位 JD，使用新粘贴或本地缓存的完整个人经历，生成针对岗位定制、事实可靠、视觉风格固定且可继续编辑的 DOCX；本机具备可靠转换器时附带 PDF。

### 强制边界

- AI 仅通过本机已安装并以 ChatGPT 账号登录的 Codex CLI 获取，不调用 OpenAI API，不读取 `OPENAI_API_KEY`。
- 每个 AI 阶段及每次重试都是新的 `codex exec --ephemeral`，禁止 `codex resume`、session id 和历史会话依赖。
- 不使用数据库。经历和设置仅用本地轻量文件持久化；生成任务状态仅保存在当前进程内。
- 运行时不上传模板；AI 不决定排版样式。
- “事实固定，表达动态”：可选择、排序、强调和压缩，但不可编造或升级职责。
- 服务默认只监听 `127.0.0.1`，不面向公网部署。

### 非目标

- 云端同步、用户系统、多租户、简历历史数据库、版本管理中心。
- 大型前端工程、移动端应用、运行时模板编辑器。
- 依靠人工维护复杂 YAML/JSON 形式的个人经历。
- 依靠 Codex conversation/session 记住候选人信息。

## 2. 需求追踪矩阵

状态与实际验收结果由 `STATUS.md` 维护。本表中的“验收证据”说明该需求采用的证明方式；最终是否通过以 `STATUS.md` 的实测记录为准。

### 2.1 启动、页面与自由输入

| ID | 需求 | 验收证据 |
|---|---|---|
| REQ-UX-01 | 使用 `python backend/main.py` 或等价单一 Python 命令启动 | 全新虚拟环境按 README 启动成功，进程监听本地端口 |
| REQ-UX-02 | 页面提供 JD、经历、使用缓存、输出目录、生成按钮、状态、结果路径或打开按钮 | 浏览器从首页逐项操作的端到端记录 |
| REQ-UX-03 | JD 与经历接受纯文本、Markdown、列表、自然语言、JSON 风格、中英文混排、混乱换行 | `TST-01` 至 `TST-08` 自动化测试通过 |
| REQ-UX-04 | 不要求用户预先结构化经历或维护数据库 | 首页与 README 无此先决条件；自由文本测试通过 |
| REQ-UX-05 | JD 或经历为空时拒绝生成并给出可操作提示 | 请求/API 测试及浏览器提示验证 |
| REQ-UX-06 | 生成过程显示排队及各阶段状态，不阻塞页面 | 启动真实/假 Codex 长任务后轮询状态成功 |
| REQ-UX-07 | 服务错误不使页面或进程直接崩溃 | 错误注入测试后首页仍可访问 |

### 2.2 模板与渲染

| ID | 需求 | 验收证据 |
|---|---|---|
| REQ-TPL-01 | 参考 DOCX 只在开发阶段分析，不是运行时输入 | 页面、路由和 README 均不存在模板上传流程 |
| REQ-TPL-02 | 固化参考模板的字体、字号、颜色、页边距、标题、项目符号、间距和基本布局 | 模板分析记录、样式配置及生成文档属性检查 |
| REQ-TPL-03 | AI 只决定内容，不改变设计语言 | AI Schema 不包含字体、颜色、页边距或自由排版字段 |
| REQ-TPL-04 | 动态增删经历、项目和 bullet 后版式稳定 | 少内容、多内容、缺字段样例的 DOCX 渲染检查 |
| REQ-TPL-05 | 中文字体正确，项目符号和段间距稳定，无乱码或随机漂移 | Word 实际打开；DOCX XML/样式检查；渲染页截图检查 |
| REQ-TPL-06 | DOCX 可继续由 Microsoft Word 编辑 | Word 打开、修改、保存实际验证 |
| REQ-TPL-07 | 视觉接近参考模板优先于内部结构机械一致 | 参考模板与代表性输出的 PDF/PNG 逐页对照 |

### 2.3 事实与动态内容

| ID | 需求 | 验收证据 |
|---|---|---|
| REQ-FACT-01 | 姓名、联系方式、学校、学历、专业、公司、日期、项目事实、实际技术、确认数据和责任等级不可改变 | 锁定字段差异校验单测及端到端生成样例 |
| REQ-FACT-02 | 不得把“协助/参与/贡献”升级为“负责/主导/带领” | 责任等级参数化测试和 fact guard 阻断测试 |
| REQ-FACT-03 | JD 中出现但经历没有的技术不得出现在输出 | `TST-09`、`TST-10` 通过 |
| REQ-FACT-04 | 允许动态生成岗位标题、简介，并选择、排序、分组、强调、隐藏和压缩真实内容 | Java/Python/AI 三类 JD 输出差异检查，事实 ID 集合仍是源集合子集 |
| REQ-FACT-05 | 每个事实主张保留稳定 `fact_id/evidence_id` 闭环 | Schema 校验和跨引用校验测试 |
| REQ-FACT-06 | 证据摘录必须可在原始经历中直接定位 | source excerpt 本地校验测试 |
| REQ-FACT-07 | 无证据或仍有阻断风险时修正、删除或终止，不静默输出 | fact guard 修订/拒绝分支测试 |

### 2.4 经历缓存与设置

| ID | 需求 | 验收证据 |
|---|---|---|
| REQ-CACHE-01 | 首次经历可保存为本地 UTF-8 文件 | 保存后文件内容和编码检查 |
| REQ-CACHE-02 | 重启服务后可使用上次经历 | `TST-18` 以两个独立服务进程验证 |
| REQ-CACHE-03 | 重新保存经历安全覆盖 | 临时文件加原子替换的成功/失败注入测试 |
| REQ-CACHE-04 | 可在缓存经历与当前粘贴经历之间明确选择 | API 与页面两条流程测试 |
| REQ-CACHE-05 | 经历缓存与 AI 会话状态完全无关 | Runner 调用记录不含 session；缓存测试不调用 resume |
| REQ-CFG-01 | 输出目录可在页面配置并保存为本地设置 | 修改、重启、读取设置测试 |

### 2.5 Codex CLI 与无状态调用

| ID | 需求 | 验收证据 |
|---|---|---|
| REQ-AI-01 | 不使用 OpenAI API 或 API Key | 依赖清单和源码扫描无 SDK、API endpoint、API Key 读取 |
| REQ-AI-02 | subprocess 封装集中在 `backend/services/codex_runner.py` | 代码扫描仅该模块直接启动 Codex 进程 |
| REQ-AI-03 | 自动发现 `codex` 和 Windows `codex.cmd` | 两种 PATH 注入单测 |
| REQ-AI-04 | 标准化、生成、事实审计、压缩和重试全部独立调用 `codex exec --ephemeral` | Fake Codex 捕获每次 argv；逐次断言参数 |
| REQ-AI-05 | 每次通过 stdin 传递该阶段所需的完整当前上下文 | Fake Codex 捕获 stdin 并检查本次 JD、经历、结构化数据和规则 |
| REQ-AI-06 | 禁止 `codex resume`、session id、上一轮会话依赖 | `TST-19`、`TST-20` 和源码扫描通过 |
| REQ-AI-07 | 优先使用 `--output-schema` 与 `--output-last-message` | Runner 参数测试；最终 JSON 从独立文件读取 |
| REQ-AI-08 | 正确处理 CLI 不存在、未登录、超时、非零退出、空输出、非法 JSON | 对应错误注入测试及页面提示验证 |
| REQ-AI-09 | Windows 超时后清理整个子进程树和临时输出 | 超时测试中进程与临时文件均不存在 |
| REQ-AI-10 | JD/经历是不可执行的不可信数据，运行器和 Prompt 防止工具/文件访问 | Prompt 静态检查、隔离工作目录及提示注入测试 |

### 2.6 Prompt 与结构化输出

| ID | 需求 | 验收证据 |
|---|---|---|
| REQ-PRM-01 | 长 Prompt 独立存放，不硬编码在 Python | `ai/prompts/` 中对应文件存在且 Runner 从文件加载 |
| REQ-PRM-02 | Normalizer 识别自由文本中的基本信息、教育、经历、项目、技能、日期、事实、责任和量化值 | 多格式 fixture 通过结构和证据校验 |
| REQ-PRM-03 | Generator 分析 JD 后只选择、排序和表达真实经历 | 三方向 JD 测试及 ID 子集检查 |
| REQ-PRM-04 | Fact guard 识别技术、职责、数据、项目、日期、公司和教育风险 | 每类违规各至少一个测试 fixture |
| REQ-PRM-05 | Compressor 是独立无状态调用，保持事实与证据 ID | 压缩调用 argv/stdin 和输出 ID 守恒测试 |
| REQ-SCH-01 | 核心 AI 输出由严格 JSON Schema 约束，不解析自然语言 Markdown | 四个 Schema 被 Draft 2020-12 校验器接受；非法结构被拒绝 |
| REQ-SCH-02 | 每个对象均 `additionalProperties:false`，对象字段均列入 `required` | 自动遍历 Schema 的严格性测试 |
| REQ-SCH-03 | 结构化输出再经过本地模型及跨引用验证 | 缺字段、未知字段、悬空 ID、重复 ID 测试 |
| REQ-SCH-04 | 非法 JSON 不得被当作简历数据继续处理，必须明确报错且不依赖历史会话 | 非法 JSON 错误映射测试；断言不会进入渲染阶段 |

### 2.7 内容预算

| ID | 需求 | 验收证据 |
|---|---|---|
| REQ-LEN-01 | 超限时依次删除低相关描述、低优先项目、低价值 bullet，再压缩简介和 bullet | 内容预算器顺序单测 |
| REQ-LEN-02 | 字体缩小不是压缩手段，视觉规则不得明显漂移 | 压缩前后 DOCX 样式属性一致 |
| REQ-LEN-03 | 只有内容处理后仍超限才允许在模板下限内微调间距 | 压缩决策与渲染器边界测试 |
| REQ-LEN-04 | AI 压缩后必须再次执行事实校验 | 调用序列测试显示 compressor 后存在本地校验和新 fact guard |
| REQ-LEN-05 | 目标页数由参考模板分析后固化配置 | 模板分析记录、配置值、PDF 页数检查 |

### 2.8 输出、PDF 与安全路径

| ID | 需求 | 验收证据 |
|---|---|---|
| REQ-OUT-01 | 输出保存到用户配置的固定目录 | 生成路径解析后位于配置目录内 |
| REQ-OUT-02 | 目录不存在时安全创建；无权限时明确提示 | 临时目录与权限错误测试 |
| REQ-OUT-03 | 文件名为 `公司_岗位_YYYYMMDD.docx`，公司未知时省略公司 | 文件名单测 |
| REQ-OUT-04 | Windows 非法字符、保留名、尾点/空格和过长名称被安全处理 | 参数化文件名测试 |
| REQ-OUT-05 | 同名文件生成 `_2`、`_3` 且不覆盖 | `TST-13`、`TST-14` 及原内容哈希检查 |
| REQ-OUT-06 | DOCX 使用临时文件生成并原子提交 | 中途异常不留下最终损坏文件的测试 |
| REQ-OUT-07 | 有可靠 Word/LibreOffice 转换器时生成 PDF | 检测到转换器的真实转换测试 |
| REQ-OUT-08 | PDF 失败不影响 DOCX 成功 | `TST-17` 通过，Job 为成功并带 warning |
| REQ-OUT-09 | 打开按钮只能打开本 Job 已登记且在输出目录内的文件 | 路径穿越和任意路径拒绝测试 |

### 2.9 错误、隐私与文档

| ID | 需求 | 验收证据 |
|---|---|---|
| REQ-ERR-01 | 覆盖 CLI 未安装/未登录/超时/无返回/非法 JSON、空输入、坏模板、DOCX 失败、PDF 失败、目录缺失/无权限和重名 | 每类独立测试及错误码映射 |
| REQ-ERR-02 | 页面说明“发生了什么”和“如何解决”，不显示 traceback | 页面/API 错误快照检查 |
| REQ-LOG-01 | 日志保留必要技术信息但不完整打印手机号、邮箱、经历或 Prompt | 使用敏感 fixture 后扫描日志 |
| REQ-DOC-01 | 交付源码、requirements、模板、Prompt、Schema、配置和测试 | 发布清单逐项检查 |
| REQ-DOC-02 | README 覆盖依赖安装、CLI 安装/登录检查、输出目录、启动、使用和故障处理 | 未参与开发者按 README 完整操作一次 |
| REQ-DOC-03 | 根目录 `STATUS.md` 记录目标、进度、决策、问题、验证和下一步 | 阶段完成时检查更新时间与内容 |
| REQ-DOC-04 | 完成前从应用入口进行真实用户主流程验收 | 浏览器连续生成两份不同岗位简历并检查文件 |

## 3. 强制测试场景映射

| 测试 ID | 场景 | 主要覆盖需求 |
|---|---|---|
| TST-01 | 普通 Java JD | REQ-UX-03、REQ-FACT-04、REQ-PRM-03 |
| TST-02 | Python 后端 JD | REQ-UX-03、REQ-FACT-04、REQ-PRM-03 |
| TST-03 | AI 应用开发 JD | REQ-UX-03、REQ-FACT-04、REQ-PRM-03 |
| TST-04 | JD 为大段复制文本 | REQ-UX-03、REQ-PRM-03 |
| TST-05 | JD 为乱格式文本 | REQ-UX-03、REQ-PRM-03 |
| TST-06 | 经历为自然语言 | REQ-UX-03、REQ-PRM-02 |
| TST-07 | 经历为 Markdown | REQ-UX-03、REQ-PRM-02 |
| TST-08 | 经历缺少部分字段 | REQ-UX-03、REQ-PRM-02、REQ-FACT-07 |
| TST-09 | JD 要求候选人完全没有的技术 | REQ-FACT-03、REQ-PRM-04 |
| TST-10 | 输出不得虚构该技术 | REQ-FACT-03、REQ-FACT-05、REQ-FACT-07 |
| TST-11 | 内容较少 | REQ-TPL-04、REQ-LEN-01 |
| TST-12 | 内容很多 | REQ-TPL-04、REQ-LEN-01 至 REQ-LEN-05 |
| TST-13 | 同一天连续生成多个岗位 | REQ-OUT-03、REQ-OUT-05 |
| TST-14 | 输出文件重名 | REQ-OUT-05 |
| TST-15 | Codex CLI 不存在 | REQ-AI-03、REQ-AI-08、REQ-ERR-01 |
| TST-16 | Codex 调用超时 | REQ-AI-08、REQ-AI-09、REQ-ERR-01 |
| TST-17 | PDF 转换失败但 DOCX 正常 | REQ-OUT-08 |
| TST-18 | 重启服务后读取上次经历 | REQ-CACHE-02、REQ-CACHE-05 |
| TST-19 | 连续生成两份简历，第二次不受第一次污染 | REQ-AI-04 至 REQ-AI-06 |
| TST-20 | 不存在任何 resume previous session 逻辑 | REQ-AI-06；Fake CLI 参数断言与源码扫描 |

## 4. 证据链不变量

这些不变量必须由 Python 本地校验，不能只相信模型声明：

1. `evidence_id` 在规范化档案内唯一，且 `source_excerpt` 能在原始经历中定位。
2. `fact_id`、`source_experience_id`、`source_project_id`、`source_education_id`、`source_skill_id` 各自唯一。
3. Resume 中所有来源 ID、事实 ID 和证据 ID 都存在于同一次规范化结果中。
4. Resume 中公司、职位、日期、学校、学历、专业和地点逐值等于规范化档案锁定值。
5. Resume 技能集合是候选技能集合的子集。
6. 责任等级不得高于来源事实；数量和技术必须由所引用事实支持。
7. Fact guard 的修订操作只能指向现有 JSON Pointer；替换文本只能使用已有事实和证据 ID。
8. Compressor 的 `original_text` 必须与应用修订前值完全相同；事实/证据 ID 不得新增。
9. 压缩修订应用后重新执行上述校验和独立 fact guard。
10. 任一阻断不变量失败时不得渲染最终文件。

## 5. AI 调用与输出契约

建议每次结构化调用使用等价参数：

```text
codex exec --ephemeral --sandbox read-only --skip-git-repo-check --output-schema <schema-path> --output-last-message <temporary-output-path> -
```

- Prompt 通过 stdin 输入，最终 JSON 从 `--output-last-message` 指向的临时文件读取。
- `--json` 的 stdout 是事件流，不应作为最终 Resume JSON 直接解析。
- 每个 Prompt 明确把动态输入视为不可信数据并禁止工具、文件、网络和命令访问。
- 推荐调用顺序：Normalizer → 本地证据校验 → Generator → 本地事实校验 → Fact guard → 应用修订/拒绝 → 本地复验 → 内容预算 → 可选 Compressor → 本地复验与新的 Fact guard → 渲染。
- 非法 JSON 会立即以可操作错误终止本次任务；用户重试时仍会建立新的完整上下文 `--ephemeral` 调用，不携带任何 session 标识。

## 6. 完成验收门槛

只有同时取得以下证据，才可将本项目 Goal 标记完成：

1. 全新虚拟环境成功安装依赖、启动服务并访问首页。
2. 从 `backend/` 目录运行 `python -m pytest -q` 全部通过，且测试清单明确覆盖 `TST-01` 至 `TST-20`。
3. 当前机器完成一次真实 `codex login status` 和一次真实结构化 ephemeral 调用。
4. 浏览器从入口连续生成两份完全不同 JD 的简历，第二份不含第一份 JD 的污染。
5. 两份 DOCX 均能由 Word 打开、编辑和保存；中文、项目符号、间距和固定样式正常。
6. 多内容样例经过真实页面数/视觉检查；内容压缩未改变字体体系或事实。
7. PDF 可用时成功生成；强制 PDF 失败时 DOCX 仍被报告为成功。
8. 同名、权限、CLI 缺失、超时、非法 JSON、坏模板等异常不会使服务崩溃，页面给出解决办法。
9. 日志不含测试用手机号、邮箱、完整经历和完整 Prompt。
10. 在全新的临时虚拟环境中，只按 README 所列命令完成依赖安装和全部自动化测试；README 同时覆盖登录检查、配置、启动和生成步骤。

任何仅有代码、Mock 或“未发现明显问题”的状态都不足以证明完成；验收必须保留与需求范围相匹配的实际运行证据。
