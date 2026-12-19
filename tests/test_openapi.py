"""Guard that the hand-written openapi.json documents every /api/* route."""
import json
import re
from pathlib import Path

from fastapi.routing import APIRoute

from chore_tracker.main import app


def _norm_path(path: str) -> str:
    """Strip Starlette path converters like ':path' for comparison with OpenAPI paths."""
    return re.sub(r"\{([^}:]+):[^}]+\}", r"{\1}", path)


def test_openapi_documents_all_api_routes():
    spec_path = Path(__file__).resolve().parent.parent / "openapi.json"
    spec = json.loads(spec_path.read_text())

    documented: set[tuple[str, str]] = set()
    for path, ops in spec.get("paths", {}).items():
        if not path.startswith("/api/"):
            continue
        for method in ops:
            if method.lower() in {"get", "post", "put", "patch", "delete"}:
                documented.add((method.upper(), _norm_path(path)))

    registered: set[tuple[str, str]] = set()
    for route in app.routes:
        if isinstance(route, APIRoute) and route.path.startswith("/api/"):
            for method in route.methods:
                if method in {"GET", "POST", "PUT", "PATCH", "DELETE"}:
                    registered.add((method, _norm_path(route.path)))

    missing = sorted(registered - documented)
    assert not missing, f"Routes missing from openapi.json: {missing}"
