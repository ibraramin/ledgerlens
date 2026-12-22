from __future__ import annotations

import json
from pathlib import Path

from ledgerlens.main import app

ROOT = Path(__file__).resolve().parents[3]
HTTP_METHODS = {"get", "post", "put", "patch", "delete", "options", "head", "trace"}


def test_openapi_artifact_matches_app_and_documents_contracts() -> None:
    schema = app.openapi()
    artifact = json.loads((ROOT / "docs" / "openapi.json").read_text(encoding="utf-8"))
    assert artifact == schema

    paths = schema["paths"]
    for required in (
        "/api/v1/search",
        "/api/v1/reconciliations",
        "/api/v1/reconciliations/auto",
        "/api/v1/export",
        "/api/v1/stats/overview",
        "/api/v1/stats/timeseries",
        "/api/v1/jobs",
        "/api/v1/jobs/reprocess-failed",
        "/api/v1/events/stream",
        "/api/v1/documents/{document_id}/pages",
        "/api/v1/documents/{document_id}/text",
        "/api/v1/documents/{document_id}/pages/{page_no}/image",
    ):
        assert required in paths

    export_post = paths["/api/v1/export"]["post"]
    export_content = export_post["responses"]["200"]["content"]
    expected_content = {
        "text/csv",
        "application/json",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    }
    assert expected_content <= set(export_content)
    error_ref = {"$ref": "#/components/schemas/ErrorEnvelope"}
    assert export_post["responses"]["422"]["content"]["application/json"]["schema"] == error_ref
    for path, item in paths.items():
        for method, operation in item.items():
            if method not in HTTP_METHODS:
                continue
            responses = operation.get("responses", {})
            if "422" in responses:
                assert responses["422"]["content"]["application/json"]["schema"] == error_ref, path
            assert "default" in responses, f"{method.upper()} {path} lacks error envelope"

    components = schema["components"]["schemas"]
    assert "ErrorEnvelope" in components and "ErrorBody" in components
    assert components["ExportIn"]["examples"]
    assert components["ReconciliationIn"]["examples"]
    search_params = {
        param["name"]: param
        for param in paths["/api/v1/search"]["get"]["parameters"]
    }
    assert search_params["q"]["schema"]["examples"] == ["ACME invoice 2026"]
    assert search_params["mode"]["schema"]["examples"] == ["hybrid"]
