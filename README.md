# AI 简历工作台

AI 简历工作台是一套仅在本机运行的简历整理与定制应用。它把个人经历保存为可复用的素材库，按岗位 JD 依次完成岗位分析、简历策略、内容生成、局部改写和导出；AI 生成内容必须引用已有素材，持久 ID、版本和锁定状态均由后端管理。

项目已按职责分层：Python/FastAPI 后端位于 `backend/`，Vue 前端位于 `frontend/`，AI Prompt 与 JSON Schema 位于 `ai/`。生产启动时，后端直接提供已经构建好的 `frontend/dist/`，最终用户不需要安装 Node.js。

## 主要能力

- 长期维护个人素材库，在多个目标岗位之间复用真实经历；
- 将岗位 JD 转换为结构化要求、匹配度与证据缺口；
- 先编辑并确认简历策略，再生成完整简历；
- 支持块级手动编辑、显示/隐藏、排序、锁定和撤销；
- AI 局部改写先生成提案，用户接受后才会覆盖正文；
- 保存与恢复命名版本，恢复前自动保留当前快照；
- 近实时 A4 预览，并确定性导出 DOCX/PDF；
- 本地 SQLite 持久化，服务只监听回环地址。

## 获取项目

```powershell
git clone https://github.com/socoool789/jianli-helper.git
Set-Location -LiteralPath ".\jianli-helper"
```

随后双击 `install.bat` 完成安装，再双击 `start_resume_service.bat` 启动。首次使用前请确认 Codex CLI 已安装并登录。

## 公开仓库与隐私边界

仓库只包含应用源码、内置空白模板、自动化测试、生产前端构建和使用文档，不包含任何实际用户简历。以下内容已被 `.gitignore` 明确排除，不应通过强制提交加入版本库：

- `data/` 中的 SQLite 数据库及运行文件；
- `logs/` 中的本地日志；
- `outputs/` 中导出的 DOCX、PDF 和视觉验收文件；
- `.venv/`、前端依赖、缓存、环境变量文件和内部执行状态记录。

提交前建议运行 `git status --short --ignored`，确认个人数据仍处于忽略状态。

## 运行要求

最终用户需要：

- Windows 10/11；
- Python 3.11 或更高版本，且 `python --version` 可在终端执行；
- 项目内已有 `frontend/dist/index.html` 和 `frontend/dist/assets/`；
- 已安装并登录 Codex CLI；
- 如需导出 PDF，另需 Microsoft Word 或 LibreOffice。没有这两者时仍可导出 DOCX。

只有重新构建前端的开发者才需要 Node.js 20.19 或更高版本及 pnpm。应用运行和 `install.bat` 都不会调用系统 Node.js。

## Codex CLI 安装与登录

请按 [Codex CLI 官方安装说明](https://learn.chatgpt.com/docs/codex/cli) 的 Windows 指引安装。安装或升级后，打开一个新的 PowerShell 窗口检查：

```powershell
codex --version
codex login status
```

首次使用可直接运行：

```powershell
codex
```

然后按终端和浏览器提示使用 ChatGPT 账号登录；也可运行 `codex login` 重新登录。工作台通过 `codex exec` 发起独立的结构化请求，并复用 CLI 已保存的登录状态，不读取项目中的 API Key。相关行为见 [Codex 非交互模式](https://learn.chatgpt.com/docs/non-interactive-mode)。

## 安装

在项目根目录双击 `install.bat`。脚本会：

1. 检查 Python 版本是否至少为 3.11；
2. 检查生产前端、内置 DOCX 模板以及六组核心 AI Prompt/Schema 是否存在；
3. 在根目录创建 `.venv`；
4. 从 `backend/requirements.txt` 安装 Python 依赖；
5. 检查 Codex CLI 是否可用、是否已登录，并给出提示。

也可在项目根目录手动安装：

```powershell
python -m venv ".venv"
& ".\.venv\Scripts\python.exe" -m pip install --upgrade pip
& ".\.venv\Scripts\python.exe" -m pip install -r ".\backend\requirements.txt"
```

如果项目路径包含中文或空格，请保留上述引号，或直接使用批处理脚本。

## 启动

双击 `start_resume_service.bat`，或在项目根目录运行：

```powershell
.\start_resume_service.bat
```

脚本会先检查本地 Python 环境、生产前端、内置 DOCX 模板、核心 AI 资源和 Codex 登录状态，再从根目录调用 `.venv\Scripts\python.exe backend\main.py`；整个过程不依赖 Node.js。默认浏览器地址为 [http://127.0.0.1:8765](http://127.0.0.1:8765)，终端中按 `Ctrl+C` 停止服务。

如需关闭自动打开浏览器或临时更换端口：

```powershell
.\start_resume_service.bat --no-browser
.\start_resume_service.bat --port 8877
```

也可以直接启动后端：

```powershell
& ".\.venv\Scripts\python.exe" ".\backend\main.py" --no-browser
```

默认服务配置位于 `backend/config.yaml`。服务地址只能绑定到本机回环地址。

## 核心使用流程

1. 在“个人素材”中粘贴旧简历、Markdown 或自然语言经历，选择“解析并导入”；也可以从空白开始逐条录入。
2. 核对姓名、联系方式、教育、工作、项目、技能及可证明事实。关闭某条素材的“用于当前简历”开关，可暂时排除它。
3. 在“岗位 JD”中填写公司、岗位和完整 JD，保存并执行“分析 JD”，检查结构化岗位要求。
4. 生成简历策略，调整重点、技能顺序、素材取舍、模块顺序和目标页数，然后保存并确认策略。
5. 生成第一版简历。在中间编辑区修改文字、显示状态和顺序；锁定确认过的内容块后，后续 AI 操作不会改写该块。
6. 对未锁定内容发起 AI 局部改写。提案不会直接覆盖正文，只有点击“接受并写入”才会采用；也可以保留原文或撤销手动修改。
7. 通过“保存版本”保留当前快照，必要时从版本历史恢复。右侧近实时预览用于判断层级和篇幅，最终版式以导出文件为准。
8. 在设置中确认导出目录，选择导出 DOCX、PDF，或同时导出两者；导出后可从“最近文件”直接打开生成的文件。

如果素材或 JD 在分析后发生变化，已有分析、策略或 AI 提案可能被标记为过期。按页面提示重新分析或重新生成即可，后端不会把基于旧修订的结果静默写入新内容。

## 数据与输出位置

相对路径均以项目根目录为基准：

| 内容 | 默认位置 | 说明 |
| --- | --- | --- |
| 工作台数据库 | `data/resume-workbench.db` | SQLite 数据库，保存个人信息、素材、JD、分析、策略、简历、版本、任务、导出记录和工作区设置 |
| SQLite 运行文件 | `data/resume-workbench.db-wal`、`data/resume-workbench.db-shm` | 服务运行时可能出现，正常停止后由 SQLite 管理 |
| 工作区设置 | `data/resume-workbench.db` 的 `workspace_settings` 表 | 保存导出目录、默认目标页数和预览缩放 |
| 默认导出文件 | `outputs/` | DOCX/PDF；文件名基于公司、岗位和日期，同名时自动追加序号 |
| 本地日志 | `logs/resume-generator.log` | 诊断信息；手机号和邮箱会经过日志过滤 |
| 后端配置 | `backend/config.yaml` | 端口、默认导出目录、AI 超时、队列和 PDF 开关等 |

可在设置面板中填写其他本地可写目录。相对目录会按项目根目录解析；出于本地安全和可用性考虑，不接受 UNC 网络路径或 Windows 设备路径。

备份时建议先停止服务，再同时备份 `data/resume-workbench.db` 与需要保留的导出目录。不要在服务运行时手工编辑数据库。

## 本地安全与隐私

- 服务仅允许 `127.0.0.1`、`localhost` 或 `::1`，不应通过端口转发、反向代理或共享软件暴露到局域网/公网。
- 每次启动都会生成新的本地 API 令牌，并注入同源页面；API 还会检查回环 Host 和 Origin。
- 素材、岗位、简历版本和导出记录保存在本机 SQLite 数据库，导出文件保存在所选本地目录。
- JD、个人素材及当前简历内容会作为当前任务上下文交给本机 Codex CLI 处理。请只录入允许交由所登录 Codex 账号处理的信息，并遵守所在组织的数据政策。
- Codex 登录凭据不在项目目录中。不要复制、提交或分享 Codex 的本机认证文件。
- 应用是单用户本地工具，不提供面向远程部署或多用户场景的账户与权限系统。

## 故障排查

### `install.bat` 提示 Python 不可用或版本过低

安装 Python 3.11 或更高版本，安装时启用“Add Python to PATH”，关闭并重新打开终端后运行 `python --version`。

### 提示前端构建产物缺失

最终用户应恢复随项目提供的整个 `frontend/dist/`。开发者可按下文命令重新构建；不要只复制 `index.html`，其引用的 `assets/` 也必须存在。

### 找不到 Codex CLI

在新的 PowerShell 窗口运行 `codex --version`。若命令不存在，请按官方安装说明安装或升级，并确认 Codex 所在目录已加入当前用户的 `PATH`。

### Codex 未登录或 AI 调用失败

依次运行：

```powershell
codex login status
codex login
```

确认登录、网络和账号可用后重启工作台。若持续失败，查看 `logs/resume-generator.log`；超长输入可先删除重复、无关内容再重试。

### `127.0.0.1:8765` 无法启动

可能已有另一个服务占用端口。先关闭重复实例，或运行 `start_resume_service.bat --port 8877`。只应使用回环地址访问工作台。

### 页面提示修订冲突、结果过期或内容已锁定

刷新页面取得最新内容；对已过期的分析、策略或提案重新执行。需要编辑锁定内容时，先主动解锁对应内容块。

### 输出目录不可写

在设置中选择当前用户可写的本地绝对目录，例如 `D:\ResumeOutput`。不要使用 UNC 网络共享、设备路径、只读目录或被安全软件拦截的位置。

### PDF 导出失败

安装 Microsoft Word 或 LibreOffice，并关闭可能锁定目标文件的程序。也可只选择 DOCX 导出；PDF 转换不是 DOCX 生成的前置条件。

### 数据库被占用

关闭重复启动的工作台实例后重试。不要直接删除数据库；需要排查或迁移时，先停止服务并备份 `data/resume-workbench.db`。

## 开发与测试

### 后端测试

后端测试应从 `backend` 目录运行，确保 Python 解析到后端自己的 `app` 包：

```powershell
Push-Location ".\backend"
& "..\.venv\Scripts\python.exe" -m pytest -q
Pop-Location
```

以上是测试执行命令；本文档不把未在当前环境完整执行的结果表述为已通过。

### 重新构建前端

要求 Node.js `>=20.19.0`，并使用项目声明的 pnpm 版本：

```powershell
Set-Location -LiteralPath ".\frontend"
corepack enable
corepack prepare pnpm@11.19.0 --activate
pnpm install --frozen-lockfile
pnpm verify
```

`pnpm verify` 会依次执行 lint、前端测试和生产构建，结果写入 `frontend/dist/`。完成后回到项目根目录启动 Python 服务即可；生产运行不需要保留 Node 进程。

如只需分别检查：

```powershell
pnpm lint
pnpm test
pnpm build
```

## 目录结构

```text
ai/                         AI Prompt、JSON Schema 与工作流约定
backend/
  app/                      FastAPI、AI 编排、数据库、业务服务与导出
  templates/                内置 DOCX 模板
  tests/                    Python 自动化测试
  config.yaml               后端默认配置
  main.py                   应用入口
frontend/
  src/                      Vue 3 工作台源码
  tests/                    前端测试
  dist/                     由后端直接提供的生产构建产物
data/                       SQLite 数据库与本地设置
logs/                       本地诊断日志
outputs/                    默认 DOCX/PDF 导出目录
install.bat                 Windows 安装脚本
start_resume_service.bat    Windows 启动脚本
```
