from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from app.errors import AppError, app_error


@dataclass(frozen=True, slots=True)
class PdfResult:
    path: Path
    page_count: int | None
    converter: str


def discover_libreoffice() -> str | None:
    for command in ("soffice", "libreoffice"):
        if resolved := shutil.which(command):
            return resolved
    if os.name == "nt":
        for variable in ("PROGRAMFILES", "PROGRAMFILES(X86)"):
            if base := os.getenv(variable):
                candidate = Path(base) / "LibreOffice" / "program" / "soffice.exe"
                if candidate.is_file():
                    return str(candidate)
    return None


class PdfRenderer:
    """Best-effort DOCX to PDF conversion with LibreOffice/Word fallback."""

    def __init__(self, *, timeout_seconds: float = 120) -> None:
        self.timeout_seconds = timeout_seconds

    def page_count(self, docx_path: Path) -> int | None:
        try:
            return self._word_page_count(docx_path)
        except Exception:
            return None

    def convert(self, docx_path: Path, output_path: Path) -> PdfResult:
        failures: list[str] = []
        libreoffice = discover_libreoffice()
        if libreoffice:
            try:
                return self._convert_with_libreoffice(libreoffice, docx_path, output_path)
            except Exception as exc:
                failures.append(f"libreoffice:{type(exc).__name__}")
        try:
            return self._convert_with_word(docx_path, output_path)
        except Exception as exc:
            failures.append(f"word:{type(exc).__name__}")
        raise app_error("PDF_CONVERSION_FAILED", technical=";".join(failures))

    def _convert_with_libreoffice(
        self,
        executable: str,
        docx_path: Path,
        output_path: Path,
    ) -> PdfResult:
        with tempfile.TemporaryDirectory(prefix="resume-pdf-") as directory:
            work = Path(directory)
            profile = work / "lo-profile"
            profile.mkdir()
            result = subprocess.run(
                (
                    executable,
                    "--headless",
                    f"-env:UserInstallation={profile.resolve().as_uri()}",
                    "--convert-to",
                    "pdf",
                    "--outdir",
                    str(work),
                    str(docx_path),
                ),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=self.timeout_seconds,
                check=False,
                shell=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
            )
            candidate = work / f"{docx_path.stem}.pdf"
            if result.returncode != 0 or not candidate.is_file() or candidate.stat().st_size == 0:
                raise RuntimeError("LibreOffice conversion failed")
            output_path.parent.mkdir(parents=True, exist_ok=True)
            os.replace(candidate, output_path)
        return PdfResult(path=output_path, page_count=None, converter="LibreOffice")

    def _word_page_count(self, docx_path: Path) -> int:
        import pythoncom
        from win32com.client import DispatchEx

        pythoncom.CoInitialize()
        word = None
        document = None
        try:
            word = DispatchEx("Word.Application")
            word.Visible = False
            word.DisplayAlerts = 0
            document = word.Documents.Open(
                str(docx_path.resolve()),
                ReadOnly=True,
                AddToRecentFiles=False,
                ConfirmConversions=False,
            )
            return int(document.ComputeStatistics(2))
        finally:
            if document is not None:
                try:
                    document.Close(False)
                except Exception:
                    pass
            if word is not None:
                try:
                    word.Quit()
                except Exception:
                    pass
            pythoncom.CoUninitialize()

    def _convert_with_word(self, docx_path: Path, output_path: Path) -> PdfResult:
        import pythoncom
        from win32com.client import DispatchEx

        output_path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="resume-word-pdf-", dir=output_path.parent) as directory:
            temporary_pdf = Path(directory) / "converted.pdf"
            pythoncom.CoInitialize()
            word = None
            document = None
            try:
                word = DispatchEx("Word.Application")
                word.Visible = False
                word.DisplayAlerts = 0
                document = word.Documents.Open(
                    str(docx_path.resolve()),
                    ReadOnly=True,
                    AddToRecentFiles=False,
                    ConfirmConversions=False,
                )
                pages = int(document.ComputeStatistics(2))
                document.ExportAsFixedFormat(
                    str(temporary_pdf),
                    17,
                    False,
                    0,
                    0,
                    1,
                    pages,
                    0,
                    True,
                    True,
                    0,
                    True,
                    True,
                    False,
                )
            finally:
                if document is not None:
                    try:
                        document.Close(False)
                    except Exception:
                        pass
                if word is not None:
                    try:
                        word.Quit()
                    except Exception:
                        pass
                pythoncom.CoUninitialize()
            if not temporary_pdf.is_file() or temporary_pdf.stat().st_size == 0:
                raise RuntimeError("Word did not create a PDF")
            os.replace(temporary_pdf, output_path)
        return PdfResult(path=output_path, page_count=pages, converter="Microsoft Word")

