"""Read-only presentation of current saved pensions and an existing fixation result."""
from datetime import date
import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_EVEN, ROUND_HALF_UP

from app.services.professional_source_snapshot_service import _snapshot
from app.services.pension_product_service import PensionProductError
from app.services.planning_input_service import derive

KINDS = {"conversion", "manual"}


def _nonnegative(value):
    try:
        number = Decimal(str(value))
        return number if number.is_finite() and number >= 0 else None
    except (InvalidOperation, ValueError):
        return None


def _amount(authority, kind):
    if kind == "manual" and authority.get("authority_kind") == "entered_monthly_amount":
        value = _nonnegative(authority.get("amount"))
    elif authority.get("authority_kind") == {
        "conversion": "persisted_conversion_ratio", "manual": "manual_balance_ratio",
    }[kind]:
        numerator = _nonnegative(authority.get("numerator"))
        denominator = _nonnegative(authority.get("denominator"))
        value = numerator / denominator if numerator is not None and denominator else None
    else:
        value = None
    # Match the canonical conversion ledger's display precision. No indexation,
    # time adjustment, gross aggregate, or use of an estimated coefficient here.
    try:
        return format(value.quantize(Decimal(".01"), rounding=ROUND_HALF_EVEN), "f") if value else None
    except InvalidOperation:
        return None


def saved_pension_summary(db, client_id):
    """Called inside the M12 request's PostgreSQL read-only snapshot."""
    try:
        stored = _snapshot(db, client_id, as_of=date.today())
    except PensionProductError:
        return {"source_state": "UNAVAILABLE", "saved_pensions": [], "simulation": None}, frozenset()
    rows = []
    displayed_source_ids = set()
    for source in stored["pension_sources"]:
        kind = source["kind"]
        if kind not in KINDS or source["lifecycle_status"] != "current":
            continue
        amount = _amount(source["amount_authority"], kind)
        if amount is not None:
            displayed_source_ids.add(source["source_id"])
        rows.append({
            "origin": kind,
            "payer_name": source.get("payer_name"),
            "monthly_amount_ils": amount,
            "start_date": source.get("pension_start_date"),
        })
    summary = {"source_state": "AVAILABLE", "saved_pensions": rows, "simulation": None}
    if not displayed_source_ids:
        return summary, frozenset()
    try:
        planning = derive(db, client_id)
    except PensionProductError:
        # If exact identity is unavailable, nothing is removed from the facts.
        return summary, frozenset()
    aliases = frozenset(
        row["source_id"] for row in planning["excluded_sources"]
        if row.get("inclusion_state") == "excluded"
        and row.get("reason") == "same_canonical_pension"
        and row.get("canonical_source_id") in displayed_source_ids
    )
    return summary, aliases


def fixation_display(domain, identity, manifest_fingerprint):
    """Present a successful result already bound to this exact preferred scenario."""
    if domain.get("state") != "NONBINDING_TAX_SIMULATION":
        return None
    result = domain.get("result")
    if (not isinstance(manifest_fingerprint, str) or not re.fullmatch(r"[0-9a-f]{64}", manifest_fingerprint)
            or not isinstance(result, dict)
            or result.get("result_kind") != "SIMULATION_NOT_TAX_AUTHORITY_APPROVAL"
            or result.get("manifest_fingerprint") != manifest_fingerprint
            or any(result.get(key) != identity.get(key) for key in
                   ("client_id", "scenario_id", "scenario_version"))):
        return None
    native = result.get("fixation_result")
    if not isinstance(native, dict) or native.get("status") != "success":
        return None
    cap = _nonnegative(native.get("monthly_cap"))
    exempt = _nonnegative(native.get("monthly_exempt_pension"))
    capital = _nonnegative(native.get("remaining_exempt_capital"))
    if not cap or exempt is None or capital is None or exempt > cap:
        return None
    # The canonical fractional rate has already lost precision. Derive the
    # display ratio from its monetary outputs; never overwrite those outputs.
    percent = (exempt * 100 / cap).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)
    rate = format(percent, "f").rstrip("0").rstrip(".")
    return {
        "monthly_exemption_ceiling_ils": format(exempt, "f"),
        "remaining_exempt_capital_ils": format(capital, "f"),
        "exemption_rate_percent": rate,
    }
