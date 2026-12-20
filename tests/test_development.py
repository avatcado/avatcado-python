"""Keep the developer tools installable on every supported interpreter."""

import sys
from pathlib import Path

import pytest
from packaging.requirements import Requirement
from packaging.version import Version

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib


@pytest.mark.parametrize(
    ("tool", "last_39", "first_310", "modern"),
    [
        ("pytest-asyncio", "1.2.0", "1.3.0", "1.5.0"),
        ("black", "25.11.0", "25.12.0", "26.10.1"),
        ("hatchling", "1.27.0", "1.28.0", "1.33.0"),
    ],
)
def test_development_tools_follow_python_support(tool, last_39, first_310, modern):
    metadata = Path(__file__).resolve().parents[1] / "pyproject.toml"
    project = tomllib.loads(metadata.read_text(encoding="utf-8"))["project"]
    assert tool not in {Requirement(line).name for line in project["dependencies"]}
    extras = [Requirement(line) for line in project["optional-dependencies"]["dev"]]

    for minor in range(9, 16):
        version = f"3.{minor}"
        selected = [
            req.specifier
            for req in extras
            if req.name == tool
            and (req.marker is None or req.marker.evaluate({"python_version": version}))
        ]
        assert len(selected) == 1, (version, selected)
        spec = selected[0]
        if minor == 9:
            assert last_39 in spec
            assert first_310 not in spec
            assert modern not in spec
        else:
            assert last_39 not in spec
            assert any(
                bound.operator == ">=" and Version(bound.version) >= Version(modern)
                for bound in spec
            )


def test_type_checks_target_the_current_interpreter():
    # Recent mypy releases no longer accept a fixed Python 3.9 target.
    metadata = Path(__file__).resolve().parents[1] / "pyproject.toml"
    options = tomllib.loads(metadata.read_text(encoding="utf-8"))["tool"]["mypy"]
    assert options["strict"] is True
    assert "python_version" not in options
