# Contributing to Avatcado for Python

Work in an isolated environment. No private services or API credentials are required.

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -e ".[dev]"
python scripts/verify_tests.py
python -m ruff check .
python -m black --check .
python -m mypy src examples scripts
```

Add a failing test before the implementation. Exercise both clients, wire parameters, error behavior, resource cleanup and sensitive output. Use `httpx.MockTransport` or `avatcado.testing.FakeTransport`. The shared synthetic corpus in `tests/fixtures/contract-v1.json` must stay reproducible. Change the source contract before updating exported fixtures.

The optional gateway command is `python -m pytest --gateway tests/test_live.py`. It requires `AVATCADO_BASE_URL` set to the exact loopback origin `http://127.0.0.1:<port>` of a disposable test gateway. Only the synthetic fixture key is used. Missing configuration, redirects and non-loopback hosts fail. The gateway and its revision check belong to the separate integration environment.

## Verify the release artifacts

Use fresh output directories. Download public dependencies once, then verify both candidates offline. Run the verifier on Linux or macOS with a maintained Python version.

```sh
check_dir="$(mktemp -d)"
python -m pip download --only-binary=:all: --dest "$check_dir/deps" hatchling httpx typing-extensions
python -m pip download --only-binary=:all: --no-deps --dest "$check_dir/base" avatcado==0.7.0
python -m build --outdir "$check_dir/dist"
python scripts/verify_release.py --artifacts "$check_dir/dist" \
  --wheelhouse "$check_dir/deps" --baseline "$check_dir/base/avatcado-0.7.0-py3-none-any.whl"
```

The verifier checks the published baseline digest, archive contents, typed public signatures, installed examples and clean source and wheel consumers. The public workflow has read-only access. Publication requires independent private staging approval tied to the exact revision and both artifact hashes. A GitHub release or a successful public build cannot publish a package by itself.

Submit one focused pull request with tests and an Unreleased changelog entry. Avoid real identifiers, credentials, production URLs in test destinations and customer data in examples.
