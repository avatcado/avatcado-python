"""Run the complete offline suite and reject skipped, failed or missing checks."""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path
from xml.etree import ElementTree

REQUIRED = {
    "async_client",
    "async_validate",
    "async_validate_async",
    "client",
    "config",
    "contract",
    "development",
    "eori",
    "errors",
    "examples",
    "gateway",
    "params",
    "rates",
    "readme",
    "release",
    "retries",
    "robustness",
    "streams",
    "testing",
    "transport",
    "types",
    "validate",
    "validate_batch",
    "verification",
    "webhooks",
    "wire",
}


def check(report: Path) -> None:
    root = ElementTree.parse(report).getroot()
    completed = set()
    for suite in root.iter("testsuite"):
        cases = suite.findall("testcase")
        if not cases or len(cases) != int(suite.attrib["tests"]):
            raise ValueError("Incomplete test report")
        if any(int(suite.attrib[key]) for key in ("errors", "failures", "skipped")):
            raise ValueError("Incomplete offline suite")
        for case in cases:
            if any(case.find(tag) is not None for tag in ("error", "failure", "skipped")):
                raise ValueError("Incomplete test case")
            module = case.attrib["classname"].split(".")
            if len(module) > 1 and module[0] == "tests" and module[1].startswith("test_"):
                completed.add(module[1][5:])
    if missing := REQUIRED.difference(completed):
        raise ValueError("Missing tests for " + ", ".join(sorted(missing)))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="avatcado-tests-") as workdir:
        report = Path(workdir) / "results.xml"
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "--ignore=tests/test_live.py",
                "--junitxml",
                str(report),
            ],
            check=True,
        )
        check(report)
    subprocess.run([sys.executable, "-m", "mypy", "src", "examples", "scripts"], check=True)
