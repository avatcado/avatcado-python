# Avatcado for Python

<img src="https://www.avatcado.com/logo-512.png" width="64" height="64" alt="" />

[![PyPI](https://img.shields.io/pypi/v/avatcado)](https://pypi.org/project/avatcado/)
[![CI](https://github.com/avatcado/avatcado-python/actions/workflows/ci.yml/badge.svg)](https://github.com/avatcado/avatcado-python/actions/workflows/ci.yml)
[![MIT license](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

Validate VAT, Australian GST and EORI numbers, look up VAT rates, and receive queued results through signed webhooks. Both Python clients return typed dataclasses and raise the same exceptions.

[Free account](https://www.avatcado.com/sign-up) · [API reference](https://docs.avatcado.com) · [Runnable examples](examples) · [Changelog](CHANGELOG.md)

## First test request

```sh
python -m pip install avatcado
```

Create a test key in the dashboard and set `AVATCADO_API_KEY` in your server environment. A test validation uses a synthetic result and consumes no validation quota.

```python
import os

from avatcado import Avatcado

key = os.environ["AVATCADO_API_KEY"]
if not key.startswith(("avat_test_", "vtly_test_")):
    raise SystemExit("Use a test key for this example.")

with Avatcado(key) as client:
    result = client.vat.validate("DE111111111")
    assert result.meta.mode == "test"
    print(result.data.valid)  # True
```

Use `Avatcado()` to read the environment variable automatically. Pass `api_key=` to override it. Keep keys on the server. Legacy `vtly_` keys work too.

This guide covers 0.8.1. The first request also works with [0.7.0](https://pypi.org/project/avatcado/0.7.0/). Webhook controls, local verification, testing utilities and call budgets require 0.8.0 or later. Check [PyPI](https://pypi.org/project/avatcado/) for the latest available release.

## Decide what an answer means

A completed check can return `valid=False`. Bad input and service failures raise separate exceptions. A valid number can also have `company=None` when no details are published. Use `valid` to decide registration status.

| Try this test number | Expected result | Example checkout action |
| --- | --- | --- |
| `DE111111111` | `valid=True` | Continue |
| `DE222222222` | `valid=True`, no company details | Continue without relying on a company name |
| `DE000000000` | `valid=False` | Offer to correct the number |
| `DE123` | `ValidationError`, `invalid_vat_format` | Ask for the full number |
| `DE999999999` | `UpstreamError` | Keep the order pending |
| `DE555555555` | A stored answer during an outage | Review the age and source |
| `RO555555555` | National register fallback on Pro and Business, outage on Free | Check whether domestic registration is sufficient |
| `DE666666666` or `DE777777777` | Burst or monthly `RateLimitError` | Observe the retry delay or quota reset |

The [checkout application](examples/checkout.py) shows each decision without contacting an API. Try `python examples/checkout.py --scenario outage` and `python examples/checkout.py --scenario invalid`. See all [test numbers](https://docs.avatcado.com/test-mode).

## Exercise your code offline

`FakeTransport` works with the normal clients and response parsers. Each instance has its own queue. An unexpected call fails immediately. `assert_done()` checks that every reply was used.

```python
from avatcado import UpstreamError
from avatcado.testing import FakeTransport

fake = FakeTransport().vat("DE000000000", valid=False)
fake.error(503, "upstream_unavailable")

with fake.client() as client:
    assert client.vat.validate("DE000000000").data.valid is False
    try:
        client.vat.validate("DE999999999")
    except UpstreamError:
        print("Check pending")

fake.assert_done()
```

Use `fake.respond(method, path, json=..., status_code=..., headers=...)` for other operations. Optional `body=` and `query=` match the expected JSON object and query strings exactly. The [asynchronous example](examples/async_checks.py) exercises EORI and rates.

```python
import asyncio

from avatcado.testing import FakeTransport

async def main():
    fake = FakeTransport().vat("AU51824753556", valid=True)
    async with fake.async_client() as client:
        result = await client.vat.validate("AU51824753556")
        assert result.data.valid
    fake.assert_done()

asyncio.run(main())
```

For network I/O use `async with AsyncAvatcado() as client` and await the same resource methods. Reuse a client for connection pooling. Outside a context manager call `client.close()` or `await client.close()`.

## Method reference

All operations accept the keyword argument `request_id` for tracing. Use an opaque identifier free of customer data. Every API response exposes `meta.request_id`, `rate_limit` and the parsed envelope in `raw`, including fields added after this release.

| Client method | What it returns |
| --- | --- |
| `vat.validate(number)` | `ValidateResponse` with `data.valid`, `data.company`, `data.consultation_number` and registry metadata |
| `vat.validate_batch(numbers)` | `BatchValidateResponse` with ordered `results` and `summary` for up to 50 numbers on Pro or Business |
| `eori.validate(number, cache=False)` | `EoriValidateResponse` with EORI-specific data and metadata. Omit `cache` to use the service default |
| `rates.list()` | `ListRatesResponse` with a list in `data` and `meta.count` |
| `rates.get("NL")` | `GetRateResponse` with `data.standard_rate`, `data.other_rates`, currency and update date |
| `async_vat.validate(number)` | `AsyncValidateResponse` with a pending job ID in `data.request_id` |
| `async_vat.validate_batch(numbers)` | `AsyncBatchValidateResponse` with `data.batch_id`, `total`, `accepted` and `rejected` |

Australian GST checks use `vat.validate("AU51824753556")`. The API also accepts the `ABN` prefix. EORI supports EU, XI and GB numbers. For Greece the EORI response uses `GR` even if the request used `EL`. `NL111111111`, `NL000000000` and `NL999999999` exercise success, invalid and unavailable EORI outcomes in test mode.

### Requester, cache and fallback

All four VAT methods accept `requester_vat_number`, `cache` and `fallback` as keyword arguments. `None` omits an option. `True` and `False` are sent explicitly. The service normally uses caching and, on eligible plans, national register fallback. A requester turns both off by default. Pass `cache=True` to allow stored answers or `fallback=True` to allow a national register answer alongside a requester.

Without a requester, `cache=False` skips the initial cache lookup. A stored result may still be served during an outage. Inspect the metadata before relying on a result.

| `meta.source_status` | Meaning |
| --- | --- |
| `live` | A fresh lookup. Check `meta.source` for `vies`, `hmrc`, `abr` or another registry |
| `cached` | A cache hit. `cached_at` identifies the stored check |
| `unavailable` | The registry was unavailable. A stored result was served. Inspect `stale` |
| `degraded` | A prior row was used after a suspected false negative |
| `fallback` | An eligible national register answered during a VIES outage |

A fresh VIES consultation requires `source == "vies"`, `source_status == "live"` and a returned `data.consultation_number`. A national register cannot supply a VIES consultation number. An omitted number stays `None`. EORI and per-item batch metadata are separate types. Older deployments may omit optional fields.

### Mixed batches and queued checks

```python
from avatcado import BatchResultSuccess

def batch_outcomes(client):
    batch = client.vat.validate_batch(["NL123456789B01", "DE987654321"])
    return [
        item.data.valid if isinstance(item, BatchResultSuccess) else None
        for item in batch.results
    ]
```

`None` above means an item failed. Read `item.error.code` and `item.error.vat_number` on a `BatchResultError`. `summary.succeeded` counts completed checks including `valid=False`. Continue using `is_batch_success(item)` for a positive type guard.

`async_vat` queues work on the server. It is available on both clients and requires a live key, an enabled webhook and a paid plan. Test keys are rejected. A 202 acknowledges submission only. For a single job, match `data.request_id` to the callback's `meta.request_id`. The submission's `meta.request_id` traces the HTTP call.

Pro accepts 200 numbers per queued batch and Business accepts 1,000. Check `data.rejected` immediately for `vat_number`, `error_code` and `error_message`. The accepted count plus the number of rejected items must equal `data.total`. If any items were accepted, the status is `pending`. Match `data.batch_id` to the callback for those items. An all-rejected batch has status `completed` and `batch_id=None`. No callback follows.

### Webhook settings and deliveries

**These operations affect the account even with a test key.** Pro and Business can manage a callback URL. The URL must use HTTPS. Configuration responses include the signing secret. Never log the entire configuration, a delivery detail or a raw payload.

| Method under `client.webhooks` | Returned `data` and effect |
| --- | --- |
| `get_config()` | `WebhookConfig` with URL, signing secret, enabled flag and creation time |
| `set_config(url, enabled=False)` | Create or replace settings. Omitting `enabled` enables delivery even on an update |
| `delete_config()` | Remove the configuration. Inspect `deleted` |
| `test()` | Send a test event. Inspect `success`, `status_code` and `duration_ms` even after HTTP 200 |
| `list_deliveries(limit=20, status="failed")` | Newest first. Limit 1 to 50. Omit `status` for all or filter by `success` or `failed`. Pass `cursor=page.data.next_cursor` while it is present |
| `get_delivery(delivery_id)` | Summary plus stored request payload, headers and receiver response. The stored JSON may have a different key order |
| `replay_delivery(delivery_id)` | Redeliver the stored payload to the **current** URL with a new delivery ID and signature. Inspect `data.success` |

### Verify incoming events

Pass the original HTTP body bytes and headers to `verify_webhook` before decoding or processing a callback. It checks the signature and rejects timestamps more than 300 seconds in the past or future. Set `tolerance` to an integer from 0 to 300 seconds to narrow that window. The verifier accepts canonical `X-Avatcado-*` headers and the legacy `X-Vatly-*` pair. Conflicting headers fail.

```python
from avatcado import WebhookTest, WebhookVerificationError, verify_webhook

def callback(body, headers, secret):
    try:
        event = verify_webhook(body, headers, secret)
    except WebhookVerificationError:
        return 400
    if isinstance(event, WebhookTest):
        return 204
    return 503  # Keep business events pending until a durable handler is connected
```

The [SQLite receiver](examples/webhook_receiver.py) records `ValidationCompleted`, `ValidationFailed` and `BatchCompleted` once across repeated deliveries. Use `event.meta.request_id` for a single job or `event.data.batch_id` for a batch. Those signed IDs persist across replays. `event.delivery_id` is an unsigned diagnostic header. A timestamp check alone cannot prevent duplicates within the acceptance window. Treat `UnknownWebhookEvent` as unhandled. Use `signed_webhook_headers` from `avatcado.testing` with a local synthetic secret for offline tests.

## Errors, limits and retries

Catch specific failures before the base `AvatcadoError`. Read `code`, `status_code`, `request_id`, `docs_url`, `rate_limit` and `retry_after` for diagnosis. `status_code` is zero when no HTTP response was received. If a body read fails after headers arrive, both clients retain the status and retry information. An incomplete error body cannot authorize a burst retry. `details`, `vat_number`, `requester_vat_number` and `eori_number` may contain customer input. Keep these out of logs, traces and metric labels. Error messages are sanitized locally. Treat server-provided fields and raw JSON as untrusted.

| Exception | Handling |
| --- | --- |
| `ValidationError` | Check format or parameters. Examine `code` before asking someone to change their number |
| `AuthenticationError` | Check the key, permissions and plan, including `tier_insufficient` |
| `UpstreamError` | Retry or review later. A recorded failure can carry `validation_id` |
| `RateLimitError` | Check `retry_after` and the monthly `plan`, `limit`, `resets_at` and `upgrade_url` when supplied |
| `RequestTimeoutError` or `NetworkError` | Keep the outcome pending. A write might already have succeeded |
| `RequestCancelledError` | A synchronous cancellation event was set |
| `ResponseError` | Malformed response or unexpected redirect. Preserve the request ID for support |
| `WebhookVerificationError` | Reject an invalid, expired or malformed callback |
| `AvatcadoError` | Other API errors such as `not_found`, `webhook_not_configured` or `internal_error` |

`rate_limit` exposes `limit`, `remaining`, `reset`, `burst_limit`, `burst_remaining` and `retry_after`. Unsent headers give `None`. Client-side errors have no `rate_limit` object.

- `timeout=30` is the HTTPX timeout in seconds for each I/O phase. Set `total_timeout=10` for one budget across attempts and delays. Async budgets cancel in-flight work. For synchronous access pass a `threading.Event` as `cancel_event`. Cancellation and deadlines are checked between blocking operations and response chunks. An already blocking call can finish later.
- `max_retries=0` disables retries. When enabled, GET requests can retry timeouts, network errors, 502, 503 and 504 responses. Every method may retry a `429` response with `error.code` set to `burst_limit_exceeded`, a nonblank `error.message` and `meta.request_id`, and no `data` field. Monthly quota failures never retry automatically. Request IDs serve tracing only. Check delivery history before repeating an ambiguous write.
- `Retry-After` takes priority over randomized exponential backoff from 0.5 to 8 seconds. Delays over `max_retry_delay` (default 60 seconds) or outside the remaining budget surface the failure immediately.
- `transport=` accepts an `httpx.BaseTransport` or `httpx.AsyncBaseTransport`. The client closes its transport. A custom transport receives complete requests and must protect credentials and query strings. `trust_env=False` disables HTTPX environment configuration. Redirects are rejected. Use `base_url` only for an endpoint you trust with your credentials.

## Compatibility and development

The SDK targets Python 3.9 through 3.15. Prefer a maintained Python runtime for new applications. HTTPX is the HTTP dependency. Python 3.9 additionally uses typing-extensions. Public models are typed dataclasses with `py.typed` support.

We use semantic versioning. Within a stable major release we preserve documented imports, method signatures and positional constructors. Before 1.0, incompatible changes require a minor release and migration notes. Deprecations are announced in the changelog with a replacement before removal. Use `item.error.vat_number` in place of deprecated `item.meta.vat_number`. Underscore-prefixed modules are internal.

### Migrating from 0.7.0 to 0.8.0

Change remote `base_url` overrides to HTTPS. Plain HTTP is supported only on `localhost`, `127.0.0.1` and `[::1]`. Proxies and mocks must preserve HTTP 202 for `async_vat` and HTTP 200 for other successful calls. An unexpected 2xx status or inconsistent batch now raises `ResponseError` with code `parse_error`.

See [development and release checks](CONTRIBUTING.md), [security reporting](SECURITY.md) and the [MIT license](LICENSE).
