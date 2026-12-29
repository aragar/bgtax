"""A PDF of the draft, to read on a phone. It is made by the Chrome or Edge on this computer, and nothing is uploaded."""
import os
import shutil
import subprocess
import tempfile
from pathlib import Path


def browser():
    names = ("msedge", "chrome", "google-chrome", "chromium", "chromium-browser", "microsoft-edge")
    places = [Path(os.environ[v]) / p for v in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA") if v in os.environ
              for p in ("Microsoft/Edge/Application/msedge.exe", "Google/Chrome/Application/chrome.exe")]
    places += [Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"), Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge")]
    return next((p for p in places if p.exists()), None) or next((w for n in names if (w := shutil.which(n))), None)


def save_pdf(page):
    """Writes the PDF next to the page. Returns None when there is no browser or it fails, because the draft doesn't depend on it."""
    program, out = browser(), page.with_suffix(".pdf")
    if not program:
        return None
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        made = Path(folder) / "draft.pdf"
        extra = ["--no-sandbox"] if hasattr(os, "geteuid") and os.geteuid() == 0 else []
        try:
            subprocess.run([program, "--headless", "--disable-gpu", "--no-first-run", "--disable-background-networking", "--disable-component-update", "--disable-sync", *extra, f"--user-data-dir={folder}/profile", "--no-pdf-header-footer",
                            f"--print-to-pdf={made}", page.resolve().as_uri()], capture_output=True, timeout=60, check=True)
            out.write_bytes(made.read_bytes())
        except (OSError, subprocess.SubprocessError):
            return None
    return out
