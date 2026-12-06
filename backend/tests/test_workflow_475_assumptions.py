"""475: scenario-only optional assumptions retain CAS, history and client isolation."""
from sqlalchemy import select

from test_scenario_draft import env
from app.models.scenario_draft import ScenarioDraftRevision


def test_scenario_assumptions_are_isolated_and_survive_rename(env):
    api, db_factory = env
    first = api.post("/api/clients/1/scenario-drafts", json={"name": "A"}).json()
    second = api.post("/api/clients/1/scenario-drafts", json={"name": "B"}).json()
    endpoint = f"/api/clients/1/scenario-drafts/{first['scenario_id']}"
    payload = {"expected_version": 1, "assumptions": [
        {"title": "שיעור משוער", "value": "2.5%", "rationale": "בדיקת רגישות לחלופה"}
    ]}
    saved = api.put(endpoint + "/assumptions", json=payload)
    assert saved.status_code == 200, saved.text
    assert saved.json()["scenario_version"] == 2
    assert saved.json()["financial_authority"] is False
    assert api.put(endpoint + "/assumptions", json=payload).status_code == 409
    assert api.get(f"/api/clients/1/scenario-drafts/{second['scenario_id']}/assumptions").json()["assumptions"] == []
    assert api.get(f"/api/clients/2/scenario-drafts/{first['scenario_id']}/assumptions").status_code == 404
    renamed = api.post(endpoint + "/rename", json={"expected_version": 2, "name": "Renamed A"})
    assert renamed.status_code == 200, renamed.text
    check = api.get(endpoint + "/assumptions").json()
    assert check["scenario_version"] == 3
    assert check["assumptions"] == payload["assumptions"]
    with db_factory() as db:
        history = db.scalars(select(ScenarioDraftRevision).where(
            ScenarioDraftRevision.scenario_id == first["scenario_id"]).order_by(
            ScenarioDraftRevision.version)).all()
        assert [r.version for r in history] == [1, 2, 3]
