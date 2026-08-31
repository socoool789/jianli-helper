@echo off
setlocal EnableExtensions
chcp 65001 >nul

pushd "%~dp0"
if errorlevel 1 (
  echo [错误] 无法进入项目目录，请确认路径仍然存在。
  pause
  exit /b 1
)

echo [1/5] 检查 Python 3.11+ ...
python --version >nul 2>&1
if errorlevel 1 goto :python_missing
python -c "import sys; raise SystemExit(0 if sys.version_info[:2] in [(3, n) for n in range(11, 100)] else 1)" >nul 2>&1
if errorlevel 1 goto :python_too_old

echo [2/5] 检查运行所需的项目文件 ...
if not exist "backend\requirements.txt" goto :project_incomplete
if not exist "backend\main.py" goto :project_incomplete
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
if not exist "frontend\dist\index.html" goto :frontend_missing
if not exist "frontend\dist\assets\" goto :frontend_missing

echo [3/5] 创建本地 Python 虚拟环境 ...
if not exist ".venv\Scripts\python.exe" (
  python -m venv ".venv"
  if errorlevel 1 goto :failed
)
".venv\Scripts\python.exe" -c "import sys; raise SystemExit(0 if sys.version_info[:2] in [(3, n) for n in range(11, 100)] else 1)" >nul 2>&1
if errorlevel 1 goto :venv_too_old

echo [4/5] 安装后端依赖 ...
".venv\Scripts\python.exe" -m pip install --upgrade pip
if errorlevel 1 goto :failed
".venv\Scripts\python.exe" -m pip install -r "backend\requirements.txt"
if errorlevel 1 goto :failed

echo [5/5] 检查 Codex CLI ...
codex --version >nul 2>&1
if errorlevel 1 goto :codex_missing
codex login status >nul 2>&1
if errorlevel 1 goto :codex_login_required
echo Codex CLI 已安装并已登录。
goto :success

:codex_missing
echo [提示] Python 依赖已安装，但未找到 Codex CLI。
echo 请按 README.md 中的官方链接安装，重新打开终端后运行 codex --version。
goto :success

:codex_login_required
echo [提示] Codex CLI 已安装，但尚未确认登录状态。
echo 请运行 codex login，然后使用 ChatGPT 账号完成登录。
goto :success

:success
echo.
echo 安装完成。确认 Codex 已登录后，运行 start_resume_service.bat。
pause
popd
exit /b 0

:python_missing
echo.
echo [错误] 未找到 Python。请安装 Python 3.11 或更高版本并重新打开此窗口。
goto :failed_cleanup

:python_too_old
echo.
echo [错误] Python 版本低于 3.11。请升级后重试。
goto :failed_cleanup

:venv_too_old
echo.
echo [错误] 现有 .venv 不是可用的 Python 3.11+ 环境。
echo 请移走旧的 .venv，确认 python --version 后重新运行 install.bat。
goto :failed_cleanup

:frontend_missing
echo.
echo [错误] 缺少 frontend\dist 的生产构建产物。
echo 最终用户请恢复完整 dist；开发者请按 README.md 使用 Node 20.19+ 与 pnpm 重建。
goto :failed_cleanup

:project_incomplete
echo.
echo [错误] 项目文件不完整，请确认 backend、ai 目录和内置模板均已保留。
goto :failed_cleanup

:failed
echo.
echo [错误] 安装依赖失败，请查看上方输出后重试。

:failed_cleanup
pause
popd
exit /b 1
