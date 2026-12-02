"""Verify and install the runtime kit. Run from the extracted ZIP root."""

from __future__ import annotations

import hashlib
import argparse
import json
import shutil
import subprocess
import sys
import venv
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify-only", action="store_true", help="Check archive integrity without installing packages")
    args = parser.parse_args()
    manifest = json.loads((ROOT / "bundle_manifest.json").read_text(encoding="utf-8"))
    for relative, expected in manifest["sha256"].items():
        file = (ROOT / relative).resolve()
        if not file.is_relative_to(ROOT) or not file.is_file():
            raise SystemExit(f"Missing or unsafe bundle file: {relative}")
        actual = hashlib.sha256(file.read_bytes()).hexdigest()
        if actual != expected:
            raise SystemExit(f"Bundle checksum mismatch: {relative}. Re-extract the original ZIP.")
    print(f"Verified {len(manifest['sha256'])} files from commit {manifest['source_commit']}.")
    if args.verify_only:
        return
    if sys.version_info < (3, 11):
        raise SystemExit("Python 3.11 or newer is required. Install it, then rerun bootstrap.py.")
    if not shutil.which("curl"):
        raise SystemExit("curl is required on PATH. Install it, then rerun bootstrap.py.")
    venv_dir = ROOT / ".venv"
    if not venv_dir.exists():
        venv.EnvBuilder(with_pip=True).create(venv_dir)
    python = venv_dir / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    req = ROOT / "plugin/microcap-leads/requirements.txt"
    subprocess.run([str(python), "-m", "pip", "install", "-r", str(req)], check=True)
    subprocess.run([str(python), "-c", "import yfinance, pandas, sklearn, scipy, numpy, joblib"], check=True)
    skills = ROOT / "plugin/microcap-leads/skills"
    for folder, check in (
        ("microcap-leads", "from ranker import score; assert 0 <= score(['setup check'])[0] <= 1"),
        ("leads-collect", "from prefilter import rank_scores; assert 0 <= rank_scores([{'text':'setup check'}])[0] <= 1"),
    ):
        subprocess.run([str(python), "-c", check], cwd=skills / folder / "scripts", check=True)
    (ROOT / "work/runs").mkdir(parents=True, exist_ok=True)
    print(f"Ready. Use {python} for plugin commands. Persistent run folder: {ROOT / 'work'}")


if __name__ == "__main__":
    main()
