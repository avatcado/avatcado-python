"""Public tests cannot select a production URL or consume a private credential."""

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
    assert "AVATCADO_TEST_API_KEY" not in ci.read_text()


def test_release_event_cannot_publish_without_staging():
    workflow = Path(__file__).parents[1] / ".github" / "workflows" / "publish.yml"
    text = workflow.read_text()
    assert "id-token: write" not in text
    assert "gh-action-pypi-publish" not in text
