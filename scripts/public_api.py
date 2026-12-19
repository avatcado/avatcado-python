"""Describe an installed package or one integrity-checked reference wheel for comparison."""

from __future__ import annotations

import inspect
import json
import sys
from pathlib import Path
from typing import Any, get_type_hints


def signature(member: Any) -> dict[str, Any]:
    value = inspect.signature(member)
    return {
        "params": [
            [
                p.name,
                p.kind.name,
                str(p.annotation),
                None if p.default is inspect.Parameter.empty else repr(p.default),
            ]
            for p in value.parameters.values()
        ],
        "result": str(value.return_annotation),
        "async": inspect.iscoroutinefunction(member),
    }


def describe() -> dict[str, Any]:
    import avatcado

    api: dict[str, Any] = {}

    def add_class(name: str, model: type) -> None:
        api[name] = {**signature(model), "kind": "class"}
        for attr, method in inspect.getmembers(model, inspect.isroutine):
            if not attr.startswith("_") or attr in (
                "__enter__",
                "__exit__",
                "__aenter__",
                "__aexit__",
            ):
                api[f"{name}.{attr}"] = signature(method)

    for name in avatcado.__all__:
        member = getattr(avatcado, name)
        if name == "__version__":
            api[name] = {"kind": "version"}
        elif inspect.isclass(member):
            add_class(name, member)
        elif inspect.isfunction(member):
            api[name] = signature(member)
        else:
            api[name] = {"alias": str(member)}
    for client in (avatcado.Avatcado, avatcado.AsyncAvatcado):
        for name, resource in get_type_hints(client).items():
            add_class(f"{client.__name__}.{name}", resource)
    return api


if __name__ == "__main__":
    if len(sys.argv) == 2:
        sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
    print(json.dumps(describe(), sort_keys=True))
