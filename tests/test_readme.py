"""Execute the Python examples from the README in an offline process."""

import re
from pathlib import Path

import respx

from avatcado.testing import FakeTransport, signed_webhook_headers
from tests.conftest import BASE_URL, BATCH_RESPONSE, VALID_RESPONSE


@respx.mock(base_url=BASE_URL)
def test_readme_examples(monkeypatch, respx_mock, capsys):
    readme = (Path(__file__).parents[1] / "README.md").read_text()
    snippets = re.findall(r"^```python\n(.*?)^```", readme, flags=re.MULTILINE | re.DOTALL)
    assert len(snippets) == 5
    monkeypatch.setenv("AVATCADO_API_KEY", "avat_test_offline")
    params = {"vat_number": "DE111111111"}
    response = {
        "data": {**VALID_RESPONSE["data"], **params, "country_code": "DE"},
        "meta": {"request_id": "readme", "mode": "test"},
    }
    route = respx_mock.get("/v1/validate", params=params).respond(json=response)
    scope = {}
    for code in snippets:
        exec(compile(code, "README.md", "exec"), scope)
    assert route.call_count == 1
    assert "True" in capsys.readouterr().out
    fake = FakeTransport().respond("POST", "/v1/validate/batch", json=BATCH_RESPONSE)
    with fake.client() as client:
        assert scope["batch_outcomes"](client) == [True, True]
    fake.assert_done()
    body = b'{"event":"test","data":{"message":"ok"},"created_at":"2026-01-15T12:00:00Z"}'
    headers = signed_webhook_headers(body, "offline")
    assert scope["callback"](body, headers, "offline") == 204
    assert scope["callback"](body + b" ", headers, "offline") == 400
