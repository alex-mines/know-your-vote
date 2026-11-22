"""POST /compare (Instructions.md, "HTTP route")."""

from fastapi.testclient import TestClient

from app.comparison.agent import COMPARISON_FAILED, ComparisonAgent
from app.main import create_app
from app.ratelimit import RateLimiter
from tests.comparison.conftest import AMENDMENT, SENATE, FakeModel, FakeResearch, amendment_answer


def client_for(results: dict, *answers, limit: int = 30) -> tuple[TestClient, FakeModel]:
    model = FakeModel(*answers)
    agent = ComparisonAgent(research=FakeResearch(results), model=model)
    app = create_app(geocoder=object(), helper=object(), comparison=agent, compare_limiter=RateLimiter(limit=limit))
    return TestClient(app), model


def test_compare_returns_the_comparison(profile_data, amendment):
    client, model = client_for({AMENDMENT: amendment}, amendment_answer())
    response = client.post("/compare", json={"contest_id": AMENDMENT, "profile": profile_data})
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok" and body["contest_type"] == "measure"
    assert "candidate_id" not in body["subjects"][0]  # omitted on measure subjects
    assert body["subjects"][0]["tally"]["compared"] == 3
    assert len(model.calls) == 1


def test_missing_null_or_outdated_profile_is_needs_profile(profile_data, amendment):
    client, model = client_for({AMENDMENT: amendment})
    outdated = {**profile_data, "schema_version": 0}
    for body in ({"contest_id": AMENDMENT}, {"contest_id": AMENDMENT, "profile": None},
                 {"contest_id": AMENDMENT, "profile": outdated}, {"contest_id": AMENDMENT, "profile": {"x": 1}}):
        response = client.post("/compare", json=body)
        assert response.status_code == 200
        assert response.json() == {"status": "needs_profile", "contest_id": AMENDMENT}
    assert model.calls == []


def test_unknown_contest_is_404_like_research(profile_data):
    client, _ = client_for({})
    response = client.post("/compare", json={"contest_id": "co-2026-nothing", "profile": profile_data})
    assert response.status_code == 404
    assert response.json() == {"detail": {"code": "UNKNOWN_CONTEST"}}


def test_unbuilt_research_is_needs_research(profile_data):
    client, model = client_for({})
    response = client.post("/compare", json={"contest_id": SENATE, "profile": profile_data})
    assert response.json() == {"status": "needs_research", "contest_id": SENATE}
    assert model.calls == []


def test_rate_limited(profile_data):
    client, _ = client_for({}, limit=1)
    client.post("/compare", json={"contest_id": SENATE, "profile": profile_data})
    response = client.post("/compare", json={"contest_id": SENATE, "profile": profile_data})
    assert response.status_code == 429 and response.json() == {"detail": {"code": "RATE_LIMITED"}}


def test_invalid_model_answers_are_a_502(profile_data, amendment):
    client, _ = client_for({AMENDMENT: amendment}, "nope", "nope")
    response = client.post("/compare", json={"contest_id": AMENDMENT, "profile": profile_data})
    assert response.status_code == 502 and response.json() == {"detail": {"code": COMPARISON_FAILED}}


def test_missing_api_key_is_a_502_without_a_call(monkeypatch, profile_data, amendment):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    agent = ComparisonAgent(research=FakeResearch({AMENDMENT: amendment}))
    client = TestClient(create_app(geocoder=object(), helper=object(), comparison=agent))
    response = client.post("/compare", json={"contest_id": AMENDMENT, "profile": profile_data})
    assert response.status_code == 502 and response.json() == {"detail": {"code": "COMPARISON_UNAVAILABLE"}}
