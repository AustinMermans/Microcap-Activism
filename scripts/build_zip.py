"""Build the minimal runtime ZIP from this repository."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path


HERE = Path(__file__).resolve().parent
REPO = HERE.parent
PLUGIN = REPO / "plugin/microcap-leads"
DIST = REPO / "dist"
def include(relative: Path) -> bool:
    parts = relative.parts
    if not parts or any(p in {"__pycache__", "evals", "tests"} for p in parts):
        return False
    if relative.suffix in {".pyc", ".pyo"}:
        return False
    return True


def main() -> None:
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO, text=True).strip()
    version = json.loads((PLUGIN / ".claude-plugin/plugin.json").read_text(encoding="utf-8")).get("version", "unknown")
    DIST.mkdir(exist_ok=True)
    target = DIST / f"microcap-leads-grokbot-v{version}.zip"
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp) / "microcap-leads"
        root.mkdir()
        for relative in ("SETUP.md", "SHEET_MAP.md", "scripts/bootstrap.py", "scripts/prepare_sheet_rows.py"):
            source = REPO / relative
            dest = root / relative
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, dest)
        for file in PLUGIN.rglob("*"):
            if file.is_file():
                relative = file.relative_to(PLUGIN)
                if include(relative):
                    dest = root / "plugin/microcap-leads" / relative
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(file, dest)
        files = sorted(p for p in root.rglob("*") if p.is_file())
        hashes = {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
        manifest = {"source_commit": commit, "version": version, "sha256": hashes}
        (root / "bundle_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for file in sorted(root.rglob("*")):
                if file.is_file():
                    archive.write(file, file.relative_to(root).as_posix())
    with zipfile.ZipFile(target) as archive:
        bad = archive.testzip()
        if bad:
            raise RuntimeError(f"Corrupt ZIP member: {bad}")
        names = set(archive.namelist())
        if any("baseline_labels" in n or n.startswith("work/") for n in names):
            raise RuntimeError("Historical labels or workspace data found in ZIP")
    print(json.dumps({"zip": str(target), "version": version, "source_commit": commit, "files": len(hashes), "bytes": target.stat().st_size}))


if __name__ == "__main__":
    main()
