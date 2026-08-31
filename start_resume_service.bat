@echo off
setlocal EnableExtensions
chcp 65001 >nul

pushd "%~dp0"
if errorlevel 1 (
  echo [错误] 无法进入项目目录，请确认路径仍然存在。
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo [错误] 未找到本地 Python 环境，请先运行 install.bat。
  pause
  popd
  exit /b 1
)

".venv\Scripts\python.exe" -c "import sys; raise SystemExit(0 if sys.version_info[:2] in [(3, n) for n in range(11, 100)] else 1)" >nul 2>&1
if errorlevel 1 (
  echo [错误] .venv 不是可用的 Python 3.11+ 环境，请重新运行 install.bat。
  pause
  popd
  exit /b 1
)

if not exist "backend\main.py" (
  echo [错误] 未找到 backend\main.py，请确认项目文件完整。
  pause
  popd
  exit /b 1
)

if not exist "backend\templates\base_resume.docx" goto :project_incomplete
if not exist "ai\prompts\profile_import.md" goto :project_incomplete
if not exist "ai\prompts\jd_analysis.md" goto :project_incomplete
if not exist "ai\prompts\resume_strategy.md" goto :project_incomplete
if not exist "ai\prompts\resume_generation.md" goto :project_incomplete
if not exist "ai\prompts\block_rewrite.md" goto :project_incomplete
if not exist "ai\prompts\resume_review.md" goto :project_incomplete
if not exist "ai\schemas\profile_import.schema.json" goto :project_incomplete
if not exist "ai\schemas\jd_analysis.schema.json" goto :project_incomplete
if not exist "ai\schemas\resume_strategy.schema.json" goto :project_incomplete
if not exist "ai\schemas\resume_generation.schema.json" goto :project_incomplete
if not exist "ai\schemas\block_rewrite.schema.json" goto :project_incomplete
if not exist "ai\schemas\resume_review.schema.json" goto :project_incomplete

if not exist "frontend\dist\index.html" (
  echo [错误] 缺少 frontend\dist\index.html，无法加载生产页面。
  echo 最终用户请恢复完整 dist；开发者请按 README.md 重新构建前端。
  pause
  popd
  exit /b 1
)

if not exist "frontend\dist\assets\" (
  echo [错误] 缺少 frontend\dist\assets，生产页面构建不完整。
  pause
  popd
  exit /b 1
)

codex --version >nul 2>&1
if errorlevel 1 (
  echo [错误] 未找到 Codex CLI。请按 README.md 安装，并确认 codex 已加入 PATH。
  pause
  popd
  exit /b 1
)

codex login status >nul 2>&1
if errorlevel 1 (
  echo [错误] Codex CLI 尚未登录。请先运行 codex login。
  pause
  popd
  exit /b 1
)

echo 正在启动 AI 简历工作台 ...
".venv\Scripts\python.exe" "backend\main.py" %*
set "APP_EXIT=%ERRORLEVEL%"

if not "%APP_EXIT%"=="0" (
  echo.
  echo [错误] 服务已退出，退出码：%APP_EXIT%。请查看 logs\resume-generator.log。
  pause
)

popd
exit /b %APP_EXIT%

:project_incomplete
echo [错误] 项目文件不完整，请确认 backend、ai 目录和内置模板均已保留。
pause
popd
exit /b 1
