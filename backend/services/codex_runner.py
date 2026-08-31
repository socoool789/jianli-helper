from __future__ import annotations

import json
import os
import re
import signal
import shutil
import subprocess
import tempfile
import threading
from copy import deepcopy
from contextlib import suppress
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol, TypeAlias

from jsonschema import exceptions as jsonschema_exceptions
from jsonschema import validators

from app.errors import AppError, app_error


JsonSchema: TypeAlias = Mapping[str, Any]
ProcessOutput: TypeAlias = bytes | str | None


class ProcessRunner(Protocol):
    def __call__(
        self,
        args: Sequence[str],
        **kwargs: Any,
    ) -> subprocess.CompletedProcess[bytes]: ...


@dataclass(frozen=True, slots=True)
class CodexProbe:
    """Verified local Codex CLI information safe to expose to the UI."""

    executable: str
    version: str
    auth_status: str


_EXECUTABLE_CANDIDATES = ("codex", "codex.cmd", "codex.exe")
_REQUIRED_EXEC_FLAGS = (
    "--ephemeral",
    "--skip-git-repo-check",
    "--ignore-user-config",
    "--ignore-rules",
    "--sandbox",
    "--color",
    "--output-schema",
    "--output-last-message",
)
_NOT_LOGGED_IN_MARKERS = (
    "not logged in",
    "not authenticated",
    "authentication required",
    "please run codex login",
    "run `codex login`",
)
_AUTH_REJECTED_MARKERS = _NOT_LOGGED_IN_MARKERS + (
    "unauthorized",
    "invalid api key",
    "invalid access token",
    "token expired",
    "authentication failed",
    "http 401",
    "status 401",
    "http 403",
    "status 403",
)
_MODEL_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")
_TERMINATION_GRACE_SECONDS = 5.0

# Codex structured output accepts the OpenAI Structured Outputs subset rather
# than every keyword understood by jsonschema.  These constraints are still
# enforced against the returned payload by ``validator`` below; they are only
# removed from the schema handed to the CLI so a valid application schema does
# not get rejected before inference starts.
_CLI_UNSUPPORTED_SCHEMA_KEYWORDS = frozenset(
    {
        "allOf",
        "dependentRequired",
        "dependentSchemas",
        "else",
        "if",
        "maxLength",
        "minLength",
        "not",
        "then",
        "uniqueItems",
    }
)


def _decode_diagnostic(value: ProcessOutput) -> str:
    """Decode process metadata for classification, never for logging or display."""

    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


class CodexRunner:
    """Run isolated, schema-constrained Codex CLI generations.

    Prompts are sent only through UTF-8 stdin. This class deliberately does not
    log prompts, stdout, stderr, or generated data because resumes contain PII.
    Failures are translated to the application's safe ``AppError`` contract.
    """

    def __init__(
        self,
        *,
        executable: str | os.PathLike[str] | None = None,
        model: str | None = None,
        timeout_seconds: float = 300,
        probe_timeout_seconds: float = 10,
        process_runner: ProcessRunner | None = None,
        executable_locator: Callable[[str], str | None] | None = None,
    ) -> None:
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        if probe_timeout_seconds <= 0:
            raise ValueError("probe_timeout_seconds must be positive")

        self._configured_executable = (
            os.fspath(executable) if executable is not None else None
        )
        self.model = model.strip() if model and model.strip() else None
        if self.model is not None and not _MODEL_NAME.fullmatch(self.model):
            raise ValueError("model contains unsupported characters")
        self.timeout_seconds = float(timeout_seconds)
        self.probe_timeout_seconds = float(probe_timeout_seconds)
        self._uses_default_runner = process_runner is None
        self._process_runner = process_runner or subprocess.run
        self._executable_locator = executable_locator or shutil.which
        self._active_lock = threading.RLock()
        self._active_processes: dict[int, tuple[subprocess.Popen[bytes], Any | None]] = {}
        self._cancelled = threading.Event()

    def cancel_all(self) -> None:
        """Permanently cancel this runner and terminate every active process tree."""

        self._cancelled.set()
        with self._active_lock:
            active = list(self._active_processes.values())
        for process, job_handle in active:
            self._terminate_process_tree(process, job_handle)

    def probe(self) -> CodexProbe:
        """Verify executable, required exec flags, and cached login state."""

        executable = self._resolve_executable()

        version_result = self._invoke(
            (executable, "--version"),
            timeout=self.probe_timeout_seconds,
            phase="version",
        )
        if version_result.returncode != 0:
            raise app_error(
                "CODEX_FAILED",
                technical=f"version:returncode={version_result.returncode}",
            )
        version = _decode_diagnostic(version_result.stdout).strip()
        if not version:
            raise app_error("CODEX_FAILED", technical="version:empty-output")

        help_result = self._invoke(
            (executable, "exec", "--help"),
            timeout=self.probe_timeout_seconds,
            phase="help",
        )
        if help_result.returncode != 0:
            raise app_error(
                "CODEX_FAILED",
                technical=f"help:returncode={help_result.returncode}",
            )
        help_text = "\n".join(
            (
                _decode_diagnostic(help_result.stdout),
                _decode_diagnostic(help_result.stderr),
            )
        )
        missing_flags = tuple(
            flag for flag in _REQUIRED_EXEC_FLAGS if flag not in help_text
        )
        if missing_flags:
            raise app_error(
                "CODEX_FAILED",
                technical="unsupported-cli:missing=" + ",".join(missing_flags),
            )

        login_result = self._invoke(
            (executable, "login", "status"),
            timeout=self.probe_timeout_seconds,
            phase="login-status",
        )
        login_text = "\n".join(
            (
                _decode_diagnostic(login_result.stdout),
                _decode_diagnostic(login_result.stderr),
            )
        ).strip()
        if login_result.returncode != 0:
            if self._contains_marker(login_text, _NOT_LOGGED_IN_MARKERS):
                raise app_error(
                    "CODEX_NOT_LOGGED_IN",
                    technical=f"login-status:returncode={login_result.returncode}",
                )
            raise app_error(
                "CODEX_FAILED",
                technical=f"login-status:returncode={login_result.returncode}",
            )

        return CodexProbe(
            executable=executable,
            version=version,
            auth_status=login_text or "authenticated",
        )

    def generate(
        self,
        prompt: str,
        output_schema: JsonSchema,
        *,
        timeout_seconds: float | None = None,
    ) -> dict[str, Any]:
        """Generate and validate one independent JSON object.

        The result file is authoritative. Stdout and stderr are used only to
        classify process failures and are never included in an ``AppError``.
        """

        if self._cancelled.is_set():
            raise app_error("SERVICE_STOPPING", technical="runner-cancelled")

        validator = self._build_validator(output_schema)
        probe = self.probe()
        timeout = self.timeout_seconds if timeout_seconds is None else timeout_seconds
        if timeout <= 0:
            raise ValueError("timeout_seconds must be positive")

        try:
            with tempfile.TemporaryDirectory(prefix="resume-codex-") as directory:
                working_dir = Path(directory)
                schema_path = working_dir / "schema.json"
                result_path = working_dir / "result.json"
                try:
                    schema_path.write_text(
                        json.dumps(
                            self._schema_for_cli(output_schema),
                            ensure_ascii=False,
                            separators=(",", ":"),
                        ),
                        encoding="utf-8",
                        newline="\n",
                    )
                except (OSError, TypeError, ValueError) as exc:
                    raise app_error(
                        "SCHEMA_VALIDATION_FAILED",
                        technical=f"schema-write:{type(exc).__name__}",
                    ) from None

                args = self._build_exec_args(probe.executable)
                result = self._invoke(
                    args,
                    input_bytes=prompt.encode("utf-8"),
                    cwd=working_dir,
                    timeout=float(timeout),
                    phase="exec",
                )
                if result.returncode != 0:
                    diagnostic = "\n".join(
                        (
                            _decode_diagnostic(result.stdout),
                            _decode_diagnostic(result.stderr),
                        )
                    )
                    code = (
                        "CODEX_NOT_LOGGED_IN"
                        if self._contains_marker(diagnostic, _AUTH_REJECTED_MARKERS)
                        else "CODEX_FAILED"
                    )
                    raise app_error(
                        code,
                        technical=f"exec:returncode={result.returncode}",
                    )

                payload = self._read_result(result_path)
                validation_error = next(validator.iter_errors(payload), None)
                if validation_error is not None:
                    path = ".".join(str(part) for part in validation_error.path)
                    location = path or "$"
                    raise app_error(
                        "SCHEMA_VALIDATION_FAILED",
                        technical=(
                            "result-schema:"
                            f"validator={validation_error.validator};path={location}"
                        ),
                    ) from None
                if not isinstance(payload, dict):
                    raise app_error(
                        "SCHEMA_VALIDATION_FAILED",
                        technical="result-schema:root-not-object",
                    )
                return payload
        except AppError:
            raise
        except OSError as exc:
            raise app_error(
                "CODEX_FAILED",
                technical=f"temporary-directory:{type(exc).__name__}",
            ) from None

    def generate_json(
        self,
        prompt: str,
        output_schema: JsonSchema,
        *,
        timeout_seconds: float | None = None,
    ) -> dict[str, Any]:
        """Compatibility alias with an explicit output-format name."""

        return self.generate(
            prompt,
            output_schema,
            timeout_seconds=timeout_seconds,
        )

    def _resolve_executable(self) -> str:
        if self._configured_executable is not None:
            return self._configured_executable
        for candidate in _EXECUTABLE_CANDIDATES:
            if resolved := self._executable_locator(candidate):
                return resolved
        raise app_error("CODEX_NOT_FOUND", technical="executable:not-found")

    def _build_exec_args(self, executable: str) -> tuple[str, ...]:
        args = [
            executable,
            "exec",
            "--ephemeral",
            "--skip-git-repo-check",
            "--ignore-user-config",
            "--ignore-rules",
            "--sandbox",
            "read-only",
            "--color",
            "never",
        ]
        if self.model is not None:
            args.extend(("--model", self.model))
        args.extend(
            (
                "--output-schema",
                "schema.json",
                "--output-last-message",
                "result.json",
                "-",
            )
        )
        return tuple(args)

    def _invoke(
        self,
        args: Sequence[str],
        *,
        input_bytes: bytes = b"",
        cwd: Path | None = None,
        timeout: float,
        phase: str,
    ) -> subprocess.CompletedProcess[bytes]:
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        spawn_args = self._prepare_spawn_args(args) if self._uses_default_runner else tuple(args)
        try:
            if self._uses_default_runner:
                return self._run_default_process(
                    spawn_args,
                    input_bytes=input_bytes,
                    cwd=cwd,
                    timeout=timeout,
                    creation_flags=creation_flags,
                    phase=phase,
                )
            return self._process_runner(
                spawn_args,
                input=input_bytes,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=os.fspath(cwd) if cwd is not None else None,
                timeout=timeout,
                check=False,
                shell=False,
                creationflags=creation_flags,
            )
        except AppError:
            raise
        except FileNotFoundError:
            raise app_error("CODEX_NOT_FOUND", technical=f"{phase}:not-found") from None
        except subprocess.TimeoutExpired:
            raise app_error("CODEX_TIMEOUT", technical=f"{phase}:timeout") from None
        except OSError as exc:
            raise app_error(
                "CODEX_FAILED",
                technical=f"{phase}:{type(exc).__name__}",
            ) from None

    def _run_default_process(
        self,
        args: Sequence[str],
        *,
        input_bytes: bytes,
        cwd: Path | None,
        timeout: float,
        creation_flags: int,
        phase: str,
    ) -> subprocess.CompletedProcess[bytes]:
        """Run one process with a bounded, whole-tree timeout.

        On Windows, Codex can be reached through ``codex.cmd`` and therefore
        has at least one descendant process. A Job Object makes timeout and
        service shutdown terminate the complete tree instead of only cmd.exe.
        """

        if self._cancelled.is_set():
            raise app_error("SERVICE_STOPPING", technical=f"{phase}:cancelled")
        if os.name == "nt":
            creation_flags |= getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        process = subprocess.Popen(
            tuple(args),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=os.fspath(cwd) if cwd is not None else None,
            shell=False,
            creationflags=creation_flags,
            start_new_session=os.name != "nt",
        )
        job_handle = self._assign_windows_job(process)
        with self._active_lock:
            self._active_processes[process.pid] = (process, job_handle)
        try:
            try:
                stdout, stderr = process.communicate(input=input_bytes, timeout=timeout)
            except subprocess.TimeoutExpired:
                self._terminate_process_tree(process, job_handle)
                self._bounded_reap(process)
                raise app_error("CODEX_TIMEOUT", technical=f"{phase}:timeout") from None
            if self._cancelled.is_set():
                raise app_error("SERVICE_STOPPING", technical=f"{phase}:cancelled")
            return subprocess.CompletedProcess(tuple(args), process.returncode, stdout, stderr)
        finally:
            with self._active_lock:
                self._active_processes.pop(process.pid, None)
            # KILL_ON_JOB_CLOSE also cleans up an unexpected descendant that
            # outlived an otherwise successful launcher process.
            self._close_windows_job(job_handle)

    @staticmethod
    def _assign_windows_job(process: subprocess.Popen[bytes]) -> Any | None:
        if os.name != "nt":
            return None
        job_handle: Any | None = None
        try:
            import win32job

            job_handle = win32job.CreateJobObject(None, "")
            information = win32job.QueryInformationJobObject(
                job_handle,
                win32job.JobObjectExtendedLimitInformation,
            )
            information["BasicLimitInformation"]["LimitFlags"] |= (
                win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            )
            win32job.SetInformationJobObject(
                job_handle,
                win32job.JobObjectExtendedLimitInformation,
                information,
            )
            win32job.AssignProcessToJobObject(job_handle, process._handle)  # type: ignore[attr-defined]
            return job_handle
        except Exception:
            CodexRunner._close_windows_job(job_handle)
            return None

    @staticmethod
    def _close_windows_job(job_handle: Any | None) -> None:
        if job_handle is None:
            return
        with suppress(Exception):
            import win32api

            win32api.CloseHandle(job_handle)

    @staticmethod
    def _terminate_process_tree(
        process: subprocess.Popen[bytes],
        job_handle: Any | None,
    ) -> None:
        if process.poll() is not None:
            return
        if os.name == "nt":
            # Enumerate and terminate descendants while the launcher PID still
            # exists. Assignment to a Job Object happens immediately after
            # CreateProcess, but an extremely fast .cmd launcher can create a
            # child in that small interval; taskkill /T closes that race.
            with suppress(Exception):
                subprocess.run(
                    ("taskkill", "/PID", str(process.pid), "/T", "/F"),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=_TERMINATION_GRACE_SECONDS,
                    check=False,
                    shell=False,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            if job_handle is not None:
                try:
                    import win32job

                    win32job.TerminateJobObject(job_handle, 1)
                except Exception:
                    pass
        else:
            with suppress(ProcessLookupError, PermissionError, OSError):
                os.killpg(os.getpgid(process.pid), signal.SIGKILL)
        if process.poll() is None:
            with suppress(Exception):
                process.kill()

    @staticmethod
    def _bounded_reap(process: subprocess.Popen[bytes]) -> None:
        try:
            process.communicate(timeout=_TERMINATION_GRACE_SECONDS)
            return
        except (subprocess.TimeoutExpired, OSError):
            pass
        for stream in (process.stdin, process.stdout, process.stderr):
            if stream is not None:
                with suppress(OSError):
                    stream.close()
        with suppress(Exception):
            process.kill()
        with suppress(Exception):
            process.wait(timeout=2)

    @staticmethod
    def _prepare_spawn_args(args: Sequence[str]) -> tuple[str, ...]:
        """Run Windows batch launchers without enabling shell=True.

        npm installations often expose ``codex.cmd``. CreateProcess cannot
        reliably execute a batch file directly, so it is passed explicitly to
        the trusted system command processor while prompt data remains on
        stdin and never enters this command line.
        """

        normalized = tuple(os.fspath(item) for item in args)
        if os.name != "nt" or Path(normalized[0]).suffix.casefold() not in {".cmd", ".bat"}:
            return normalized
        command_processor = os.environ.get("COMSPEC") or shutil.which("cmd.exe") or "cmd.exe"
        return (
            command_processor,
            "/d",
            "/s",
            "/c",
            subprocess.list2cmdline(normalized),
        )

    @staticmethod
    def _build_validator(output_schema: JsonSchema) -> Any:
        try:
            validator_class = validators.validator_for(output_schema)
            validator_class.check_schema(output_schema)
            return validator_class(output_schema)
        except (jsonschema_exceptions.SchemaError, TypeError, ValueError) as exc:
            raise app_error(
                "SCHEMA_VALIDATION_FAILED",
                technical=f"invalid-output-schema:{type(exc).__name__}",
            ) from None

    @classmethod
    def _schema_for_cli(cls, schema: JsonSchema) -> dict[str, Any]:
        """Return a detached Codex-compatible schema without weakening gates.

        The original schema is retained by ``generate`` and used for local
        validation after the CLI returns.  Property and definition *names* are
        copied verbatim; only schema keywords are filtered.
        """

        def convert(node: Any, *, schema_node: bool = True) -> Any:
            if isinstance(node, Mapping):
                converted: dict[str, Any] = {}
                for key, value in node.items():
                    if schema_node and key in _CLI_UNSUPPORTED_SCHEMA_KEYWORDS:
                        continue
                    if schema_node and key in {"properties", "$defs", "definitions"}:
                        converted[key] = {
                            child_name: convert(child_schema)
                            for child_name, child_schema in value.items()
                        }
                    else:
                        converted[key] = convert(value, schema_node=schema_node)
                return converted
            if isinstance(node, list):
                return [convert(item, schema_node=schema_node) for item in node]
            return deepcopy(node)

        return convert(schema)

    @staticmethod
    def _read_result(result_path: Path) -> Any:
        try:
            raw = result_path.read_bytes()
        except FileNotFoundError:
            raise app_error(
                "CODEX_EMPTY_OUTPUT",
                technical="result-file:missing",
            ) from None
        except OSError as exc:
            raise app_error(
                "CODEX_FAILED",
                technical=f"result-file:{type(exc).__name__}",
            ) from None
        if not raw.strip():
            raise app_error("CODEX_EMPTY_OUTPUT", technical="result-file:empty")
        try:
            text = raw.decode("utf-8-sig")
            return json.loads(text)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise app_error(
                "CODEX_INVALID_JSON",
                technical=f"result-json:{type(exc).__name__}",
            ) from None

    @staticmethod
    def _contains_marker(text: str, markers: Sequence[str]) -> bool:
        normalized = text.casefold()
        return any(marker in normalized for marker in markers)


__all__ = ["CodexProbe", "CodexRunner"]
