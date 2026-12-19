"""Release gate checks fail closed on missing files and incompatible client signatures."""

import zipfile

import pytest

from scripts.verify_release import compare_api, verify_archives


def test_rejects_broken_wheel(tmp_path):
    wheel = tmp_path / "avatcado-0.7.0-py3-none-any.whl"
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr("avatcado/__init__.py", "")
    with pytest.raises(ValueError, match="wheel"):
        verify_archives(wheel, tmp_path / "missing.tar.gz")


def test_rejects_missing_artifact(tmp_path):
    with pytest.raises((ValueError, FileNotFoundError)):
        verify_archives(tmp_path / "missing.whl", tmp_path / "missing.tar.gz")


def test_rejects_removed_public_method():
    with pytest.raises(ValueError, match="vat.validate"):
        compare_api({"vat.validate": {}}, {})


def test_added_optional_keyword_is_compatible():
    old = {"vat.validate": {"params": [["number", "positional", "str", None]]}}
    new = {
        "vat.validate": {
            "params": [*old["vat.validate"]["params"], ["extra", "keyword", "str", "None"]]
        }
    }
    compare_api(old, new)


@pytest.mark.parametrize(
    "change",
    [
        [["value", "positional", "str", None]],
        [["number", "positional", "bool", None]],
        [["number", "positional", "str", None], ["extra", "keyword", "str", None]],
    ],
)
def test_rejects_changed_public_call(change):
    old = {"vat.validate": {"params": [["number", "positional", "str", None]]}}
    with pytest.raises(ValueError, match="vat.validate"):
        compare_api(old, {"vat.validate": {"params": change}})


def test_mandatory_test_report_rejects_success_with_missing_suites(tmp_path):
    from scripts.verify_tests import check

    report = tmp_path / "report.xml"
    report.write_text(
        '<testsuites><testsuite tests="1" failures="0" errors="0" skipped="0">'
        '<testcase classname="tests.test_validate" name="test_valid"/>'
        "</testsuite></testsuites>"
    )
    with pytest.raises(ValueError, match="Missing"):
        check(report)


@pytest.mark.parametrize("reason", ["skipped", "failure", "error"])
def test_mandatory_test_report_rejects_incomplete_cases(tmp_path, reason):
    from scripts.verify_tests import check

    report = tmp_path / "report.xml"
    report.write_text(
        '<testsuites><testsuite tests="1" failures="0" errors="0" skipped="0">'
        '<testcase classname="tests.test_validate" name="test_valid">'
        f"<{reason}/></testcase></testsuite></testsuites>"
    )
    with pytest.raises(ValueError, match="Incomplete"):
        check(report)
