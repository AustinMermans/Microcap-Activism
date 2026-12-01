"""Build a self-contained ZIP from this clean published repo checkout."""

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
EXCLUDED = {
    "data/baseline_labels.jsonl",  # historical labels use an older definition
    "data/build_baseline.py",
    "data/build_sub_yield.py",
    "skills/leads-judge/references/baseline_digest.md",  # derived from old labels
}


def include(relative: Path) -> bool:
    parts = relative.parts
    if not parts or any(p in {"__pycache__", "evals", "tests"} for p in parts):
        return False
    if relative.as_posix() in EXCLUDED or relative.suffix in {".pyc", ".pyo"}:
        return False
    return True


def main() -> None:
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO, text=True).strip()
    version = json.loads((PLUGIN / ".claude-plugin/plugin.json").read_text(encoding="utf-8")).get("version", "unknown")
    DIST.mkdir(exist_ok=True)
    target = DIST / f"microcap-leads-grokbot-v{version}.zip"
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp) / "microcap-leads-partner"
        root.mkdir()
        for file in HERE.iterdir():
            if file.is_file() and file.name != "build_bundle.py":
                shutil.copy2(file, root / file.name)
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
