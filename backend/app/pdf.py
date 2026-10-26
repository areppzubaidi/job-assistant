import shutil
import subprocess
import tempfile
from pathlib import Path


class PdfUnavailable(Exception):
    """LibreOffice is not installed on this server."""


class PdfConversionError(Exception):
    pass


def docx_to_pdf(docx_bytes: bytes) -> bytes:
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        raise PdfUnavailable()
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "resume.docx"
        src.write_bytes(docx_bytes)
        cmd = [
            soffice,
            "--headless",
            "--norestore",
            f"-env:UserInstallation=file://{tmp}/lo-profile",
            "--convert-to",
            "pdf",
            "--outdir",
            tmp,
            str(src),
        ]
        try:
            subprocess.run(cmd, check=True, timeout=90, capture_output=True)
        except (subprocess.SubprocessError, OSError) as exc:
            raise PdfConversionError(type(exc).__name__) from exc
        out = Path(tmp) / "resume.pdf"
        if not out.exists():
            raise PdfConversionError("no output")
        data = out.read_bytes()
    if not data.startswith(b"%PDF"):
        raise PdfConversionError("invalid output")
    return data
