"""Build a source bundle and a Python zipapp from an explicit release file list."""
import hashlib
from pathlib import Path
import tempfile
import zipapp
import zipfile

from main import VERSION

ROOT = Path(__file__).resolve().parent
APP = ("main.py", "doubao.py", "native.py", "member_mcp.py", "adapters.py", "board.py", "bridge.py", "transcripts.py", "runtime.py", "terminal.py", "subscriptions.py", "webui.py", "dsh.py", "releases.py", "providers.py", "membership.py", "ui.html")
SOURCE = APP + ("README.md", "README.en.md", ".gitignore", "build.py", "smoke.py", "web_smoke.py", "native_smoke.py", "test_releases.py", ".github/workflows/test.yml")


def build():
    out = ROOT / "dist"
    out.mkdir(exist_ok=True)
    stem = f"personal-agent-{VERSION}"
    source = out / f"{stem}-source.zip"
    app = out / "personal-agent.pyz"
    license_files = ("LICENSE",)
    with tempfile.TemporaryDirectory() as tmp:
        for name in APP + license_files:
            (Path(tmp) / name).write_bytes((ROOT / name).read_bytes())
        (Path(tmp) / "__main__.py").write_text("import main\nraise SystemExit(main.main())\n")
        zipapp.create_archive(tmp, app, interpreter="/usr/bin/env python3",
                              compressed=True)
    with zipfile.ZipFile(source, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in SOURCE + license_files:
            archive.write(ROOT / name, f"{stem}/{name}")
    hashes = [f"{hashlib.sha256(f.read_bytes()).hexdigest()}  {f.name}" for f in (source, app)]
    (out / "SHA256SUMS").write_text("\n".join(hashes) + "\n")
    print(*hashes, sep="\n")


if __name__ == "__main__":
    build()
