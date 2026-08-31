from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class AppError(Exception):
    """A safe, actionable error that can be returned to the local UI."""

    code: str
    message: str
    action: str
    technical: str | None = None

    def __str__(self) -> str:
        return f"{self.code}: {self.message}"

    def as_dict(self) -> dict[str, str]:
        payload = {
            "code": self.code,
            "message": self.message,
            "action": self.action,
        }
        return payload


ERRORS: dict[str, tuple[str, str]] = {
    "JD_EMPTY": ("岗位 JD 不能为空。", "请粘贴岗位描述后再生成。"),
    "EXPERIENCE_EMPTY": ("个人经历不能为空。", "请粘贴经历，或选择使用上次保存的经历。"),
    "INPUT_TOO_LONG": ("输入内容超过当前安全上限。", "请删去重复或无关内容后重试。"),
    "CACHE_EMPTY": ("没有找到上次保存的经历。", "请先粘贴并保存一次个人经历。"),
    "CACHE_READ_FAILED": ("无法读取本地经历缓存。", "请检查 data 目录权限，或重新粘贴经历。"),
    "CACHE_WRITE_FAILED": ("无法保存个人经历。", "请检查 data 目录权限和磁盘空间。"),
    "OUTPUT_DIR_INVALID": ("输出目录无效或不可写。", "请在页面中选择一个可写的本地目录。"),
    "CODEX_NOT_FOUND": ("没有找到 Codex CLI。", "请安装 Codex CLI，重启终端后运行 codex --version。"),
    "CODEX_NOT_LOGGED_IN": ("Codex CLI 尚未登录。", "请在终端运行 codex login，并使用 ChatGPT 账号完成登录。"),
    "CODEX_TIMEOUT": ("Codex 处理超时。", "请检查网络后重试；也可适当精简过长输入。"),
    "CODEX_FAILED": ("Codex 调用失败。", "请运行 codex login status 检查登录状态，再查看本地日志。"),
    "CODEX_EMPTY_OUTPUT": ("Codex 没有返回结果。", "请重试；若持续发生，请检查 Codex CLI 和网络。"),
    "CODEX_INVALID_JSON": ("Codex 返回的数据格式无效。", "服务已安全停止本次生成，请重试。"),
    "SCHEMA_VALIDATION_FAILED": ("AI 返回的数据不完整。", "服务已阻止生成不可靠文件，请重试。"),
    "FACT_GUARD_FAILED": ("生成内容未通过事实校验。", "请补充更明确的原始经历，或调整 JD 后重试。"),
    "CONTENT_OVERFLOW": ("事实安全的内容仍超过模板页数。", "请精简原始经历中的低相关信息，或在配置中提高目标页数。"),
    "TEMPLATE_INVALID": ("内置简历模板损坏或缺失。", "请重新安装项目文件，确保 backend/templates/base_resume.docx 存在。"),
    "DOCX_RENDER_FAILED": ("DOCX 生成失败。", "请检查输出目录权限和本地日志后重试。"),
    "PDF_CONVERSION_FAILED": ("PDF 转换失败，但 DOCX 已成功生成。", "可直接使用 DOCX；如需 PDF，请安装 LibreOffice 或 Microsoft Word。"),
    "JOB_NOT_FOUND": ("没有找到该生成任务。", "页面可能已刷新或服务已重启，请重新生成。"),
    "RESOURCE_NOT_FOUND": ("没有找到请求的数据。", "请刷新工作台后重试。"),
    "REVISION_CONFLICT": ("内容已在其他操作中更新。", "请刷新当前内容，确认后再提交修改。"),
    "INVALID_STATE": ("当前状态不允许执行此操作。", "请先完成工作台中提示的前置步骤。"),
    "PROFILE_REQUIRED": ("素材库还是空的。", "请先录入或导入个人真实经历。"),
    "ANALYSIS_REQUIRED": ("岗位尚未完成分析。", "请先分析当前岗位 JD。"),
    "STRATEGY_NOT_CONFIRMED": ("简历策略尚未确认。", "请查看并确认策略后再生成简历。"),
    "LOCKED_CONTENT": ("该内容已锁定。", "如需修改，请先主动解锁。"),
    "MATERIAL_REFERENCE_INVALID": ("AI 内容引用了不存在的素材。", "请刷新素材库后重新生成。"),
    "FACT_VALIDATION_FAILED": ("修改内容无法由所选素材支持。", "请使用真实素材中的技术、职责和数据重新表达。"),
    "AI_RESULT_STALE": ("AI 提案基于旧版本内容。", "请针对当前内容重新发起局部改写。"),
    "TASK_NOT_FOUND": ("没有找到该异步任务。", "请刷新工作台后重新执行该操作。"),
    "TASK_QUEUE_FULL": ("AI 任务队列已满。", "请等待当前任务完成后再提交。"),
    "VERSION_NOT_FOUND": ("没有找到该简历版本。", "请刷新版本列表后重试。"),
    "EXPORT_NOT_FOUND": ("导出文件不存在。", "请重新执行导出。"),
    "QUEUE_FULL": ("当前生成队列已满。", "请等待正在进行的任务完成后再提交。"),
    "SERVICE_STOPPING": ("服务正在停止。", "请重新启动服务后再提交生成任务。"),
    "LOCAL_ACCESS_DENIED": ("本地访问校验失败。", "请只通过本服务打开的 127.0.0.1 页面操作。"),
    "SETTINGS_WRITE_FAILED": ("无法保存输出目录设置。", "请检查项目 data 目录权限和磁盘空间。"),
    "OPEN_FILE_FAILED": ("无法打开生成文件。", "请从页面显示的路径手动打开文件。"),
    "INTERNAL_ERROR": ("服务遇到未预期错误。", "请查看本地日志后重试；原始输入不会被打印到日志。"),
}


def app_error(code: str, *, technical: str | None = None) -> AppError:
    message, action = ERRORS[code]
    return AppError(code=code, message=message, action=action, technical=technical)
