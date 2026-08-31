from __future__ import annotations

import os
import re
import tempfile
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from app.errors import app_error


INVALID_WINDOWS_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
WHITESPACE = re.compile(r"\s+")
WINDOWS_RESERVED = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def sanitize_component(value: str, fallback: str, max_length: int = 48) -> str:
    cleaned = INVALID_WINDOWS_CHARS.sub("_", value or "")
    cleaned = WHITESPACE.sub(" ", cleaned).strip(" ._")
    if not cleaned:
        cleaned = fallback
    if cleaned.upper() in WINDOWS_RESERVED:
        cleaned = f"_{cleaned}"
    return cleaned[:max_length].rstrip(" ._") or fallback


def ensure_output_dir(path: Path) -> Path:
    try:
        raw = os.fspath(path)
        if os.name == "nt" and (
            raw.startswith(("\\\\", "//"))
            or raw.casefold().startswith(("\\\\?\\", "\\\\.\\"))
        ):
            raise OSError("network and device paths are not supported")
        path = path.expanduser().resolve()
        path.mkdir(parents=True, exist_ok=True)
        if not path.is_dir():
            raise OSError("output path is not a directory")
        with tempfile.NamedTemporaryFile(prefix=".resume-write-test-", dir=path, delete=True):
            pass
        return path
    except OSError as exc:
        raise app_error("OUTPUT_DIR_INVALID", technical=type(exc).__name__) from exc


@dataclass(slots=True)
class OutputReservation(AbstractContextManager["OutputReservation"]):
    docx_path: Path
    pdf_path: Path
    _committed: bool = False

    def commit_docx(self, temporary_docx: Path) -> None:
        try:
            os.replace(temporary_docx, self.docx_path)
            self._committed = True
        except OSError as exc:
            raise app_error("DOCX_RENDER_FAILED", technical=type(exc).__name__) from exc

    def release_pdf_placeholder(self) -> None:
        self.pdf_path.unlink(missing_ok=True)

    def __exit__(self, exc_type, exc, traceback) -> None:
        if not self._committed:
            self.docx_path.unlink(missing_ok=True)
        if self.pdf_path.exists() and self.pdf_path.stat().st_size == 0:
            self.pdf_path.unlink(missing_ok=True)


def _reserve_empty(path: Path) -> bool:
    try:
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        return False
    else:
        os.close(descriptor)
        return True


def reserve_output_pair(
    output_dir: Path,
    *,
    company: str,
    role: str,
    generated_on: date | None = None,
) -> OutputReservation:
    directory = ensure_output_dir(output_dir)
    company_part = sanitize_component(company, "", max_length=40) if company.strip() else ""
    role_part = sanitize_component(role, "定制简历", max_length=40)
    day = (generated_on or date.today()).strftime("%Y%m%d")
    base = "_".join(part for part in (company_part, role_part, day) if part)

    for index in range(1, 10_000):
        suffix = "" if index == 1 else f"_{index}"
        stem = f"{base}{suffix}"
        docx_path = directory / f"{stem}.docx"
        pdf_path = directory / f"{stem}.pdf"
        if pdf_path.exists() or not _reserve_empty(docx_path):
            continue
        if not _reserve_empty(pdf_path):
            docx_path.unlink(missing_ok=True)
            continue
        return OutputReservation(docx_path=docx_path, pdf_path=pdf_path)
    raise app_error("OUTPUT_DIR_INVALID", technical="too many filename collisions")


def open_local_path(path: Path) -> None:
    if not path.exists() or path.is_symlink():
        raise app_error("OPEN_FILE_FAILED", technical="path missing")
    try:
        if os.name == "nt":
            os.startfile(str(path))  # type: ignore[attr-defined]
        else:
            import subprocess

            subprocess.Popen(["xdg-open", str(path)])
    except OSError as exc:
        raise app_error("OPEN_FILE_FAILED", technical=type(exc).__name__) from exc
