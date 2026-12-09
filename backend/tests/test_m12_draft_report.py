"""M12 report is descriptive, read-only, and emits printable Hebrew PDF."""
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import Mock
import pytest
from app.models.pension_product import COMPONENT_CODES
from app.services.m12_draft_report_service import build
from app.services.m12_draft_pdf import _he, render_pdf
from app.services.scenario_draft_service import DraftError

def _client():
    return SimpleNamespace(
        display_name="לקוח סינתטי",
        birth_date=None, employment_status="unknown",
        planned_retirement_date=None, planned_retirement_age=67,
    )

def _empty_database():
    db=Mock()
    db.get.return_value=_client()
    db.scalars.return_value=[]
    db.scalar.return_value=None
    return db

def test_partially_populated_draft_does_not_invent_money_or_calculations():
    db=_empty_database()
    content=build(db, 901)
    assert content["draft"] is True
    assert content["client"]["planned_retirement_age"] == 67
    assert content["preferred"] is None
    assert content["cashflow_results"] is None
    assert content["calculation_traceability"] == "not_established"
    assert not content["pension_products"]
    assert not content["capital_assets"]
    assert any("לא נשמרה חלופה" in w for w in content["warnings"])
    db.commit.assert_not_called()

def test_missing_client_fails_closed():
    db=_empty_database()
    db.get.return_value=None
    with pytest.raises(DraftError, match="CLIENT_NOT_FOUND"):
        build(db, 999)

def test_complete_synthetic_pdf_is_valid_and_not_an_authorized_calculation():
    content=build(_empty_database(), 901)
    content["pension_products"]=[{
        "name":"קרן פנסיה סינתטית","type":"pension_fund","provider":"גוף מדומה",
        "reported_total":"123456.78","statement_date":"2026-10-01",
        "verification":"דיווח מקור, אינו אישור חישוב",
    }]
    content["preferred"]={"name":"חלופה מקצועית מדומה","version_at_selection":2,
                          "rationale":"שמירה על גמישות תזרימית ללא תוצאת חישוב חדשה",
                          "saved_at":"2026-11-15T10:00:00Z","outdated":False}
    content["scenarios"]=[{"name":"חלופה מקצועית מדומה","version":2,"status":"draft",
                            "preferred":True,"decisions":[{
                                "component":"תגמולי_עובד_אחרי_2000","action":"pension",
                                "declared_amount":"25000.00","effective_date":"2027-01-01",
                                "validation_state":"unverified","qualified_calculation":False,
                            }]}]
    result=render_pdf(content)
    assert result.startswith(b"%PDF")
    assert len(result)>1200
    assert content["cashflow_results"] is None
    assert content["calculation_traceability"] == "not_established"
    assert content["scenarios"][0]["decisions"][0]["component"] == "תגמולי_עובד_אחרי_2000"

def test_all_canonical_component_codes_have_explicit_professional_pdf_labels():
    expected = {
        "פיצויים_מעסיק_נוכחי": "פיצויים מעסיק נוכחי",
        "פיצויים_לאחר_התחשבנות": "פיצויים לאחר התחשבנות",
        "פיצויים_שלא_עברו_התחשבנות": "פיצויים שלא עברו התחשבנות",
        "פיצויים_ממעסיקים_קודמים_רצף_זכויות": "פיצויים קודמים - רצף זכויות",
        "פיצויים_ממעסיקים_קודמים_רצף_קצבה": "פיצויים קודמים - רצף קצבה",
        "תגמולי_עובד_עד_2000": "תגמולי עובד עד 2000",
        "תגמולי_עובד_אחרי_2000": "תגמולי עובד אחרי 2000",
        "תגמולי_עובד_אחרי_2008_לא_משלמת": "תגמולי עובד אחרי 2008 - לא משלמת",
        "תגמולי_מעביד_עד_2000": "תגמולי מעביד עד 2000",
        "תגמולי_מעביד_אחרי_2000": "תגמולי מעביד אחרי 2000",
        "תגמולי_מעביד_אחרי_2008_לא_משלמת": "תגמולי מעביד אחרי 2008 - לא משלמת",
    }
    assert set(expected) == set(COMPONENT_CODES)
    assert {code: _he(code) for code in COMPONENT_CODES} == expected

def test_partial_synthetic_pdf_also_renders():
    result=render_pdf(build(_empty_database(), 902))
    assert result.startswith(b"%PDF") and len(result)>900

def test_multi_page_synthetic_report_preserves_qualified_absence_and_rtl_artifact():
    sample = build(_empty_database(), 903)
    sample["pension_products"] = [{
        "name": "קרן פנסיה סינתטית " + str(i) + " ארוכת שם לצורך בדיקת גלישת טקסט",
        "provider": "חברת ניהול סינתטית", "type": "קרן פנסיה",
        "reported_total": "1234567.89", "statement_date": "2026-11-01",
        "verification": "דיווח מקור אינו אישור חישוב"
    } for i in range(19)]
    sample["capital_assets"] = [{
        "name": "נכס הוני סינתטי " + str(i) + " - תיאור ארוך שמטרתו לבחון חלוקת עמודים",
        "category": "נכס הוני", "value": "2345678.12",
        "value_date": "2026-10-01", "verification": "unverified"
    } for i in range(9)]
    sample["preferred"] = {
        "name": "חלופה סינתטית מועדפת", "rationale": "נימוק מקצועי ארוך " * 28,
        "version_at_selection": 2, "saved_at": "2026-11-15T00:00:00Z", "outdated": True,
    }
    sample["warnings"].extend(["מידע מהותי אינו מאומת."] * 4)
    payload = render_pdf(sample)
    assert payload.startswith(b"%PDF") and len(payload) > 3000
    assert sample["cashflow_results"] is None
    assert sample["calculation_traceability"] == "not_established"
    destination = Path("../acceptance-evidence/m12-updated-multipage-synthetic.pdf")
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(payload)

def test_491_case9_report_includes_all_plans_without_inventing_receipts(monkeypatch):
    """Read canonical choices and render the same four values in PDF."""
    from datetime import date
    import app.services.m12_draft_report_service as svc
    import app.services.m12_draft_pdf as pdf

    first = SimpleNamespace(
        scenario_id="scenario-9", name="חלופה א", version=4,
        status="draft", retirement_date=date(2027, 2, 4),
        created_at=None,
    )
    second = SimpleNamespace(
        scenario_id="scenario-10", name="חלופה ב", version=2,
        status="draft", retirement_date=None, created_at=None,
    )
    db = _empty_database()
    db.scalars.side_effect = [[], [], [], [], [], [], [first, second]]
    db.scalar.return_value = None

    def canonical(_db, _client_id, scenario_id):
        decisions = [
            {"decision_id": "capital-30", "source_product_id": "product-x",
             "source_component_id": "component-x", "component_code": "תגמולי_עובד_אחרי_2000",
             "action": "capital_asset", "amount": "30.00",
             "effective_date": "2027-02-04", "validation_state": "unverified"},
            {"decision_id": "capitalize-20", "source_product_id": "product-x",
             "source_component_id": "component-x", "component_code": "תגמולי_עובד_אחרי_2000",
             "action": "capitalization_planned", "amount": "20.00",
             "effective_date": "2027-02-04", "validation_state": "needs_revalidation"},
        ] if scenario_id == first.scenario_id else []
        return {"decisions": decisions}

    def severance(_db, _client_id, scenario_id):
        return {"choices": [{
            "source_kind": "pension_component", "source_id": "severance-c",
            "choice": "PLANNED_WITHDRAWAL", "planned_amount_ils": "40.00",
            "planned_date": "2027-02-04", "state": "DRAFT_ONLY",
        }] if scenario_id == first.scenario_id else []}

    monkeypatch.setattr(svc, "read_scenario", canonical)
    monkeypatch.setattr(svc, "read_severance_choices", severance)
    monkeypatch.setattr(svc, "_scenario_assumptions", lambda _db, sid: [
        {"title": "רגישות", "value": "2.5%", "rationale": "בדיקה"}
    ] if sid == first.scenario_id else [])

    draft = svc.build(db, 901)
    a, b = draft["scenarios"]
    assert [(d["action"], d["declared_amount"]) for d in a["decisions"]] == [
        ("capital_asset", "30.00"), ("capitalization_planned", "20.00"),
    ]
    assert a["decisions"][1]["validation_state"] == "needs_revalidation"
    assert a["severance_planning_decisions"][0]["planned_amount_ils"] == "40.00"
    assert a["severance_planning_decisions"][0]["planned_date"] == "2027-02-04"
    assert a["scenario_specific_assumptions"][0]["value"] == "2.5%"
    assert b["scenario_specific_assumptions"] == []
    assert b["severance_planning_decisions"] == []
    assert draft["cashflow_results"] is None
    assert "unified_financial_results" not in draft

    draft["pension_products"] = [{
        "name": "מוצר בדיקה", "type": "provident_fund",
        "provider": None, "reported_total": None,
        "statement_date": None, "verification": "unverified",
        "components": [{"component": "תגמולי_עובד_אחרי_2000", "balance": "100.00"}],
    }]
    pdf_text = []
    original_p = pdf._p
    def capture(value, *args, **kwargs):
        pdf_text.append(str(value))
        return original_p(value, *args, **kwargs)
    monkeypatch.setattr(pdf, "_p", capture)
    result = pdf.render_pdf(draft)
    combined = "\n".join(pdf_text)
    assert result.startswith(b"%PDF") and len(result) > 1200
    for expected in ("30.00 ₪", "20.00 ₪", "40.00 ₪", "04/02/2027",
                     "היוון מתוכנן", "רגישות", "2.5%",
                     "לא חושב תקבול מהיוון", "דרוש אימות",
                     "לא נמסרה יתרה כוללת", "100.00 ₪"):
        assert expected in combined, expected
    assert combined.count("2.5%") == 1
    db.commit.assert_not_called()


def test_pdf_reviewed_income_is_localized_without_promoting_it_to_verified():
    assert _he("reviewed") == "נבדק"
    assert _he("verified") == "אומת"


@pytest.mark.parametrize(("state", "row", "blockers", "expected", "amount"), [
    ("NONBINDING_GROSS", {"month": "2040-01", "cashflow_state": "COMPLETE", "gross_income_total_ils": "0.00"}, [], "COMPLETE", "0.00"),
    ("NONBINDING_GROSS", {"month": "2040-02", "cashflow_state": "COMPLETE", "gross_income_total_ils": "1999.00"}, [], "UNAVAILABLE", None),
    ("NONBINDING_GROSS", {"month": "2040-01", "cashflow_state": "PARTIAL", "gross_income_total_ils": "1999.00"}, [], "UNAVAILABLE", None),
    ("BLOCKED", None, ["income:1:STAGE6_CASHFLOW_PARTIAL_MONTH_PRORATION_UNDEFINED"], "PARTIAL_MONTH", None),
    ("BLOCKED", None, ["UNIFIED_BASE_NOT_CURRENT"], "UNAVAILABLE", None),
])
def test_selected_month_projects_only_canonical_complete_gross(state, row, blockers, expected, amount):
    from app.api.m12_draft_report_routes import _month_display

    doc = {"unified_financial_results": {"domains": {"monthly_cashflow": {
        "state": state, "result": {"monthly_rows": [row]} if row else None,
        "blockers": blockers,
    }}}}
    assert _month_display(doc, "2040-01") == {"month": "2040-01", "state": expected, "gross_ils": amount}


@pytest.mark.parametrize("additional_blocker", [
    "UNIFIED_ORPHAN_ELECTION", "UNIFIED_INCOME_TARGET_STALE", "UNIFIED_RETIREMENT_TARGET_DATE_MISSING",
])
def test_empty_allocation_cashflow_does_not_ignore_other_currentness_blockers(monkeypatch, additional_blocker):
    from app.services import scenario_unified_engine_binding_service as svc

    def fail_if_called(*_args, **_kw):
        pytest.fail("unexpected gross execution for structurally blocked scenario")

    monkeypatch.setattr(svc, "build_complete_monthly_series_in_snapshot", fail_if_called)
    result = svc._cashflow(None, {"manifest": {"decisions": []}}, {
        "identity": {"client_id": 7, "scenario_id": "empty", "scenario_version": 2, "scenario_status": "draft"},
        "blockers": ["SCENARIO_DECISIONS_EMPTY_OR_INVALID", "UNIFIED_SOURCE_EVIDENCE_NOT_CONSISTENT",
                     "UNIFIED_DECISIONS_MISSING", additional_blocker],
    }, "2040-01", "2040-01")
    assert result["state"] == "BLOCKED" and result["result"] is None


def test_empty_allocation_without_any_admitted_income_is_not_displayed_as_zero(monkeypatch):
    from app.services import scenario_unified_engine_binding_service as svc

    monkeypatch.setattr(svc, "validate_monthly_cashflow_result", lambda *_a, **_kw: True)
    monkeypatch.setattr(svc, "build_complete_monthly_series_in_snapshot", lambda *_a, **_kw: {
        "manifest_fingerprint": "a"*64, "cashflow_state": "COMPLETE",
        "monthly_rows": [{"month": "2040-01", "cashflow_state": "COMPLETE",
                          "gross_income_total_ils": "0.00", "contributions": []}],
    })
    result = svc._cashflow(None, {"manifest": {"decisions": []}}, {
        "identity": {"client_id": 7, "scenario_id": "empty", "scenario_version": 2, "scenario_status": "draft"},
        "manifest_fingerprint": "a"*64,
        "blockers": ["SCENARIO_DECISIONS_EMPTY_OR_INVALID", "UNIFIED_SOURCE_EVIDENCE_NOT_CONSISTENT",
                     "UNIFIED_DECISIONS_MISSING"],
    }, "2040-01", "2040-01")
    assert result["state"] == "BLOCKED" and result["result"] is None

@pytest.mark.parametrize("has_pension,has_fixation,unavailable", [
    (True, False, False), (True, True, False), (False, True, False),
    (False, False, True), (False, False, False),
])
def test_pdf_distinguishes_saved_pensions_from_fixation_simulation(
    monkeypatch, has_pension, has_fixation, unavailable,
):
    from app.services import m12_draft_pdf as pdf

    draft = build(_empty_database(), 901)
    draft["fixation_summary"] = {
        "source_state": "UNAVAILABLE" if unavailable else "AVAILABLE",
        "saved_pensions": [{
            "origin": "manual", "payer_name": "משלם פיקטיבי", "monthly_amount_ils": "6000.00",
            "start_date": "2026-01-01",
        }] if has_pension else [],
        "simulation": {
            "monthly_exemption_ceiling_ils": "5422.25", "remaining_exempt_capital_ils": "976005",
            "exemption_rate_percent": "57.5",
        } if has_fixation else None,
    }
    labels = []
    paragraph = pdf._p

    def capture(value, *args, **kwargs):
        labels.append(str(value))
        return paragraph(value, *args, **kwargs)

    monkeypatch.setattr(pdf, "_p", capture)
    assert pdf.render_pdf(draft).startswith(b"%PDF")
    assert ("קצבאות שמורות" in labels) is (has_pension or unavailable)
    assert ("קיבוע זכויות: תוצאת סימולציה" in labels) is has_fixation
    assert ("משלם פיקטיבי" in labels) is has_pension
    assert ("57.5%" in labels) is has_fixation
    assert ("לא חושב פטור לקצבה בטיוטה זו." in labels) is ((has_pension or unavailable) and not has_fixation)
    if has_pension and has_fixation:
        assert labels.index("קצבאות שמורות") < labels.index("משלם פיקטיבי") < labels.index("קיבוע זכויות: תוצאת סימולציה")

def test_pdf_comparison_makes_clear_numbers_are_counts_not_ils(monkeypatch):
    from app.services import m12_draft_pdf as pdf
    doc = build(_empty_database(), 903)
    assert all(token not in " ".join(doc["warnings"]) for token in ("M09", "M10", "M11", "Stage 6"))
    seen = []
    paragraph = pdf._p

    def capture(value, *args, **kwargs):
        seen.append(str(value))
        return paragraph(value, *args, **kwargs)

    monkeypatch.setattr(pdf, "_p", capture)
    render_pdf(doc)
    assert "השוואת החלטות תכנון בין החלופות" not in seen
    doc["scenarios"] = [
        {"name": "חלופת קצבה", "version": 1, "status": "draft", "preferred": True,
         "decisions": [{"component": "תגמולי_עובד_אחרי_2000", "action": "pension",
                        "declared_amount": "4200.00", "effective_date": None, "validation_state": "unverified"}]},
        {"name": "חלופה ללא הקצאה", "version": 1, "status": "draft", "preferred": False, "decisions": []},
    ]
    seen.clear()
    render_pdf(doc)
    begin = seen.index("השוואת החלטות תכנון בין החלופות")
    end = seen.index("הנחות כלליות של המתכנן (הנחות ייחודיות מוצגות בכל חלופה)")
    assert seen[begin:end] == [
        "השוואת החלטות תכנון בין החלופות", "הטבלה מציגה מספר החלטות, לא סכומי קצבה או הון.",
        "מהן להיוון", "מהן להון", "מהן לקצבה", "סה״כ החלטות", "חלופה",
        "0", "0", "1", "1", "חלופת קצבה (מועדפת)", "0", "0", "0", "0", "חלופה ללא הקצאה",
    ]
    assert "4,200.00 ₪" in seen[:begin]


def test_pdf_translates_missing_employment_and_nonapplicable_verification():
    assert _he("unknown") == "לא ידוע"
    assert _he("verification not applicable") == "אימות אינו חל"


def test_m12_preview_digest_covers_no_month_client_and_semantics(monkeypatch):
    from app.api import m12_draft_report_routes as routes

    fixture = {"generated_at": "clock-a", "preferred": {"name": "A"}, "warnings": ["not final"]}
    monkeypatch.setattr(routes, "build_with_unified_financial_evidence", lambda *a, **k: dict(fixture))
    original = routes._projection(None, 7, None)
    assert "gross_month" not in original
    assert len(original["preview_fingerprint"]) == 64
    fixture["generated_at"] = "clock-b"
    assert routes._projection(None, 7, None)["preview_fingerprint"] == original["preview_fingerprint"]
    assert routes._projection(None, 8, None)["preview_fingerprint"] != original["preview_fingerprint"]
    assert routes._projection(None, 7, "2027-11")["preview_fingerprint"] != original["preview_fingerprint"]
    fixture["preferred"] = {"name": "B"}
    assert routes._projection(None, 7, None)["preview_fingerprint"] != original["preview_fingerprint"]


def test_m12_download_only_accepts_matching_preview_when_supplied(monkeypatch):
    from types import SimpleNamespace
    from starlette.datastructures import QueryParams
    from app.api import m12_draft_report_routes as routes

    tok = "a" * 64
    monkeypatch.setattr(routes, "_projection", lambda *a: {"preview_fingerprint": tok})
    render = Mock(return_value=b"%PDF-current")
    monkeypatch.setattr(routes, "render_pdf", render)
    db = Mock()
    def download(query):
        req = SimpleNamespace(query_params=QueryParams(query), state=SimpleNamespace(), app=SimpleNamespace(
            state=SimpleNamespace(stage6_preview_enabled=True)))
        return routes.download_draft(req, client_id=7, db=db)
    assert download("expected_fingerprint=" + tok).status_code == 200
    assert download("").status_code == 200  # fresh no-preview legacy API
    render.reset_mock()
    assert download("expected_fingerprint=").status_code == 409
    assert download("expected_fingerprint=old").status_code == 409
    assert download("expected_fingerprint=" + tok + "&expected_fingerprint=" + tok).status_code == 409
    assert download("month=2027-11").status_code == 409
    render.assert_not_called()
    assert download("month=2027-11&expected_fingerprint=" + tok).status_code == 200
