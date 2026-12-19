"""Verify the candidate in disposable consumers. This script has no publishing capability."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from email.parser import BytesParser
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
# Published avatcado 0.7.0. Advance this only after independently verifying the next release.
BASELINE_SHA256 = "4eb92cca0ccb8578de824b93d0541fb23a9485029c2b7a420716588819c98e80"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def compare_api(before: dict[str, Any], after: dict[str, Any]) -> None:
    if not before:
        raise ValueError("Missing baseline API")
    for name, entry in before.items():
        candidate = after.get(name)
        if candidate is None:
            raise ValueError(f"Missing API member {name}")
        old = entry.get("params", [])
        new = candidate.get("params", [])
        old_meta = {k: v for k, v in entry.items() if k != "params"}
        new_meta = {k: v for k, v in candidate.items() if k != "params"}
        if (
            old_meta != new_meta
            or new[: len(old)] != old
            or any(param[3] is None for param in new[len(old) :])
        ):
            raise ValueError(f"Incompatible API member {name}")


def verify_archives(wheel: Path, sdist: Path) -> str:
    """Reject missing, stale or unexpected files before trying either installer."""
    package = ROOT / "src" / "avatcado"
    modules = {
        file.relative_to(ROOT / "src").as_posix(): file.read_bytes()
        for file in [*package.rglob("*.py"), package / "py.typed"]
    }
    with zipfile.ZipFile(wheel) as archive:
        files = archive.namelist()
        if not modules.keys() <= set(files) or len(files) != len(set(files)):
            raise ValueError("Missing or duplicate wheel modules")
        if any(archive.read(path) != content for path, content in modules.items()):
            raise ValueError("Stale wheel modules")
        records = [name for name in files if name.endswith(".dist-info/METADATA")]
        if len(records) != 1:
            raise ValueError("Missing wheel metadata")
        metadata = BytesParser().parsebytes(archive.read(records[0]))
        version = str(metadata["Version"])
        prefix = f"avatcado-{version}"
        if (
            metadata["Name"] != "avatcado"
            or metadata["Author"] != "Remco de Jongh"
            or metadata["License-Expression"] != "MIT"
            or wheel.name != f"{prefix}-py3-none-any.whl"
            or sdist.name != f"{prefix}.tar.gz"
        ):
            raise ValueError("Unexpected distribution metadata")
        info = f"{prefix}.dist-info/"
        allowed = {info + name for name in ("METADATA", "WHEEL", "RECORD", "licenses/LICENSE")}
        if set(files) != allowed | modules.keys():
            raise ValueError("Unexpected wheel contents")
        if archive.read(info + "licenses/LICENSE") != (ROOT / "LICENSE").read_bytes():
            raise ValueError("Missing wheel license")

    sources = {
        path.relative_to(ROOT).as_posix(): path.read_bytes()
        for pattern in (
            "src/avatcado/**/*.py",
            "src/avatcado/py.typed",
            "examples/*.py",
            "scripts/*.py",
            "tests/**/*.py",
            "tests/fixtures/contract-v1.json",
            "README.md",
            "CHANGELOG.md",
            "CONTRIBUTING.md",
            "SECURITY.md",
            "LICENSE",
            "pyproject.toml",
            ".github/workflows/ci.yml",
            ".github/workflows/publish.yml",
            ".gitignore",
        )
        for path in ROOT.glob(pattern)
    }
    if "tests/fixtures/contract-v1.json" not in sources or "tests/test_contract.py" not in sources:
        raise ValueError("Missing mandatory contract suite")
    with tarfile.open(sdist, "r:gz") as archive_tar:
        names = archive_tar.getnames()
        expected = {f"{prefix}/{name}" for name in [*sources, "PKG-INFO"]}
        if len(names) != len(expected) or set(names) != expected:
            raise ValueError("Unexpected or missing source distribution contents")
        for member in archive_tar:
            if not member.isfile():
                raise ValueError("Source distribution must contain plain files")
            content = archive_tar.extractfile(member)
            if content is None:
                raise ValueError("Missing source distribution file")
            relative = member.name[len(prefix) + 1 :]
            if relative != "PKG-INFO" and content.read() != sources[relative]:
                raise ValueError("Stale source distribution")
    return version


def verify_consumer(
    directory: Path, artifact: Path, wheelhouse: Path, baseline: Path, version: str
) -> None:
    # Never inherit application secrets, registry credentials or PYTHONPATH.
    environment = {
        "PATH": os.defpath,
        "HOME": str(directory),
        "PIP_CONFIG_FILE": os.devnull,
        "PIP_NO_INDEX": "1",
        "PIP_FIND_LINKS": str(wheelhouse),
        "PIP_DISABLE_PIP_VERSION_CHECK": "1",
        "PIP_NO_CACHE_DIR": "1",
    }

    def run(*cmd: str) -> str:
        result = subprocess.run(
            cmd, cwd=directory, env=environment, check=True, stdout=subprocess.PIPE, text=True
        )
        return result.stdout.strip()

    run(sys.executable, "-I", "-m", "venv", "consumer")
    python = str(directory / "consumer" / "bin" / "python")
    run(python, "-I", "-m", "pip", "install", "--no-input", str(artifact))
    run(python, "-I", "-m", "pip", "check")
    for script in ("public_api.py", "consumer.py"):
        shutil.copyfile(ROOT / "scripts" / script, directory / script)
    shutil.copytree(
        ROOT / "examples", directory / "examples", ignore=shutil.ignore_patterns("__pycache__")
    )
    before = json.loads(run(python, "-I", "public_api.py", str(baseline)))
    after = json.loads(run(python, "-I", "public_api.py"))
    compare_api(before, after)
    run(python, "-I", "consumer.py", version)
    for example, arguments, expected in (
        ("first_request", [], "Registered"),
        ("checkout", ["--scenario", "invalid"], "not_registered"),
        ("checkout", ["--scenario", "outage"], "pending"),
        ("async_checks", [], "(True, 21)"),
        ("webhook_receiver", [], "recorded\nduplicate"),
    ):
        if run(python, "-I", f"examples/{example}.py", *arguments) != expected:
            raise ValueError(f"Unexpected result from {example}")
    subprocess.run(
        [
            sys.executable,
            "-I",
            "-m",
            "mypy",
            "--strict",
            "--python-executable",
            python,
            "consumer.py",
            "examples",
        ],
        cwd=directory,
        env=environment,
        check=True,
    )
    print(f"Verified {artifact.name}, {len(before)} prior API entries, SHA256 {digest(artifact)}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifacts", required=True, type=Path)
    parser.add_argument("--wheelhouse", required=True, type=Path)
    parser.add_argument("--baseline", required=True, type=Path)
    options = parser.parse_args()
    artifacts = options.artifacts.resolve()
    wheelhouse = options.wheelhouse.resolve()
    baseline = options.baseline.resolve()
    if digest(baseline) != BASELINE_SHA256:
        raise ValueError("Baseline wheel does not match the published digest")
    if not wheelhouse.is_dir():
        raise ValueError("Provide the offline runtime and build dependencies")
    (wheel,) = artifacts.glob("*.whl")
    (sdist,) = artifacts.glob("*.tar.gz")
    version = verify_archives(wheel, sdist)
    for artifact in (wheel, sdist):
        with tempfile.TemporaryDirectory(prefix="avatcado-") as directory:
            verify_consumer(Path(directory), artifact, wheelhouse, baseline, version)


if __name__ == "__main__":
    main()
