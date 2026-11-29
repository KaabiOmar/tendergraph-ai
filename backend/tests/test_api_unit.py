"""API sans base de données : format des erreurs, identifiant de requête, contrat."""

from __future__ import annotations

import json
import uuid

import pytest
from fastapi.testclient import TestClient

from backend.app.auth import AuthContext
from backend.app.deps import current_auth, get_repository, get_session
from backend.app.main import create_app
from backend.app.routes import decode_cursor, encode_cursor
from scripts.export_openapi import TARGET, render


class EmptyRepo:
    """Organisation sans entreprise ni exécution : chaque ressource privée est absente."""

    organization_id = uuid.uuid4()

    def company(self):
        return None

    def latest_run(self):
        return None

    def recommendation(self, rec_id):
        return None

    def tender(self, tender_id):
        return None

    def saved_one(self, saved_id):
        return None

    def run(self, run_id):
        return None


def no_session():
    yield None  # aucune base dans ces tests : les routes testées n'y accèdent pas


@pytest.fixture
def client() -> TestClient:
    app = create_app()
    app.dependency_overrides[get_repository] = EmptyRepo
    app.dependency_overrides[get_session] = no_session
    app.dependency_overrides[current_auth] = lambda: AuthContext(
        uuid.uuid4(), uuid.uuid4(), "owner", uuid.uuid4()
    )
    return TestClient(app)


def assert_problem(response, status: int) -> dict:
    assert response.status_code == status
    assert response.headers["content-type"].startswith("application/problem+json")
    body = response.json()
    assert body["status"] == status and body["title"]
    assert body["request_id"] == response.headers["X-Request-ID"]
    return body


def test_unknown_resource_is_a_404_problem(client):
    body = assert_problem(client.get(f"/api/v1/recommendations/{uuid.uuid4()}"), 404)
    assert body["detail"] == "recommandation introuvable"


def test_unknown_route_is_a_404_problem(client):
    assert_problem(client.get("/api/v1/nope"), 404)


def test_validation_errors_are_422_problems(client):
    body = assert_problem(client.get("/api/v1/recommendations?limit=1000"), 422)
    assert "limit" in body["detail"]
    assert_problem(client.get("/api/v1/recommendations/pas-un-uuid"), 422)
    assert_problem(client.post("/api/v1/feedback", json={"value": "bof"}), 422)


def test_invalid_cursor_is_a_400_problem(client, monkeypatch):
    assert_problem(client.get("/api/v1/opportunities?cursor=@@@"), 400)


def test_request_id_is_echoed_or_generated(client):
    echoed = client.get("/api/v1/recommendations", headers={"X-Request-ID": "abc-123"})
    assert echoed.headers["X-Request-ID"] == "abc-123"
    generated = client.get("/api/v1/recommendations")
    assert uuid.UUID(generated.headers["X-Request-ID"])


def test_no_run_yet_returns_an_empty_page_not_an_error(client):
    response = client.get("/api/v1/recommendations")
    assert response.status_code == 200
    assert response.json() == {"items": [], "next_cursor": None, "run": None}


def test_company_missing_is_404(client):
    assert_problem(client.get("/api/v1/companies/me"), 404)
    assert_problem(client.post("/api/v1/matches/run"), 404)


def test_cursor_round_trip():
    assert decode_cursor(encode_cursor("rank:20")) == "rank:20"
    assert decode_cursor(None) is None


def test_openapi_file_used_by_the_frontend_is_up_to_date():
    assert TARGET.exists(), "lancer `make api-schema`"
    assert json.loads(TARGET.read_text(encoding="utf-8")) == json.loads(render()), (
        "frontend/src/lib/api/openapi.json est obsolète : lancer `make api-schema`"
    )


def test_no_response_field_is_a_win_probability():
    def property_names(node):
        if isinstance(node, dict):
            for key, value in node.items():
                if key == "properties" and isinstance(value, dict):
                    yield from value
                yield from property_names(value)
        elif isinstance(node, list):
            for item in node:
                yield from property_names(item)

    names = {n.lower() for n in property_names(json.loads(render()))}
    forbidden = {"probability", "proba", "win", "chance", "likelihood"}
    assert not {n for n in names if forbidden & set(n.split("_"))}
    assert "administrative" in names  # axe « À vérifier », jamais un booléen « éligible »
