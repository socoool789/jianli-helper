# Windows 安装与使用清单

## 1. 准备环境

打开 PowerShell，依次确认：

```powershell
python --version
codex --version
codex login status
```

需要 Python 3.11+。如果没有 Codex CLI，请按 [官方 Codex CLI 文档](https://learn.chatgpt.com/docs/codex/cli) 安装。如果未登录，运行 `codex login`，使用 ChatGPT 账号完成登录。本项目不需要 `OPENAI_API_KEY`。最终用户运行应用不需要 Node.js；只有重新构建前端时才需要 Node.js 20.19+ 与 pnpm。

## 2. 安装项目

双击项目根目录的 `install.bat`。脚本会检查生产前端和内置模板、创建根目录 `.venv`、安装 `backend/requirements.txt`，并检查 Codex CLI 与登录状态。显示“安装完成”后即可关闭窗口。

等价 PowerShell 命令：

```powershell
Set-Location -LiteralPath "C:\path\to\jianli-helper"
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r .\backend\requirements.txt
```

## 3. 验证安装（开发或验收时）

后端测试应从 `backend` 目录运行，使 Python 明确解析后端自己的 `app`、`services` 和 `renderers` 包：

```powershell
Push-Location .\backend
& "..\.venv\Scripts\python.exe" -m pytest -q
Pop-Location
```

只有修改或重新构建 Vue 前端时，才需要在 `frontend` 目录执行：

```powershell
Push-Location .\frontend
pnpm install --frozen-lockfile
pnpm verify
Pop-Location
```

`pnpm verify` 会执行 lint、前端测试、类型检查和生产构建，并更新 `frontend/dist/`。日常启动不需要运行这些前端命令。

## 4. 启动

双击 `start_resume_service.bat`。浏览器应自动打开：

```text
http://127.0.0.1:8765
```

若浏览器未自动打开，可手工访问该地址。终端窗口必须保持运行；按 `Ctrl+C` 停止。

如需关闭自动打开浏览器或临时更换端口：

```powershell
.\start_resume_service.bat --no-browser
.\start_resume_service.bat --port 8877
```

也可以从项目根目录直接启动后端：

```powershell
& ".\.venv\Scripts\python.exe" ".\backend\main.py" --no-browser
```

## 5. 使用工作台

1. 在“个人素材”中导入旧简历、Markdown 或自然语言经历，或逐条录入教育、工作、项目和技能；核对后保存为长期素材库。
2. 填写公司、岗位和完整 JD，保存后执行“分析 JD”。
3. 生成简历策略，调整重点、素材取舍、技能与模块顺序、目标页数，然后保存并确认策略。
4. 生成第一版简历；在编辑区手工修改、排序、隐藏或锁定内容块。
5. 对未锁定块发起 AI 局部改写。提案不会自动覆盖正文，只有点击接受后才会写入。
6. 保存命名版本；需要时从版本历史恢复。右侧预览用于检查层级和大致篇幅。
7. 在设置中确认导出目录，导出 DOCX、PDF 或两者，并从最近文件中打开结果。

如果只生成 DOCX 而没有 PDF，通常是本机没有可用的 Word/LibreOffice 转换器；这不影响核心功能。

## 6. 文件位置

- 默认输出：项目的 `outputs` 目录。
- 工作台数据：`data/resume-workbench.db`（SQLite，包含素材、岗位、策略、简历、版本、任务、导出记录，以及导出目录、默认目标页数和预览缩放等设置）。
- 日志：`logs/resume-generator.log`。

页面中保存的数据和输出目录会在服务重启后继续生效。备份数据库前应先停止服务；文件重名时会自动追加编号，不覆盖已有导出物。

## 7. 快速排障

- Codex 不可用：重新打开 PowerShell，确认 `codex --version`。
- Codex 未登录：运行 `codex login` 和 `codex login status`。
- 端口占用：运行 `.\start_resume_service.bat --port 8877`，或直接运行 `& ".\.venv\Scripts\python.exe" ".\backend\main.py" --port 8877`。
- 输出目录失败：改用当前 Windows 用户有写权限的本机绝对路径；不使用 UNC/设备路径。
- PDF 失败：先使用已生成的 DOCX；如需 PDF，安装/修复 Microsoft Word 或 LibreOffice。
- 修订冲突、结果过期或内容已锁定：刷新当前数据，按页面提示重新分析或生成；编辑锁定块前先主动解锁。
- 事实校验失败：补充更明确的真实素材，不要只写岗位关键词。
- 其他问题：检查 `logs/resume-generator.log`，日志会对手机号和邮箱脱敏。
