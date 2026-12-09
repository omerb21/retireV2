"""M12-P1 read-only draft projection of existing facts, not a calculator or authority."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from sqlalchemy import select
from sqlalchemy import text
from sqlalchemy.orm import Session
from app.models.client import Client
from app.models.pension_product import PensionProduct, PensionProductComponent
from app.models.retirement_facts import CapitalAsset, RecurringIncome, RecurringExpense, PlannerAssumption
from app.models.missing_data_item import MissingDataItem
from app.models.scenario_draft import ScenarioDraft
from app.models.m11_preferred_scenario import M11PreferredScenarioRevision
from app.services.scenario_draft_service import read as read_scenario
from app.services.scenario_severance_planning_service import read_choices as read_severance_choices
from app.services.scenario_draft_service import DraftError
from app.services.scenario_specific_assumptions_service import _previous as _scenario_assumptions
from app.services.m12_fixation_summary import saved_pension_summary, fixation_display


_NO_BOUND_RESULTS_WARNING = "אין תוצאות חישוב עדכניות שמשויכות לחלופה המועדפת."

def build_with_unified_financial_evidence(
    db: Session, client_id: int, *, month: str | None = None,
) -> dict:
    """M12 preview and admitted results from one PG read-only snapshot.

    The existing M12 endpoint owns the request's transaction. Establish its
    snapshot *before* any data reads, and use the existing engine binding
    extension in that session, never a second financial calculation route.
    """
    if db.get_bind().dialect.name != "postgresql":
        raise DraftError("M12_UNIFIED_REQUIRES_POSTGRESQL", 409)
    db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
    with db.no_autoflush:
        summary, displayed_pension_aliases = saved_pension_summary(db, client_id)
        draft = build(db, client_id, displayed_pension_aliases=displayed_pension_aliases)
        draft["fixation_summary"] = summary
        # A manually entered pension is not a holding or a capital asset. Do
        # not imply that there is no pension when the client has a saved source.
        if summary["saved_pensions"] or summary["source_state"] == "UNAVAILABLE":
            draft["warnings"] = [warning for warning in draft["warnings"]
                                  if warning != "לא קיימים בתיק מוצרים פנסיוניים או נכסי הון להצגה."]
        preferred = draft.get("preferred")
        if not preferred or preferred.get("outdated"):
            return draft
        selected = [r for r in draft["scenarios"] if r["preferred"]]
        if len(selected) != 1:
            return draft
        from app.services.scenario_snapshot_candidate_service import _build_pair_in_snapshot
        from app.services.scenario_snapshot_candidate_service import ScenarioSnapshotError
        from app.services.scenario_unified_engine_binding_service import _assemble_bound
        scenario_id = selected[0]["scenario_id"]
        try:
            bound = _build_pair_in_snapshot(
                db, client_id, scenario_id, None,
                snapshot_extension=lambda db_, pair: _assemble_bound(
                    db_, pair, client_id, scenario_id,
                    start_month=month, end_month=month,
                ),
            )
        except ScenarioSnapshotError:
            draft["warnings"].append(
                "לא ניתן לאמת את תמונת החישוב המאוחדת. מוצגים נתוני טיוטה בלבד."
            )
            return draft
        if (selected[0].get("retirement_date") is not None
                and bound.get("base", {}).get("reference_dates", {}).get("retirement_target_date")
                    != selected[0]["retirement_date"]):
            draft["warnings"].append("התוצאה הפיננסית אינה תואמת למועד הפרישה בחלופה; מוצגות החלטות תכנון בלבד.")
            return draft
        return attach_unified_financial_evidence(draft, bound)


def attach_unified_financial_evidence(draft: dict, bound: dict) -> dict:
    """Render an already verified unified snapshot as a *draft* M12 appendix.

    Never execute engines or turn blocked/null domains into zero. The caller
    must obtain `bound` from the existing unified read-only snapshot owner.
    An unrelated client or stale preferred scenario cannot be attached.
    """
    from copy import deepcopy
    from app.services.scenario_unified_engine_binding_service import (
        CONTRACT as BINDING_CONTRACT,
    )
    from app.services.scenario_unified_result_service import (
        CONTRACT as BASE_CONTRACT, FINANCIAL_DOMAINS,
    )

    identity = bound.get("identity", {})
    base = bound.get("base", {})
    preferred = draft.get("preferred")
    candidates = [row for row in draft.get("scenarios", []) if row.get("preferred")]
    if (bound.get("schema_version") != BINDING_CONTRACT
            or base.get("schema_version") != BASE_CONTRACT
            or identity != base.get("identity")
            or type(identity.get("scenario_version")) is not int
            or identity.get("scenario_status") != "draft"
            or not preferred or preferred.get("outdated")
            or len(candidates) != 1
            or candidates[0].get("version") != identity["scenario_version"]
            or candidates[0].get("version") != preferred.get("version_at_selection")
            or candidates[0].get("scenario_id") != identity.get("scenario_id")
            or (candidates[0].get("retirement_date") is not None
                and candidates[0]["retirement_date"] != base.get("reference_dates", {}).get("retirement_target_date"))
            or not isinstance(bound.get("result_fingerprint"), str)
            or len(bound["result_fingerprint"]) != 64
            or set(bound.get("domain_results", {})) != set(FINANCIAL_DOMAINS)):
        raise DraftError("M12_UNIFIED_SNAPSHOT_IDENTITY_OR_VERSION_INVALID", 409)

    domains = {}
    for name in FINANCIAL_DOMAINS:
        source = bound["domain_results"][name]
        state = source.get("state")
        if state not in {"BLOCKED", "NOT_REQUESTED", "NONBINDING_ESTIMATE",
                         "NONBINDING_GROSS", "NONBINDING_PROJECTION",
                         "NONBINDING_TAX_SIMULATION"}:
            raise DraftError("M12_UNIFIED_DOMAIN_STATE_INVALID", 409)
        positive = state.startswith("NONBINDING_")
        if ((source.get("result") is None) == positive
                or (source.get("result_fingerprint") is None) == positive
                or source.get("professional_authority") is not False):
            raise DraftError("M12_UNIFIED_DOMAIN_EVIDENCE_INVALID", 409)
        domains[name] = {
            "state": state,
            "result": deepcopy(source["result"]) if positive else None,
            "result_fingerprint": source.get("result_fingerprint"),
            "producer_contract": source.get("producer_contract"),
            "blockers": deepcopy(source.get("blockers", [])),
            "professional_authority": False,
        }
        if name == "severance" and isinstance(source.get("planning"), dict):
            planning = source["planning"]
            if (planning.get("client_id") != identity.get("client_id")
                    or planning.get("scenario_id") != identity.get("scenario_id")
                    or planning.get("scenario_version") != identity.get("scenario_version")
                    or planning.get("execution_allowed") is not False):
                raise DraftError("M12_SEVERANCE_PLANNING_IDENTITY_INVALID", 409)
            domains[name]["planning"] = deepcopy(planning)
        if name == "fixation_tax" and isinstance(source.get("readiness"), dict):
            readiness = source["readiness"]
            if (readiness.get("client_id") != identity.get("client_id")
                    or readiness.get("scenario_id") != identity.get("scenario_id")
                    or readiness.get("scenario_version") != identity.get("scenario_version")
                    or readiness.get("execution_allowed") is not False):
                raise DraftError("M12_FIXATION_READINESS_IDENTITY_INVALID", 409)
            domains[name]["readiness"] = {
                "readiness_state": readiness.get("readiness_state"),
                "readiness_fingerprint": readiness.get("readiness_fingerprint"),
                "blockers": deepcopy(readiness.get("blockers", [])),
            }
    withdrawal = bound.get("hypothetical_withdrawal_simulation")
    if withdrawal is not None:
        if (not isinstance(withdrawal, dict)
                or any(withdrawal.get(key) != identity[key] for key in
                       ("client_id", "scenario_id", "scenario_version"))
                or withdrawal.get("manifest_fingerprint") != bound["base"].get("manifest_fingerprint")
                or withdrawal.get("execution_allowed") is not False):
            raise DraftError("M12_WITHDRAWAL_SIMULATION_IDENTITY_INVALID", 409)
    out = deepcopy(draft)
    if "fixation_summary" in out:
        out["fixation_summary"]["simulation"] = fixation_display(
            domains["fixation_tax"], identity, base.get("manifest_fingerprint"),
        )
    out["unified_financial_results"] = {
        "scenario_id": identity["scenario_id"],
        "scenario_version": identity["scenario_version"],
        "result_fingerprint": bound["result_fingerprint"],
        "domains": domains,
        "planning_cashflow_events": deepcopy(bound.get("planning_cashflow_events", [])),
        "hypothetical_withdrawal_simulation": deepcopy(withdrawal),
        "planning_cashflow_overlay": deepcopy(bound.get("planning_cashflow_overlay")),
        "net_income": {
            "state": "BLOCKED", "result": None,
            "blockers": deepcopy(bound.get("net_income", {}).get("blockers", [])),
        },
    }
    out["calculation_traceability"] = "unified_snapshot_draft_only"
    # The first-stage warning says that no computed scenario results are shown.
    # It is no longer accurate when the verified 415 appendix was attached.
    out["warnings"] = [warning for warning in out["warnings"]
                       if warning != _NO_BOUND_RESULTS_WARNING]
    out["draft"] = True
    out["warnings"].append(
        "תוצאות תכנון מאוחדות, שאינן אישור מוסדי או תוכנית פרישה סופית."
    )
    return out


def _value(value):
    """JSON-safe, preserving missingness: None is never cast to zero."""
    if value is None:
        return None
    if isinstance(value, Decimal):
        return format(value, "f")
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value


def _active_import_ambiguities(db: Session, client_id: int) -> set[str]:
    """Carry the existing intake warning, without verifying/classifying money.

    Match the latest recorded import version and its exact source link.
    Edits/conversion/reversal are not import changes or proof. An earlier
    upload superseded by a later import is history, and silence is not approval.
    Query only ids; no raw XML or underlying diagnostic data reaches the draft.
    """
    if db.get_bind().dialect.name != "postgresql":
        return set()
    return set(db.scalars(text("""
        SELECT DISTINCT p.product_id
        FROM pension_products p
        JOIN LATERAL (
            SELECT max(t.product_version) AS import_version
            FROM c03b_component_source_versions t
            WHERE t.client_id = p.client_id AND t.product_id = p.product_id
              AND t.product_version <= p.version
              AND t.source_kind = 'xml' AND t.producer_kind = 'import_source_batch'
        ) AS latest ON latest.import_version IS NOT NULL
        JOIN c03b_component_source_versions v
          ON (v.client_id, v.product_id, v.product_version) =
             (p.client_id, p.product_id, latest.import_version)
        CROSS JOIN LATERAL jsonb_array_elements(v.source_manifest) AS m(entry)
        JOIN pension_product_source_links l
          ON l.client_id = p.client_id AND l.product_id = p.product_id
          AND l.source_link_id = (m.entry ->> 'source_link_id')
          AND l.checksum = (m.entry ->> 'checksum')
          AND l.batch_identity = v.producer_reference
        WHERE p.client_id = :client
          AND p.source_kind = 'imported'
          AND v.source_kind = 'xml' AND v.producer_kind = 'import_source_batch'
          AND v.provenance_state = 'unproven'
          AND CAST(l.diagnostics AS jsonb) @> CAST(:warning AS jsonb)
        """), {"client": client_id,
                "warning": '[{"code":"severance_source_ambiguity","unresolved":true}]'}))


def build(db: Session, client_id: int, *,
          displayed_pension_aliases: frozenset[str] = frozenset()) -> dict:
    client = db.get(Client, client_id)
    if client is None:
        raise DraftError("CLIENT_NOT_FOUND", 404)
    products = list(db.scalars(select(PensionProduct).where(PensionProduct.client_id == client_id)
                               .order_by(PensionProduct.product_name, PensionProduct.product_id)))
    components_by_product = {p.product_id: [] for p in products}
    active_ambiguity = _active_import_ambiguities(db, client_id) if any(
        p.source_kind == "imported" for p in products
    ) else set()
    if products:
        components = db.scalars(select(PensionProductComponent).where(
            PensionProductComponent.product_id.in_(components_by_product)
        ).order_by(PensionProductComponent.product_id, PensionProductComponent.component_code))
        for component in components:
            components_by_product[component.product_id].append({
                "component": component.component_code,
                "balance": _value(component.balance),
            })
    assets = list(db.scalars(select(CapitalAsset).where(
        CapitalAsset.client_id == client_id, CapitalAsset.lifecycle_status == "current"
    ).order_by(CapitalAsset.id)))
    incomes = list(db.scalars(select(RecurringIncome).where(
        RecurringIncome.client_id == client_id, RecurringIncome.lifecycle_status == "current"
    ).order_by(RecurringIncome.id)))
    expenses = list(db.scalars(select(RecurringExpense).where(
        RecurringExpense.client_id == client_id, RecurringExpense.lifecycle_status == "current"
    ).order_by(RecurringExpense.id)))
    assumptions = list(db.scalars(select(PlannerAssumption).where(
        PlannerAssumption.client_id == client_id, PlannerAssumption.lifecycle_status == "current"
    ).order_by(PlannerAssumption.id)))
    missing = list(db.scalars(select(MissingDataItem).where(
        MissingDataItem.client_id == client_id, (MissingDataItem.advisory_status.is_(None) | (MissingDataItem.advisory_status != "resolved"))
    ).order_by(MissingDataItem.created_at)))
    scenarios = list(db.scalars(select(ScenarioDraft).where(
        ScenarioDraft.client_id == client_id, ScenarioDraft.status != "archived"
    ).order_by(ScenarioDraft.created_at, ScenarioDraft.scenario_id)))
    product_names = {p.product_id: p.product_name for p in products}
    # Reuse canonical scenario readers: they resolve current source staleness,
    # and expose saved severance choices even when no payment was calculated.
    decisions_by_scenario = {}
    severance_by_scenario = {}
    for scenario in scenarios:
        canonical = read_scenario(db, client_id, scenario.scenario_id)
        decisions_by_scenario[scenario.scenario_id] = [{
            "decision_id": item["decision_id"],
            "source_product_id": item["source_product_id"],
            "source_product_name": product_names.get(item["source_product_id"]),
            "source_component_id": item["source_component_id"],
            "component": item["component_code"],
            "action": item["action"],
            "declared_amount": item["amount"],
            "effective_date": item["effective_date"],
            "validation_state": item["validation_state"],
            "qualified_calculation": False,
        } for item in canonical["decisions"]]
        severance_by_scenario[scenario.scenario_id] = read_severance_choices(
            db, client_id, scenario.scenario_id,
        )["choices"]
    history = db.scalar(select(M11PreferredScenarioRevision).where(
        M11PreferredScenarioRevision.client_id == client_id
    ).order_by(M11PreferredScenarioRevision.revision.desc()).limit(1))
    selected = next((s for s in scenarios if history and s.scenario_id == history.scenario_id), None)
    outdated = bool(history and (
        selected is None or selected.version != history.scenario_version
        or selected.status != "draft"
    ))
    warnings = [
        "טיוטת תכנון בלבד. בחירת החלופה אינה מאשרת חישובים.",
        _NO_BOUND_RESULTS_WARNING,
    ]
    if not history:
        warnings.append("לא נשמרה חלופה מועדפת.")
    elif outdated:
        warnings.append("החלופה המועדפת השתנתה, דורשת אימות מחדש או אינה פעילה.")
    if not products and not assets:
        warnings.append("לא קיימים בתיק מוצרים פנסיוניים או נכסי הון להצגה.")
    for scenario in scenarios:
        if scenario.status == "needs_revalidation":
            warnings.append("חלופה '" + scenario.name + "' דורשת אימות מחדש.")
        if any(d["validation_state"] == "needs_revalidation" for d in decisions_by_scenario[scenario.scenario_id]):
            warnings.append("קיימות החלטות בחלופות שדורשות בדיקה מחדש.")
    return {
        "document_kind": "M12_FIRST_STAGE_DRAFT",
        "draft": True,
        "client": {
            "name": client.display_name,
            "birth_date": _value(client.birth_date),
            "employment_status": client.employment_status,
            "planned_retirement_date": _value(client.planned_retirement_date),
            "planned_retirement_age": client.planned_retirement_age,
        },
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "pension_products": [{
            "name": p.product_name, "type": p.product_type,
            "provider": p.provider_name,
            "reported_total": _value(p.reported_product_total),
            "components": components_by_product[p.product_id],
            "statement_date": _value(p.statement_date),
            "verification": (
                "סיווג פיצויים בספק"
                if p.product_id in active_ambiguity else "דיווח מקור, אינו אישור חישוב"
            ),
        } for p in products],
        "capital_assets": [{
            "name": a.asset_description, "category": a.asset_category,
            "value": _value(a.known_value_amount),
            "value_date": _value(a.value_as_of_date),
            "verification": a.verification_state,
        } for a in assets],
        "incomes": [{
            "name": i.description, "amount": _value(i.amount),
            "frequency": i.frequency, "amount_basis": i.amount_basis,
            "verification": i.verification_state,
        } for i in incomes if f"income:{i.id}" not in displayed_pension_aliases],
        "expenses": [{
            "name": e.description, "amount": _value(e.amount),
            "frequency": e.frequency, "verification": e.verification_state,
        } for e in expenses],
        "scenarios": [{
            "scenario_id": s.scenario_id,
            "name": s.name, "version": s.version, "status": s.status,
            "retirement_date": _value(s.retirement_date),
            "preferred": bool(history and history.scenario_id == s.scenario_id),
            "scenario_specific_assumptions": _scenario_assumptions(db, s.scenario_id),
            "severance_planning_decisions": severance_by_scenario[s.scenario_id],
            "decisions": sorted(decisions_by_scenario[s.scenario_id],
                                key=lambda d: (d["component"], d["effective_date"], d["action"])),
        } for s in scenarios],
        "preferred": ({
            "name": selected.name if selected else "החלופה אינה פעילה",
            "version_at_selection": history.scenario_version,
            "rationale": history.rationale,
            "saved_at": _value(history.saved_at),
            "outdated": outdated,
        } if history else None),
        "assumptions": [{"title": a.title, "value": a.assumption_value_text,
                         "rationale": a.rationale} for a in assumptions],
        "missing_information": [{"label": m.missing_item_label,
                                 "status": m.missing_status} for m in missing],
        "warnings": warnings,
        "cashflow_results": None,
        "calculation_traceability": "not_established",
    }
