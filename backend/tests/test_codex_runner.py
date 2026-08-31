from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import ctypes
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from app.errors import AppError
from services.codex_runner import CodexRunner


HELP_OUTPUT = b"""
--ephemeral
--skip-git-repo-check
--ignore-user-config
--ignore-rules
--sandbox
--color
--output-schema
--output-last-message
"""

OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {"name": {"type": "string"}},
    "required": ["name"],
    "additionalProperties": False,
}


class FakeProcessRunner:
    def __init__(
        self,
        *,
        help_output: bytes = HELP_OUTPUT,
        login_returncode: int = 0,
        login_output: bytes = b"Logged in using ChatGPT\n",
        exec_returncode: int = 0,
        exec_payload: bytes | None = b'{"name":"Candidate"}',
        exec_stdout: bytes = b"",
        exec_stderr: bytes = b"",
        timeout_phase: str | None = None,
        not_found_phase: str | None = None,
    ) -> None:
        self.help_output = help_output
        self.login_returncode = login_returncode
        self.login_output = login_output
        self.exec_returncode = exec_returncode
        self.exec_payload = exec_payload
        self.exec_stdout = exec_stdout
        self.exec_stderr = exec_stderr
        self.timeout_phase = timeout_phase
        self.not_found_phase = not_found_phase
        self.calls: list[tuple[tuple[str, ...], dict[str, Any]]] = []
        self.exec_workdirs: list[Path] = []
        self.exec_schemas: list[dict[str, Any]] = []

    def __call__(
        self,
        args: Sequence[str],
        **kwargs: Any,
    ) -> subprocess.CompletedProcess[bytes]:
        argv = tuple(args)
        self.calls.append((argv, dict(kwargs)))
        phase = self._phase(argv)
        if self.not_found_phase == phase:
            raise FileNotFoundError(argv[0])

        if phase == "version":
            return self._completed(argv, stdout=b"codex-cli 0.150.0-alpha.8\n")
        if phase == "help":
            return self._completed(argv, stdout=self.help_output)
        if phase == "login":
            return self._completed(
                argv,
                returncode=self.login_returncode,
                stdout=self.login_output,
            )
        if phase != "exec":
            raise AssertionError(f"unexpected command: {argv!r}")

        working_dir = Path(kwargs["cwd"])
        self.exec_workdirs.append(working_dir)
        assert working_dir.is_dir()
        schema_path = working_dir / argv[argv.index("--output-schema") + 1]
        self.exec_schemas.append(json.loads(schema_path.read_text(encoding="utf-8")))
        result_path = working_dir / argv[argv.index("--output-last-message") + 1]
        if self.exec_payload is not None:
            result_path.write_bytes(self.exec_payload)

        if self.timeout_phase == "exec":
            raise subprocess.TimeoutExpired(
                cmd=argv,
                timeout=kwargs["timeout"],
                output=b"partial private output",
                stderr=b"partial private diagnostics",
            )
        return self._completed(
            argv,
            returncode=self.exec_returncode,
            stdout=self.exec_stdout,
            stderr=self.exec_stderr,
        )

    @staticmethod
    def _phase(argv: tuple[str, ...]) -> str:
        if argv[1:] == ("--version",):
            return "version"
        if argv[1:] == ("exec", "--help"):
            return "help"
        if argv[1:] == ("login", "status"):
            return "login"
        if len(argv) > 1 and argv[1] == "exec":
            return "exec"
        return "unknown"

    @staticmethod
    def _completed(
        argv: tuple[str, ...],
        *,
        returncode: int = 0,
        stdout: bytes = b"",
        stderr: bytes = b"",
    ) -> subprocess.CompletedProcess[bytes]:
        return subprocess.CompletedProcess(argv, returncode, stdout, stderr)


def exec_calls(fake: FakeProcessRunner) -> list[tuple[tuple[str, ...], dict[str, Any]]]:
    return [call for call in fake.calls if len(call[0]) > 1 and call[0][1] == "exec" and call[0][-1] == "-"]


def assert_error_code(code: str, callback: Any) -> AppError:
    with pytest.raises(AppError) as caught:
        callback()
    assert caught.value.code == code
    return caught.value


def test_probe_discovers_candidates_and_checks_version_help_login() -> None:
    located: list[str] = []

    def locator(candidate: str) -> str | None:
        located.append(candidate)
        return "C:/tools/codex.cmd" if candidate == "codex.cmd" else None

    fake = FakeProcessRunner()
    probe = CodexRunner(
        executable_locator=locator,
        process_runner=fake,
    ).probe()

    assert located == ["codex", "codex.cmd"]
    assert probe.executable == "C:/tools/codex.cmd"
    assert probe.version == "codex-cli 0.150.0-alpha.8"
    assert probe.auth_status == "Logged in using ChatGPT"
    assert [call[0][1:] for call in fake.calls] == [
        ("--version",),
        ("exec", "--help"),
        ("login", "status"),
    ]


def test_not_found_checks_all_supported_names_without_spawning() -> None:
    located: list[str] = []
    fake = FakeProcessRunner()

    def locator(candidate: str) -> None:
        located.append(candidate)
        return None

    error = assert_error_code(
        "CODEX_NOT_FOUND",
        lambda: CodexRunner(
            executable_locator=locator,
            process_runner=fake,
        ).probe(),
    )

    assert located == ["codex", "codex.cmd", "codex.exe"]
    assert fake.calls == []
    assert error.technical == "executable:not-found"


def test_spawn_not_found_maps_to_not_found() -> None:
    fake = FakeProcessRunner(not_found_phase="version")
    error = assert_error_code(
        "CODEX_NOT_FOUND",
        lambda: CodexRunner(executable="codex.exe", process_runner=fake).probe(),
    )
    assert error.technical == "version:not-found"


def test_probe_rejects_cli_missing_required_flags() -> None:
    fake = FakeProcessRunner(help_output=b"--ephemeral --output-schema")
    error = assert_error_code(
        "CODEX_FAILED",
        lambda: CodexRunner(executable="codex.exe", process_runner=fake).probe(),
    )
    assert error.technical is not None
    assert error.technical.startswith("unsupported-cli:missing=")


def test_login_failure_stops_before_exec() -> None:
    fake = FakeProcessRunner(login_returncode=1, login_output=b"Not logged in\n")
    error = assert_error_code(
        "CODEX_NOT_LOGGED_IN",
        lambda: CodexRunner(
            executable="codex.exe",
            process_runner=fake,
        ).generate("private prompt", OUTPUT_SCHEMA),
    )
    assert exec_calls(fake) == []
    assert "private prompt" not in str(error)
    assert "private prompt" not in (error.technical or "")


def test_generate_uses_exact_isolated_argv_and_utf8_stdin() -> None:
    prompt = "候选人：张三\n经历：支付项目 🚀"
    fake = FakeProcessRunner(exec_payload='{"name":"张三"}'.encode())
    runner = CodexRunner(
        executable="C:/tools/codex.exe",
        model="gpt-test",
        timeout_seconds=42,
        process_runner=fake,
    )

    assert runner.generate(prompt, OUTPUT_SCHEMA) == {"name": "张三"}

    [(argv, kwargs)] = exec_calls(fake)
    assert argv == (
        "C:/tools/codex.exe",
        "exec",
        "--ephemeral",
        "--skip-git-repo-check",
        "--ignore-user-config",
        "--ignore-rules",
        "--sandbox",
        "read-only",
        "--color",
        "never",
        "--model",
        "gpt-test",
        "--output-schema",
        "schema.json",
        "--output-last-message",
        "result.json",
        "-",
    )
    assert prompt not in argv
    assert kwargs["input"] == prompt.encode("utf-8")
    assert kwargs["timeout"] == 42
    assert kwargs["shell"] is False
    assert kwargs["check"] is False
    assert kwargs["stdout"] is subprocess.PIPE
    assert kwargs["stderr"] is subprocess.PIPE
    expected_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    assert kwargs["creationflags"] == expected_flags
    assert Path(kwargs["cwd"]).name.startswith("resume-codex-")
    assert fake.exec_schemas == [OUTPUT_SCHEMA]
    assert not fake.exec_workdirs[0].exists()


def test_cli_schema_omits_unsupported_constraints_but_local_validation_keeps_them() -> None:
    constrained_schema = {
        "type": "object",
        "properties": {
            "values": {
                "type": "array",
                "uniqueItems": True,
                "items": {"type": "string", "minLength": 2, "maxLength": 8},
            }
        },
        "required": ["values"],
        "additionalProperties": False,
    }
    fake = FakeProcessRunner(exec_payload=b'{"values":["ok","ok"]}')

    error = assert_error_code(
        "SCHEMA_VALIDATION_FAILED",
        lambda: CodexRunner(
            executable="codex.exe",
            process_runner=fake,
        ).generate("prompt", constrained_schema),
    )

    assert error.technical == "result-schema:validator=uniqueItems;path=values"
    assert fake.exec_schemas == [
        {
            "type": "object",
            "properties": {
                "values": {
                    "type": "array",
                    "items": {"type": "string"},
                }
            },
            "required": ["values"],
            "additionalProperties": False,
        }
    ]


def test_two_generations_never_resume_or_share_a_session_directory() -> None:
    fake = FakeProcessRunner()
    runner = CodexRunner(executable="codex.exe", process_runner=fake)

    assert runner.generate("first", OUTPUT_SCHEMA)["name"] == "Candidate"
    assert runner.generate_json("second", OUTPUT_SCHEMA)["name"] == "Candidate"

    calls = exec_calls(fake)
    assert len(calls) == 2
    assert fake.exec_workdirs[0] != fake.exec_workdirs[1]
    assert all("--ephemeral" in argv for argv, _ in calls)
    assert all("resume" not in argv and "session" not in argv for argv, _ in calls)
    assert all(not path.exists() for path in fake.exec_workdirs)


def test_timeout_discards_residual_result_and_cleans_temp_directory() -> None:
    fake = FakeProcessRunner(timeout_phase="exec", exec_payload=b'{"name":"stale"}')
    error = assert_error_code(
        "CODEX_TIMEOUT",
        lambda: CodexRunner(
            executable="codex.exe",
            process_runner=fake,
        ).generate("private prompt", OUTPUT_SCHEMA),
    )

    assert error.technical == "exec:timeout"
    assert error.__cause__ is None
    assert all(not path.exists() for path in fake.exec_workdirs)


def test_nonzero_exit_never_accepts_a_residual_result() -> None:
    fake = FakeProcessRunner(
        exec_returncode=7,
        exec_payload=b'{"name":"stale"}',
        exec_stderr=b"provider unavailable; private@example.com",
    )
    error = assert_error_code(
        "CODEX_FAILED",
        lambda: CodexRunner(
            executable="codex.exe",
            process_runner=fake,
        ).generate("private prompt", OUTPUT_SCHEMA),
    )

    assert error.technical == "exec:returncode=7"
    assert "private" not in str(error)
    assert "private" not in (error.technical or "")


def test_exec_auth_rejection_has_actionable_error() -> None:
    fake = FakeProcessRunner(
        exec_returncode=1,
        exec_payload=None,
        exec_stderr=b"Unauthorized: HTTP 401",
    )
    assert_error_code(
        "CODEX_NOT_LOGGED_IN",
        lambda: CodexRunner(
            executable="codex.exe",
            process_runner=fake,
        ).generate("prompt", OUTPUT_SCHEMA),
    )


@pytest.mark.parametrize("payload", [None, b" \r\n\t"])
def test_missing_or_empty_result_maps_to_empty_output(payload: bytes | None) -> None:
    fake = FakeProcessRunner(exec_payload=payload)
    assert_error_code(
        "CODEX_EMPTY_OUTPUT",
        lambda: CodexRunner(
            executable="codex.exe",
            process_runner=fake,
        ).generate("prompt", OUTPUT_SCHEMA),
    )


@pytest.mark.parametrize("payload", [b"{not-json", b"\xff\xfe\x00"])
def test_invalid_json_or_encoding_is_rejected(payload: bytes) -> None:
    fake = FakeProcessRunner(
        exec_payload=payload,
        exec_stdout=b'{"name":"stdout must not win"}',
    )
    error = assert_error_code(
        "CODEX_INVALID_JSON",
        lambda: CodexRunner(
            executable="codex.exe",
            process_runner=fake,
        ).generate("prompt", OUTPUT_SCHEMA),
    )
    assert error.__cause__ is None


def test_valid_json_that_misses_schema_is_rejected_without_value_leak() -> None:
    fake = FakeProcessRunner(exec_payload=b'{"unexpected":"private value"}')
    error = assert_error_code(
        "SCHEMA_VALIDATION_FAILED",
        lambda: CodexRunner(
            executable="codex.exe",
            process_runner=fake,
        ).generate("prompt", OUTPUT_SCHEMA),
    )

    assert error.technical is not None
    assert "private value" not in error.technical
    assert error.__cause__ is None


def test_invalid_output_schema_fails_before_any_process() -> None:
    fake = FakeProcessRunner()
    invalid_schema = {"type": 123}
    error = assert_error_code(
        "SCHEMA_VALIDATION_FAILED",
        lambda: CodexRunner(
            executable="codex.exe",
            process_runner=fake,
        ).generate("prompt", invalid_schema),
    )

    assert error.technical is not None
    assert error.technical.startswith("invalid-output-schema:")
    assert fake.calls == []


@pytest.mark.skipif(os.name != "nt", reason="Windows command launcher behavior")
def test_cmd_launcher_uses_comspec_without_shell_true() -> None:
    args = ("C:/Program Files/Codex/codex.cmd", "exec", "--ephemeral", "-")
    prepared = CodexRunner._prepare_spawn_args(args)
    assert Path(prepared[0]).name.casefold() in {"cmd.exe", "cmd"}
    assert prepared[1:4] == ("/d", "/s", "/c")
    assert "codex.cmd" in prepared[4]
    assert "--ephemeral" in prepared[4]


@pytest.mark.skipif(os.name != "nt", reason="Windows process-tree timeout behavior")
def test_real_timeout_terminates_descendant_process(tmp_path: Path) -> None:
    child_pid_path = tmp_path / "child.pid"
    child_code = "import time; time.sleep(30)"
    parent_code = (
        "import pathlib,subprocess,sys,time;"
        f"p=subprocess.Popen([sys.executable,'-c',{child_code!r}]);"
        f"pathlib.Path({str(child_pid_path)!r}).write_text(str(p.pid),encoding='utf-8');"
        "time.sleep(30)"
    )
    runner = CodexRunner(executable=sys.executable)

    error = assert_error_code(
        "CODEX_TIMEOUT",
        lambda: runner._invoke(
            (sys.executable, "-c", parent_code),
            cwd=tmp_path,
            timeout=0.75,
            phase="exec",
        ),
    )
    assert error.technical == "exec:timeout"
    assert child_pid_path.is_file()
    child_pid = int(child_pid_path.read_text(encoding="utf-8"))

    kernel32 = ctypes.windll.kernel32

    def is_running(pid: int) -> bool:
        handle = kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        try:
            exit_code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return False
            return exit_code.value == 259
        finally:
            kernel32.CloseHandle(handle)

    deadline = time.monotonic() + 3
    while is_running(child_pid) and time.monotonic() < deadline:
        time.sleep(0.05)
    try:
        assert not is_running(child_pid)
    finally:
        if is_running(child_pid):
            subprocess.run(
                ("taskkill", "/PID", str(child_pid), "/T", "/F"),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
                check=False,
            )
