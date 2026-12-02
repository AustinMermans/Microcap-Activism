"""Build the portable runtime kit from a single committed Git snapshot."""

from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
import tempfile
import zipfile
from pathlib import Path, PurePosixPath


ROOT = Path(__file__).resolve().parents[1]
PLUGIN = "plugin/microcap-leads"


def main() -> None:
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    snapshot = subprocess.check_output([
        "git", "archive", "--format=zip", commit, "--", "README.md", "SETUP.md", "LICENSE",
        "scripts/bootstrap.py", PLUGIN,
    ], cwd=ROOT)
    with zipfile.ZipFile(io.BytesIO(snapshot)) as source:
        files = {name: source.read(name) for name in sorted(source.namelist())
                 if not name.endswith("/") and not {"tests", "evals", "__pycache__"}.intersection(PurePosixPath(name).parts)
                 and not name.endswith((".pyc", ".pyo"))}
    version = json.loads(files[f"{PLUGIN}/.claude-plugin/plugin.json"])["version"]
    for manifest_name in ("plugin.json", ".codex-plugin/plugin.json"):
        if json.loads(files[f"{PLUGIN}/{manifest_name}"])["version"] != version:
            raise ValueError(f"Version mismatch in {manifest_name}")
    manifest = {"version": version, "source_commit": commit,
                "sha256": {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}}
    files["bundle_manifest.json"] = (json.dumps(manifest, indent=2) + "\n").encode()
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    target = dist / f"microcap-leads-v{version}.zip"
    with tempfile.TemporaryDirectory(dir=dist) as staging:
        temporary = Path(staging) / target.name
        with zipfile.ZipFile(temporary, "w") as archive:
            for name, data in sorted(files.items()):
                archive.writestr(zipfile.ZipInfo(name), data, compress_type=zipfile.ZIP_DEFLATED)
        with zipfile.ZipFile(temporary) as archive:
            if archive.testzip() is not None:
                raise ValueError("ZIP integrity check failed")
        os.replace(temporary, target)
    print(f"{target} ({len(files) - 1} verified files, commit {commit})")


if __name__ == "__main__":
    main()
