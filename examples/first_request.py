"""Run offline, or pass --test-mode with AVATCADO_API_KEY set to a test key."""

from __future__ import annotations

import argparse
import os
from typing import Optional

import httpx

from avatcado import Avatcado
from avatcado.testing import FakeTransport


def run(*, test_mode: bool = False, transport: Optional[httpx.BaseTransport] = None) -> bool:
    if test_mode:
        key = os.environ.get("AVATCADO_API_KEY", "")
        if not key.startswith(("avat_test_", "vtly_test_")):
            raise SystemExit("Set AVATCADO_API_KEY to a test key first.")
        client = Avatcado(key, transport=transport, total_timeout=10)
    else:
        client = FakeTransport().vat("DE111111111", valid=True).client()
    with client:
        response = client.vat.validate("DE111111111")
    if response.meta.mode != "test":
        raise RuntimeError("Expected a test-mode response")
    return response.data.valid


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test-mode", action="store_true", help="Make one test API request")
    options = parser.parse_args()
    print("Registered" if run(test_mode=options.test_mode) else "Not registered")
