"""Package 2: admitted Stage 6 producers bound to one unified scenario snapshot.

Read-only internal service. No API, mutation, tax or net calculation.
The approved package-1 V1 envelope remains intact; this is a separately
versioned extension with nonbinding financial estimates only.
"""
from __future__ import annotations

from copy import deepcopy
from decimal import Decimal
import hmac

from app.services.scenario_input_manifest_service import _fingerprint
from app.services.scenario_snapshot_candidate_service import (
    ScenarioSnapshotError, build_manifest_candidate_snapshot,
)
from app.services.scenario_unified_result_service import (
    _assemble, FINANCIAL_DOMAINS, CONTRACT as BASE_CONTRACT,
)
from app.services.scenario_financial_evidence_service import (
    collect_scenario_financial_evidence,
)
from app.services.scenario_capital_projection_service import (
    build_scenario_capital_projection,
)
from app.services.scenario_fixation_readiness_service import (
    build_fixation_readiness, CONTRACT as FIXATION_READINESS_CONTRACT,
)
from app.services.scenario_fixation_approval_service import project_approval

from app.services.scenario_stage6_single_pension_estimate_service import (
    _aggregate_extension, _valid_sealed_result,
    AGGREGATE_CONTRACT,
)
from app.services.scenario_stage6_monthly_cashflow_service import (
    build_complete_monthly_series_in_snapshot, validate_monthly_cashflow_result,
    CONTRACT as CASHFLOW_CONTRACT,
)

CONTRACT = "UNIFIED_RETIREMENT_SCENARIO_ENGINE_BINDINGS_V1"
SEVERANCE_PLANNING_CONTRACT = "SEVERANCE_SCENARIO_PLANNING_BINDING_V1"
INERT_DOMAINS = {
    "capital": "CAPITAL_PROJECTION_IS_CLIENT_SCOPED_NOT_SCENARIO_ADMITTED",
    "severance": "SEVERANCE_SCENARIO_ADMISSION_NOT_DEFINED",
    "fixation_tax": "FIXATION_ELIGIBILITY_AND_SCENARIO_TAX_ADMISSION_REQUIRED",
    "scenario_comparison": "FULL_COMPARISON_OUT_OF_SCOPE_PACKAGE_2",
}
HASH = set("0123456789abcdef")


def _bound_domain(*, state: str, result=None, fingerprint=None,
                  blockers=(), producer=None):
    return {
        "state": state,
        "result": deepcopy(result),
        "result_fingerprint": fingerprint,
        "producer_contract": producer,
        "professional_authority": False,
        "blockers": sorted(set(blockers)),
    }


def _pension(db, pair, base):
    identity = base["identity"]
    client_id, scenario_id, version = (
        identity["client_id"], identity["scenario_id"], identity["scenario_version"],
    )
    if base["blockers"]:
        return _bound_domain(
            state="BLOCKED", blockers=["UNIFIED_BASE_NOT_CURRENT"],
            producer=AGGREGATE_CONTRACT,
        )
    aggregate = _aggregate_extension(
        client_id=client_id, scenario_id=scenario_id,
    )(db, pair)
    if (aggregate.get("schema_version") != AGGREGATE_CONTRACT
            or aggregate.get("client_id") != client_id
            or aggregate.get("scenario_id") != scenario_id
            or aggregate.get("scenario_version") != version
            or aggregate.get("execution_allowed") is not False):
        return _bound_domain(state="BLOCKED", blockers=["PENSION_AGGREGATE_IDENTITY_INVALID"],
                             producer=AGGREGATE_CONTRACT)
    preimage = {k: v for k, v in aggregate.items() if k != "aggregate_fingerprint"}
    expected = _fingerprint({
        "contract_version": "STAGE6_PENSION_DECISION_AGGREGATE_FINGERPRINT_V1",
        "result": preimage,
    })
    if (not isinstance(aggregate.get("aggregate_fingerprint"), str)
            or not hmac.compare_digest(expected, aggregate["aggregate_fingerprint"])):
        return _bound_domain(state="BLOCKED", blockers=["PENSION_AGGREGATE_FINGERPRINT_INVALID"],
                             producer=AGGREGATE_CONTRACT)
    expected_ids = sorted(
        row["decision_id"] for row in pair["manifest"]["decisions"]
        if row["action"] == "pension"
    )
    results = aggregate.get("decision_results")
    if (not isinstance(results, list)
            or sorted(row.get("decision_id") for row in results
                      if isinstance(row, dict)) != expected_ids
            or len(results) != len(expected_ids)
            or any(not _valid_sealed_result(
                row, client_id=client_id, scenario_id=scenario_id,
                decision_id=row["decision_id"],
            ) for row in results)):
        return _bound_domain(state="BLOCKED", blockers=["PENSION_DECISION_RESULT_INVALID"],
                             producer=AGGREGATE_CONTRACT)
    if any(row.get("scenario_version") not in (version, None) for row in results):
        return _bound_domain(state="BLOCKED", blockers=["PENSION_DECISION_VERSION_INVALID"],
                             producer=AGGREGATE_CONTRACT)
    ready = aggregate.get("aggregation_state") == "COMPLETE"
    if (not ready or not results or
            any(row["result_state"] != "RESULT_READY" for row in results) or
            not isinstance(aggregate.get("monthly_pension_gross_total_ils"), str) or
            not isinstance(aggregate.get("comparison_basis"), dict) or
            aggregate["comparison_basis"].get("retirement_target_date")
            != base["reference_dates"]["retirement_target_date"]):
        return _bound_domain(
            state="BLOCKED", blockers=aggregate.get("blockers") or
            ["PENSION_AGGREGATE_NOT_ADMITTED"], producer=AGGREGATE_CONTRACT,
        )
    # Stage 6 calls this a nonbinding estimate. Never promote it into a
    # guaranteed pension, insurer quote or taxation authority.
    return _bound_domain(
        state="NONBINDING_ESTIMATE", result=aggregate,
        fingerprint=aggregate["aggregate_fingerprint"],
        producer=AGGREGATE_CONTRACT,
    )


def _cashflow(db, pair, base, start_month, end_month):
    identity = base["identity"]
    client_id, scenario_id, version = (
        identity["client_id"], identity["scenario_id"], identity["scenario_version"],
    )
    # An empty active draft has no allocation to admit, not a stale one.
    # It can still have independent reported/saved income. Keep all other
    # base blockers (orphans, stale sources, dates or target) intact.
    income_only = (
        identity["scenario_status"] == "draft"
        and pair["manifest"]["decisions"] == []
        and set(base["blockers"]) == {
            "SCENARIO_DECISIONS_EMPTY_OR_INVALID",
            "UNIFIED_SOURCE_EVIDENCE_NOT_CONSISTENT",
            "UNIFIED_DECISIONS_MISSING",
        }
    )
    if base["blockers"] and not income_only:
        return _bound_domain(
            state="BLOCKED", blockers=["UNIFIED_BASE_NOT_CURRENT"],
            producer=CASHFLOW_CONTRACT,
        )
    result = build_complete_monthly_series_in_snapshot(
        db, pair, client_id=client_id, scenario_id=scenario_id,
        start_month=start_month, end_month=end_month,
    )
    if (not validate_monthly_cashflow_result(
            result, client_id=client_id, scenario_id=scenario_id,
            scenario_version=version, start_month=start_month, end_month=end_month,
        ) or result.get("manifest_fingerprint") != base["manifest_fingerprint"]):
        return _bound_domain(
            state="BLOCKED", blockers=["CASHFLOW_CONTRACT_INVALID"],
            producer=CASHFLOW_CONTRACT,
        )
    if result["cashflow_state"] != "COMPLETE":
        return _bound_domain(
            state="BLOCKED", blockers=result["blocker_codes"] or
            ["CASHFLOW_INCOMPLETE"], producer=CASHFLOW_CONTRACT,
        )
    if any(row["cashflow_state"] != "COMPLETE" or
           row["gross_income_total_ils"] is None
           for row in result["monthly_rows"]):
        return _bound_domain(state="BLOCKED", blockers=["CASHFLOW_MONTH_INCOMPLETE"],
                             producer=CASHFLOW_CONTRACT)
    if income_only and not any(row["contributions"] for row in result["monthly_rows"]):
        return _bound_domain(state="BLOCKED", blockers=["CASHFLOW_MONTH_INCOMPLETE"],
                             producer=CASHFLOW_CONTRACT)
    # The canonical Stage 6 producer already deduplicates source identities
    # and reconciles pension/recurring-income contributions. Never resummate.
    return _bound_domain(
        state="NONBINDING_GROSS", result=result,
        fingerprint=result["cashflow_fingerprint"],
        producer=CASHFLOW_CONTRACT,
    )


def _severance_planning_domain(base, evidence):
    """Non-monetary projection of saved severance choices from this snapshot.

    The canonical severance evidence adapter has already called read_choices
    inside the same database Session. Do not reopen a transaction or aggregate
    these amounts with pension, capital or historical grant amounts.
    """
    identity = base["identity"]
    expected = {key: identity[key] for key in (
        "client_id", "scenario_id", "scenario_version",
    )}
    if (any(evidence.get(key) != val for key, val in expected.items())
            or evidence.get("domain") != "severance"
            or evidence.get("authority_state") != "FACTUAL_EVIDENCE_ONLY"):
        raise ScenarioSnapshotError("SEVERANCE_EVIDENCE_IDENTITY_INVALID")
    choices = evidence.get("facts", {}).get("scenario_planning_choices")
    if (not isinstance(choices, dict)
            or any(choices.get(key) != val for key, val in expected.items())
            or choices.get("authority_state") != "DRAFT_ONLY"
            or choices.get("execution_allowed") is not False
            or not isinstance(choices.get("choices"), list)):
        raise ScenarioSnapshotError("SEVERANCE_PLANNING_IDENTITY_INVALID")
    rows = []
    seen = set()
    component_capacity = {
        row["component_id"]: Decimal(row["reported_balance_ils"])
        for row in evidence["facts"]["pension_severance_component_candidates"]
    }
    other_allocations = {}
    for row in base["decisions"]:
        source = row["decision"]
        key = source["component_id"]
        other_allocations[key] = other_allocations.get(key, Decimal("0")) + Decimal(source["amount"])
    blockers = {"SEVERANCE_PLANNING_NOT_PROFESSIONALLY_ADMITTED",
                *evidence["blockers"]}
    allowed_states = {
        "DRAFT_ONLY", "BLOCKED_SOURCE_STALE", "BLOCKED_SCENARIO_VERSION_STALE",
        "BLOCKED_SOURCE_MISSING_OR_FOREIGN", "BLOCKED_COMPONENT_OVERALLOCATED",
        "BLOCKED_GRANT_COMPONENT_OVERLAP_UNRECONCILED",
        "BLOCKED_SCENARIO_NOT_ACTIVE",
    }
    for item in choices["choices"]:
        if (not isinstance(item, dict)
                or item.get("client_id") != expected["client_id"]
                or item.get("scenario_id") != expected["scenario_id"]
                or item.get("current_scenario_version") != expected["scenario_version"]
                or item.get("source_kind") not in {"grant", "pension_component"}
                or item.get("state") not in allowed_states
                or item.get("execution_allowed") is not False
                or item.get("professional_authority") is not False
                or any(item.get(field) is not None for field in (
                    "actual_paid_amount_ils", "future_payable_amount_ils",
                    "exempt_amount_ils", "net_amount_ils",
                ))):
            raise ScenarioSnapshotError("SEVERANCE_PLANNING_CHOICE_INVALID")
        key = (item["source_kind"], item.get("source_id"))
        if not isinstance(key[1], str) or not key[1] or key in seen:
            raise ScenarioSnapshotError("SEVERANCE_PLANNING_SOURCE_DUPLICATE")
        seen.add(key)
        choice_blockers = ["SEVERANCE_PLANNING_NOT_PROFESSIONALLY_ADMITTED"]
        if item["state"] != "DRAFT_ONLY":
            choice_blockers.append(item["state"])
            blockers.add(item["state"])
        if "SEVERANCE_GRANT_COMPONENT_OVERLAP_UNRECONCILED" in evidence["blockers"]:
            choice_blockers.append("SEVERANCE_GRANT_COMPONENT_OVERLAP_UNRECONCILED")
        remaining = None
        planned_withdrawal = None
        if (item["source_kind"] == "pension_component"
                and item["state"] == "DRAFT_ONLY"
                and "SEVERANCE_GRANT_COMPONENT_OVERLAP_UNRECONCILED" not in evidence["blockers"]
                and item["source_id"] in component_capacity):
            amount = (Decimal(item["planned_amount_ils"])
                      if item["planned_amount_ils"] is not None else Decimal("0"))
            balance = component_capacity[item["source_id"]]
            rest = balance - amount - other_allocations.get(item["source_id"], Decimal("0"))
            if rest >= 0:
                remaining = format(rest, ".2f")
                if item["choice"] == "PLANNED_WITHDRAWAL" and item["planned_amount_ils"] is not None:
                    planned_withdrawal = item["planned_amount_ils"]
            else:
                blockers.add("SEVERANCE_COMPONENT_OVERALLOCATED")
                choice_blockers.append("SEVERANCE_COMPONENT_OVERALLOCATED")
        rows.append({
            "source_kind": item["source_kind"],
            "source_id": item["source_id"],
            "choice": item["choice"],
            "planned_amount_ils": item["planned_amount_ils"],
            "planned_date": item.get("planned_date"),
            "source_fingerprint": item["source_fingerprint"],
            "saved_from_scenario_version": item["saved_from_scenario_version"],
            "state": item["state"],
            "blockers": sorted(set(choice_blockers)),
            "execution_allowed": False,
            "professional_authority": False,
            "actual_payment_ils": None,
            "tax_exemption_ils": None,
            "tax_due_ils": None,
            "net_cashflow_ils": None,
            "withdrawable_capital_ils": None,
            "hypothetical_source_remaining_ils": remaining,
            "hypothetical_planned_withdrawal_ils": planned_withdrawal,
        })
    # Sorting also makes equivalent source selection ordering deterministic.
    rows.sort(key=lambda item: (item["source_kind"], item["source_id"]))
    planning = {
        "contract": SEVERANCE_PLANNING_CONTRACT,
        **expected,
        "choices": rows,
        "blockers": sorted(blockers),
        "evidence_fingerprint": evidence["evidence_fingerprint"],
        "execution_allowed": False,
        "professional_authority": False,
        "approved_withdrawal_ils": None,
        "actual_grants_paid_ils": None,
        "approved_continuity": None,
        "exempt_amount_ils": None,
        "tax_due_ils": None,
        "net_cashflow_ils": None,
        "withdrawable_capital_ils": None,
    }
    planning["planning_fingerprint"] = _fingerprint(planning)
    domain = _bound_domain(
        state="BLOCKED", blockers=blockers,
        producer=SEVERANCE_PLANNING_CONTRACT,
    )
    # Contract extension: positive planning evidence is NOT a financial result.
    # Preserve the approved blocked-domain shape and its null result fingerprint.
    domain["planning"] = planning
    return domain


def _fixation_simulation(db, base, readiness):
    """Use the admitted existing M07 engine, never an inferred tax bracket.

    A valid scenario-specific admission can yield a nonbinding fixation
    simulation. The result is neither personal income tax nor an official
    determination, and cannot authorize net cashflow.
    """
    from app.services import scenario_fixation_admission_preparation_service as preparation
    from app.services import scenario_fixation_admission_eligibility_service as eligibility
    from app.services import scenario_fixation_admission_review_service as admission_review
    from app.services.fixation_service import calculate_fixation_payload

    identity = base["identity"]
    client_id, scenario_id = identity["client_id"], identity["scenario_id"]
    if base["blockers"]:
        return _bound_domain(state="BLOCKED", blockers=["FIXATION_SCENARIO_BASE_NOT_CURRENT"])
    prepared = preparation.prepare(db, client_id, scenario_id, current_readiness=readiness)
    if prepared["state"] != "PREPARED" or not isinstance(prepared.get("candidate"), dict):
        return _bound_domain(
            state="BLOCKED", blockers=(prepared["incomplete_reasons"] +
                                       prepared["blockers"] or ["FIXATION_SCENARIO_NOT_PREPARED"]),
        )
    # Historical entries in this preparation path contain the reported total,
    # not a typed exempt portion. Neither inclusion, exclusion, or free text
    # can establish the amount to subtract. Don't publish a financial result
    # using the total (or silently using zero) when any positive payment exists.
    if any(item["amount"] != 0 for item in prepared["candidate"]["actual_capitalizations"]):
        return _bound_domain(
            state="BLOCKED",
            blockers=["FIXATION_HISTORICAL_CAPITALIZATION_EXEMPT_AMOUNT_UNAVAILABLE"],
        )
    eligible = eligibility.assess(db, client_id, scenario_id,
                                  current_readiness=readiness)
    if eligible["state"] != "ELIGIBLE_FOR_ADMISSION_REVIEW":
        return _bound_domain(state="BLOCKED", blockers=[
            item["code"] for item in eligible["reasons"]
        ] or ["FIXATION_SCENARIO_NOT_ELIGIBLE"])
    admitted = admission_review.review(
        db, client_id, scenario_id,
        expected_preparation_fingerprint=prepared["preparation_fingerprint"],
        expected_eligibility_fingerprint=eligible["eligibility_fingerprint"],
        current_readiness=readiness,
    )
    if admitted["state"] != "ADMITTED_FOR_REVIEW":
        return _bound_domain(state="BLOCKED", blockers=[
            item["code"] for item in admitted["reasons"]
        ] or ["FIXATION_SCENARIO_ADMISSION_REJECTED"])
    # The M07 admission layer has already checked this exact candidate and
    # fingerprint. The canonical calculation API performs admission again.
    # Never invoke an external CPI/indexation provider in this read snapshot.
    try:
        result = calculate_fixation_payload(
            prepared["candidate"], client_id=client_id, db_session=db,
            cbs_calculator=admission_review._external_validation_forbidden,
            use_persisted_grants=False,
        )
    except admission_review._ExternalValidationAttempt:
        return _bound_domain(
            state="BLOCKED", blockers=["FIXATION_EXTERNAL_VALIDATION_REQUIRED"],
        )
    if result.status != "success":
        return _bound_domain(state="BLOCKED", blockers=[
            getattr(item, "code", "FIXATION_ENGINE_VALIDATION_FAILED")
            for item in result.validation_errors
        ] or ["FIXATION_ENGINE_NOT_SUCCESSFUL"])
    native = result.model_dump(mode="json")
    simulation = {
        "contract": "SCENARIO_NONBINDING_FIXATION_SIMULATION_V1",
        **{key: identity[key] for key in ("client_id", "scenario_id", "scenario_version")},
        "manifest_fingerprint": base["manifest_fingerprint"],
        "preparation_fingerprint": prepared["preparation_fingerprint"],
        "eligibility_fingerprint": eligible["eligibility_fingerprint"],
        "admission_review_fingerprint": admitted["admission_review_fingerprint"],
        "readiness_fingerprint": readiness["readiness_fingerprint"],
        "result_kind": "SIMULATION_NOT_TAX_AUTHORITY_APPROVAL",
        "fixation_result": native,
        "personal_income_tax_ils": None,
        "net_income_ils": None,
        "tax_authority_approval": None,
    }
    return _bound_domain(
        state="NONBINDING_TAX_SIMULATION", result=simulation,
        fingerprint=_fingerprint(simulation),
        producer="M07_FIXATION_ENGINE_EXISTING", blockers=[],
    )


def _planned_cashflow_events(base, domains):
    """Dated hypothetical events, *not* admitted cashflow contributions."""
    events = []
    for entry in base["decisions"]:
        decision = entry["decision"]
        if decision["action"] != "capital_asset":
            continue
        events.append({
            "source_kind": "SCENARIO_CAPITAL_DECISION",
            "decision_id": decision["decision_id"],
            "event_date": decision["effective_date"],
            "hypothetical_amount_ils": decision["amount"],
            "source_fingerprint": entry["dependency_fingerprint"],
            "state": "PLANNED_NOT_ADMITTED" if entry["source_state"] == "CURRENT_STRUCTURAL_ONLY"
            else "BLOCKED_SOURCE_STALE",
            "cashflow_contribution_ils": None,
            "actual_payment_ils": None,
        })
    for row in domains["severance"]["planning"]["choices"]:
        if row["choice"] != "PLANNED_WITHDRAWAL":
            continue
        events.append({
            "source_kind": "SCENARIO_SEVERANCE_CHOICE",
            "decision_id": row["source_id"],
            "event_date": row.get("planned_date"),  # Only an explicitly saved date, never a grant date.
            "hypothetical_amount_ils": row["hypothetical_planned_withdrawal_ils"],
            "source_fingerprint": row["source_fingerprint"],
            "state": ("PLANNED_NOT_ADMITTED" if row.get("planned_date")
                      and row["hypothetical_planned_withdrawal_ils"] is not None
                      else "PLANNED_DATE_MISSING" if row["hypothetical_planned_withdrawal_ils"]
                      else "BLOCKED_PROFESSIONAL_EVIDENCE"),
            "cashflow_contribution_ils": None,
            "actual_payment_ils": None,
        })
    return sorted(events, key=lambda item: (
        item["source_kind"], item["decision_id"], item["event_date"] or "",
    ))


def _planned_withdrawal_scenario(base, financial_evidence, events, *, start_month, end_month):
    """Same-date capital arithmetic and dated planning receipts, not paid cash.

    Source values are factual; scenario decisions may only decrease a separate
    hypothetical balance. Projection to a later date requires another admitted
    rate/basis and is deliberately not inferred from this arithmetic.
    """
    ledger = financial_evidence["capital"]["facts"]["source_components_consumed_once"]
    capacities = {(row["product_id"], row["component_id"]): row for row in ledger}
    rows = []
    valid_ids = set()
    for entry in base["decisions"]:
        d = entry["decision"]
        if d["action"] != "capital_asset":
            continue
        key = (d["product_id"], d["component_id"])
        source = capacities.get(key)
        eligible = (not base["blockers"] and entry["source_state"] == "CURRENT_STRUCTURAL_ONLY"
                    and source is not None and source["capacity_state"] == "WITHIN_SOURCE_CAPACITY")
        rows.append({
            "client_id": base["identity"]["client_id"],
            "scenario_id": base["identity"]["scenario_id"],
            "scenario_version": base["identity"]["scenario_version"],
            "decision_id": d["decision_id"],
            "product_id": d["product_id"], "component_id": d["component_id"],
            "event_date": d["effective_date"],
            "source_balance_at_reference_ils": source["capacity_ils"] if eligible else None,
            "planned_withdrawal_ils": d["amount"] if eligible else None,
            "source_balance_after_all_scenario_allocations_ils": (
                source["unallocated_source_capacity_ils"] if eligible else None
            ),
            "balance_date_basis": "SOURCE_REFERENCE_ONLY_NOT_PROJECTED_TO_EVENT_DATE",
            "future_projected_balance_ils": None,
            "actual_payment_ils": None, "withdrawal_authorized": False,
            "state": "HYPOTHETICAL_AT_SOURCE_REFERENCE" if eligible else "BLOCKED_SOURCE_OR_CAPACITY",
            "dependency_fingerprint": entry["dependency_fingerprint"],
        })
        if eligible:
            valid_ids.add(d["decision_id"])
    dated = []
    for event in events:
        date = event["event_date"]
        if (event["source_kind"] != "SCENARIO_CAPITAL_DECISION"
                or event["decision_id"] not in valid_ids or not isinstance(date, str)):
            continue
        if start_month is not None and not (start_month <= date[:7] <= end_month):
            continue
        dated.append({
            "month": date[:7], "event_date": date,
            "decision_id": event["decision_id"],
            "planned_receipt_ils": event["hypothetical_amount_ils"],
            "receipt_kind": "PLANNED_NOT_PAID_OR_AUTHORIZED",
            "dependency_fingerprint": event["source_fingerprint"],
        })
    result = {
        "contract": "UNIFIED_SCENARIO_HYPOTHETICAL_WITHDRAWALS_V1",
        **{key: base["identity"][key] for key in
           ("client_id", "scenario_id", "scenario_version")},
        "manifest_fingerprint": base["manifest_fingerprint"],
        "capital_at_source_reference": rows,
        "dated_planning_receipts": sorted(dated, key=lambda row: (row["event_date"], row["decision_id"])),
        "realized_cashflow_contribution_ils": None,
        "tax_and_net_ils": None,
        "execution_allowed": False,
    }
    result["fingerprint"] = _fingerprint(result)
    return result


def _planning_cashflow_overlay(cashflow_domain, withdrawal):
    """Combine distinct planning receipts with the validated Stage 6 gross.

    This is a planning inflow illustration; no statement of actual payment,
    disposable net cash, or an additional pension income stream is made.
    """
    if cashflow_domain["state"] != "NONBINDING_GROSS":
        return {"state": "BLOCKED", "rows": [], "blockers": ["GROSS_CASHFLOW_NOT_ADMITTED"]}
    events_by_month = {}
    seen = set()
    for event in withdrawal["dated_planning_receipts"]:
        if event["decision_id"] in seen:
            return {"state": "BLOCKED", "rows": [], "blockers": ["PLANNED_RECEIPT_DUPLICATE"]}
        seen.add(event["decision_id"])
        month = event["month"]
        events_by_month[month] = events_by_month.get(month, Decimal("0")) + Decimal(event["planned_receipt_ils"])
    rows = []
    for row in cashflow_domain["result"]["monthly_rows"]:
        month = row["month"]
        gross = Decimal(row["gross_income_total_ils"])
        planned = events_by_month.get(month, Decimal("0"))
        rows.append({
            "month": month,
            "existing_gross_income_ils": format(gross, ".2f"),
            "hypothetical_capital_receipts_ils": format(planned, ".2f"),
            "total_hypothetical_gross_inflow_ils": format(gross + planned, ".2f"),
            "actual_capital_receipts_ils": None,
            "personal_net_ils": None,
        })
    return {"state": "NONBINDING_PLANNING_INFLOW", "rows": rows,
            "blockers": [], "scenario_version": withdrawal["scenario_version"],
            "gross_cashflow_fingerprint": cashflow_domain["result_fingerprint"],
            "withdrawal_fingerprint": withdrawal["fingerprint"]}


def _assemble_bound(db, pair, client_id, scenario_id, *, start_month, end_month,
                    include_fixation_simulation=True):
    base = _assemble(db, pair, client_id, scenario_id)
    if (base["schema_version"] != BASE_CONTRACT or
            base["identity"]["client_id"] != client_id or
            base["identity"]["scenario_id"] != scenario_id):
        raise ScenarioSnapshotError("UNIFIED_ENGINE_BASE_IDENTITY_INVALID")
    domains = {}
    for name in FINANCIAL_DOMAINS:
        if name in INERT_DOMAINS:
            domains[name] = _bound_domain(
                state="BLOCKED", blockers=[INERT_DOMAINS[name]],
            )
    # Scenario-scoped factual sources may be shown independently of payment,
    # withdrawal, tax, and government approval. They never create a positive
    # financial domain result or gain permission to execute source conversions.
    financial_evidence = collect_scenario_financial_evidence(db, base)
    domains["capital"] = build_scenario_capital_projection(
        db, base, financial_evidence,
    )
    domains["severance"] = _severance_planning_domain(
        base, financial_evidence["severance"],
    )
    domains["pension_gross"] = _pension(db, pair, base)
    readiness = build_fixation_readiness(db, base, financial_evidence, domains)
    # Readiness is a non-authoritative explanation, never a tax result.
    domains["fixation_tax"]["readiness"] = readiness
    domains["fixation_tax"]["professional_review"] = project_approval(
        db, client_id, scenario_id, readiness,
    )
    domains["fixation_tax"]["producer_contract"] = FIXATION_READINESS_CONTRACT
    domains["fixation_tax"]["blockers"] = sorted(set(
        domains["fixation_tax"]["blockers"] + readiness["blockers"]
    ))
    if include_fixation_simulation:
        simulation = _fixation_simulation(db, base, readiness)
        if simulation["state"] == "NONBINDING_TAX_SIMULATION":
            domains["fixation_tax"].update({
                "state": simulation["state"],
                "result": simulation["result"],
                "result_fingerprint": simulation["result_fingerprint"],
                "producer_contract": simulation["producer_contract"],
                "blockers": [],
            })
        else:
            domains["fixation_tax"]["blockers"] = sorted(set(
                domains["fixation_tax"]["blockers"] + simulation["blockers"]
            ))
    if (start_month is None and end_month is None):
        domains["monthly_cashflow"] = _bound_domain(
            state="NOT_REQUESTED", blockers=["CASHFLOW_HORIZON_NOT_SUPPLIED"],
            producer=CASHFLOW_CONTRACT,
        )
    elif isinstance(start_month, str) and isinstance(end_month, str):
        domains["monthly_cashflow"] = _cashflow(
            db, pair, base, start_month, end_month,
        )
    else:
        raise ValueError("UNIFIED_CASHFLOW_HORIZON_INVALID")
    planned_events = _planned_cashflow_events(base, domains)
    withdrawals = _planned_withdrawal_scenario(
        base, financial_evidence, planned_events,
        start_month=start_month, end_month=end_month,
    )
    payload = {
        "schema_version": CONTRACT,
        "base": base,
        "identity": deepcopy(base["identity"]),
        "domain_results": {k: domains[k] for k in FINANCIAL_DOMAINS},
        "financial_evidence": financial_evidence,
        "planning_cashflow_events": planned_events,
        "hypothetical_withdrawal_simulation": withdrawals,
        "planning_cashflow_overlay": _planning_cashflow_overlay(domains["monthly_cashflow"], withdrawals),
        "net_income": _bound_domain(
            state="BLOCKED", blockers=["NET_TAX_EXECUTION_NOT_AUTHORIZED"],
        ),
        "execution_allowed": False,
        "professional_authority": False,
    }
    payload["result_fingerprint"] = _fingerprint(payload)
    return payload


def build_unified_scenario_engine_bindings(
    factory, *, client_id: int, scenario_id: str,
    start_month: str | None = None, end_month: str | None = None,
) -> dict:
    """One real PostgreSQL read-only snapshot; no archived engine invocation."""
    if (start_month is None) != (end_month is None):
        raise ValueError("UNIFIED_CASHFLOW_HORIZON_INVALID")
    if start_month is not None:
        from app.services.scenario_stage6_monthly_cashflow_service import _months
        _months(start_month, end_month)
    return build_manifest_candidate_snapshot(
        factory, client_id=client_id, scenario_id=scenario_id,
        _snapshot_extension=lambda db, pair: _assemble_bound(
            db, pair, client_id, scenario_id,
            start_month=start_month, end_month=end_month,
        ),
    )
