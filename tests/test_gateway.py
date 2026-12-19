"""Public tests cannot select a production URL or consume a private credential."""

import hashlib
from pathlib import Path

import pytest

from tests import test_live


@pytest.mark.parametrize(
    "url",
    [
        "",
        "https://api.avatcado.com",
        "http://127.0.0.1",
        "http://127.0.0.1:0",
        "http://127.0.0.1:65536",
        "http://127.0.0.1:7777@api.avatcado.com",
        "http://127.0.0.1:7777/path",
        "http://localhost:7777",
        "http://127.0.0.1:7777?url=https://api.avatcado.com",
    ],
)
def test_gateway_rejects_missing_or_unsafe_base(monkeypatch, url):
    monkeypatch.setenv("AVATCADO_BASE_URL", url)
    with pytest.raises(pytest.UsageError):
        test_live.gateway_url()


def test_gateway_never_consumes_credentials(monkeypatch):
    monkeypatch.setenv("AVATCADO_BASE_URL", "http://127.0.0.1:8787")
    monkeypatch.setenv("AVATCADO_TEST_API_KEY", "avat_live_do_not_send")
    monkeypatch.setenv("AVATCADO_API_KEY", "avat_live_do_not_send")
    with test_live.client() as client:
        assert client._config.api_key == "avat_test_sdk_fixture"
        assert client._config.base_url == "http://127.0.0.1:8787"
        assert client._http.trust_env is False
        assert client._http.follow_redirects is False


def test_public_ci_never_injects_an_api_key():
    ci = Path(__file__).parents[1] / ".github" / "workflows" / "ci.yml"
    text = ci.read_text()
    assert "AVATCADO_TEST_API_KEY" not in text
    assert "id-token: write" not in text
    assert "gh-action-pypi-publish" not in text


def test_release_event_cannot_publish_without_staging():
    workflow = Path(__file__).parents[1] / ".github" / "workflows" / "publish.yml"
    text = workflow.read_text(encoding="utf-8")
    # Keep release, push and PR events out of the trusted publisher. Review
    # workflow changes together with the independent publishing policy suite.
    events, jobs = text.split("\njobs:\n")
    assert "\non:\n  workflow_dispatch:\n" in events
    for event in ("release", "push", "pull_request", "workflow_run", "workflow_call"):
        assert "\n  " + event + ":" not in events
    check, publish = jobs.split("\n  publish:\n")
    assert "id-token: write" not in check
    assert "gh-action-pypi-publish" not in check
    assert "needs: verify" in publish
    assert "environment: pypi" in publish
    for job in (check, publish):
        assert "github.ref_protected" in job
        assert "vars.RELEASE_ENABLED == 'true'" in job
        assert "github.actor_id == vars.RELEASE_ACTOR_ID" in job
        assert "pypi.py authorize" in job
    assert publish.count("id-token: write") == 1
    assert "if: steps.stage.outputs.pending == 'true'" in publish
    assert publish.index("pypi.py stage") < publish.index("gh-action-pypi-publish@")
    expected = "191bc17756c70002c0f887c7a34c407652543fde750bbc6c05186ca2a412cfaa"
    assert hashlib.sha256(text.encode("utf-8")).hexdigest() == expected
