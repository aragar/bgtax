"""Builds the web page: python tools/build_page.py <out> [--pyodide URL]

The result is a folder of plain files that any web host can serve. The Python runtime is copied in, and the browser then
blocks every connection to other hosts. With --pyodide only the runtime's data is copied in, as text, and its scripts load
from that address. That is for hosts that don't serve such files, and there the host's own policy decides what is blocked.
"""
import argparse
import base64
import json
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
FIXED = dict(re.findall(r"^([\w-]+)==(\S+)", (ROOT / "requirements" / "checks.txt").read_text("utf-8"), re.M))
LIBRARIES = {name: FIXED[name] for name in ("pdfplumber", "pdfminer-six", "openpyxl", "et-xmlfile")}         # the versions that the checks ran with
PYODIDE = "314.0.8"
RUNTIME = ("pyodide.mjs", "pyodide.asm.mjs", "pyodide.asm.wasm", "python_stdlib.zip", "pyodide-lock.json")
POLICY = ("default-src 'none'; script-src 'self' 'unsafe-inline' 'wasm-unsafe-eval' blob:; worker-src blob:; connect-src 'self'; "
          "style-src 'unsafe-inline'; form-action 'none'; base-uri 'none'")


def packages():
    """The app and its libraries as {path: text}. Tables for Asian fonts are left out, because no statement needs them."""
    out, notices = {}, []
    for path in sorted((ROOT / "src").rglob("*")):
        if path.suffix in (".py", ".toml", ".csv", ".txt"):
            out[path.relative_to(ROOT / "src").as_posix()] = path.read_text("utf-8")
    with tempfile.TemporaryDirectory() as folder:
        subprocess.run([sys.executable, "-m", "pip", "download", "-q", "--no-deps", "--only-binary", ":all:", "-d", folder,
                        *(f"{n}=={v}" for n, v in LIBRARIES.items())], check=True)
        for wheel in sorted(Path(folder).glob("*.whl")):
            with zipfile.ZipFile(wheel) as z:
                for name in z.namelist():
                    if ".dist-info/" in name:
                        if "licen" in name.lower() and not name.endswith("/"):
                            notices.append(f"{wheel.name}\n\n{z.read(name).decode('utf-8', 'replace')}")
                    elif name.endswith(".py"):
                        out[name] = z.read(name).decode("utf-8")
    return out, notices


def python_from(page, pyodide):
    """The page says so when Python doesn't come with it."""
    host, here = urlsplit(pyodide).hostname, "sends them nowhere."
    if not host:
        sys.exit("--pyodide needs a full address, such as https://example.com/pyodide/")
    assert page.count(here) == 1
    return page.replace(here, f"{here} Python itself is loaded from {host}.")


def build(out, pyodide=None):
    from bgtax import cli, web                       # noqa: F401
    web_files = {p.name: p.read_text("utf-8") for p in (ROOT / "web").iterdir()}
    from bgtax import guide, words
    from bgtax.screen import CSS
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    files, notices = packages()
    (out / "packages.json").write_text(json.dumps(files, ensure_ascii=False, separators=(",", ":")).replace('","', '",\n"'), "utf-8")
    with tempfile.TemporaryDirectory() as folder:
        subprocess.run(["npm", "pack", "--silent", f"pyodide@{PYODIDE}"], cwd=folder, check=True, capture_output=True)
        with tarfile.open(next(Path(folder).glob("*.tgz"))) as t:
            runtime = {name: t.extractfile(f"package/{name}").read() for name in RUNTIME}
    if pyodide:
        (out / "runtime.json").write_text(json.dumps({n: base64.b64encode(b).decode() for n, b in runtime.items() if not n.endswith(".mjs")}))
    else:
        (out / "pyodide").mkdir()
        for name, data in runtime.items():
            (out / "pyodide" / name).write_bytes(data)
    notices.append(f"Pyodide {PYODIDE} (https://pyodide.org), Mozilla Public License 2.0: https://github.com/pyodide/pyodide\n"
                   "It includes CPython, Python Software Foundation License: https://docs.python.org/3/license.html")
    (out / "notices.txt").write_text("\n\n----\n\n".join(notices), "utf-8")
    years = sorted((int(p.stem) for p in (ROOT / "src/bgtax/rules").glob("*.toml")), reverse=True)
    inside = lambda value: json.dumps(value, ensure_ascii=False).replace("<", "\\u003c")
    js = f"{guide.SCRIPT}\n{web_files['words.js']}\n{web_files['app.js']}"
    for mark, value in (("/*pairs*/{texts: {}, values: {}, names: {}}", words.pairs()), ("/*years*/[2026]", years), ("/*uses*/{}", web.about(years[0])["uses"]), ("/*csv*/{}", web.about(years[0])["csv"]), ("/*extra*/{}", web.about(years[0])["extra"]), ("/*guides*/{}", web.about(years[0])["guides"]), ("/*countries*/[]", web.about(years[0])["countries"]), ('/*pyodide*/"pyodide/"', pyodide or "pyodide/"), ('/*runtime*/""', "runtime.json" if pyodide else ""), ('/*worker*/""', web_files["worker.js"])):
        assert js.count(mark) == 1, mark
        js = js.replace(mark, inside(value))
    page = python_from(web_files["index.html"], pyodide) if pyodide else web_files["index.html"]
    policy = "" if pyodide else f'<meta http-equiv="Content-Security-Policy" content="{POLICY}">'
    for mark, value in (("<!--policy-->", policy), ("/*css*/", CSS + guide.CSS + web_files["style.css"]), ("/*js*/", js)):
        assert page.count(mark) == 1, mark
        page = page.replace(mark, value)
    (out / "index.html").write_text(page, "utf-8")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("--pyodide", help="address of the Python runtime, ending in /")
    a = ap.parse_args()
    build(a.out, a.pyodide)
    print(f"Built {a.out}: {sum(p.stat().st_size for p in a.out.rglob('*') if p.is_file()) / 1e6:.1f} MB")
