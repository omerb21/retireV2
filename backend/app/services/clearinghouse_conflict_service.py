"""Persist clearinghouse identity-field disagreements without changing schema.

A single stable MissingDataItem per client/field stores all source observations.
Only explicit planner verification resolves a conflict. Product intake itself
never votes, silently resolves, or overwrites verified facts.
"""
from __future__ import annotations

import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.missing_data_item import MissingDataItem
from app.models.pension_product import PensionProduct, PensionProductSourceLink
from app.services.pension_product_import_service import _personal_comparison_value

FIELDS = {
    "birth_date": "תאריך לידה",
    "gender": "מין",
    "mobile": "מספר נייד",
    "phone": "מספר טלפון",
    "email": "דואר אלקטרוני",
    "marital_status_code": "מצב משפחתי",
    "city": "יישוב",
    "street": "רחוב",
    "house_number": "מספר בית",
    "zip_code": "מיקוד",
}
PREFIX = "CHC-"


def _id(client_id: int, field: str) -> str:
    return f"{PREFIX}{client_id}-{field}"


def _read(row: MissingDataItem | None) -> dict[str, set[str]]:
    if row is None or not row.notes:
        return {}
    try:
        data = json.loads(row.notes)
        if not isinstance(data, dict):
            return {}
        return {
            value: set(files) for value, files in data.items()
            if isinstance(value, str) and isinstance(files, list)
            and all(isinstance(name, str) for name in files)
        }
    except (ValueError, TypeError):
        return {}


def store_source_conflicts(db: Session, client_id: int, identity: dict) -> None:
    """Upsert durable field evidence, preserving existing open or verified state."""
    for field, label in FIELDS.items():
        incoming = identity.get("source_evidence", {}).get(field, [])
        if not incoming:
            continue
        row = db.scalar(select(MissingDataItem).where(
            MissingDataItem.missing_data_item_id == _id(client_id, field),
            MissingDataItem.client_id == client_id,
        ).with_for_update())
        combined = _read(row)
        for item in incoming:
            combined.setdefault(item["value"], set()).update(item["files"])
        real_values = {_personal_comparison_value(field, value) for value in combined}
        if row is None and len(real_values) < 2:
            continue
        encoded = json.dumps(
            {value: sorted(sources) for value, sources in sorted(combined.items())},
            ensure_ascii=False, sort_keys=True,
        )
        if row is None:
            db.add(MissingDataItem(
                missing_data_item_id=_id(client_id, field),
                client_id=client_id,
                missing_item_type="clearinghouse_conflict",
                missing_item_label=f"סתירה במסלקה: {label}",
                missing_status="open",
                notes=encoded,
                planning_domain="client_identity",
                related_record_type="clearinghouse_field",
                advisory_status="open",
            ))
        else:
            row.notes = encoded
            # Resolve only legacy format-only false alarms. A professional
            # verification must never be overwritten or reopened by intake.
            if row.missing_status == "open" and len(real_values) < 2:
                row.missing_status = "resolved"
                row.advisory_status = "resolved"


def list_source_conflicts(db: Session, client_id: int) -> list[dict]:
    rows = db.scalars(select(MissingDataItem).where(
        MissingDataItem.client_id == client_id,
        MissingDataItem.missing_item_type == "clearinghouse_conflict",
    )).all()
    # Only the already imported canonical product is a trusted provider label.
    # Never guess the institution from a filename or an identifier.
    known_sources = db.execute(
        select(PensionProductSourceLink.filename, PensionProduct.provider_name)
        .join(PensionProduct, PensionProduct.product_id == PensionProductSourceLink.product_id)
        .where(PensionProductSourceLink.client_id == client_id,
               PensionProduct.client_id == client_id)
    ).all()
    institutions: dict[str, set[str]] = {}
    for filename, provider in known_sources:
        if provider:
            institutions.setdefault(filename, set()).add(provider)
    result = []
    for row in rows:
        field = row.missing_data_item_id.removeprefix(f"{PREFIX}{client_id}-")
        if field not in FIELDS:
            continue
        sources = _read(row)
        result.append({
            "field_id": field, "label": FIELDS[field],
            "status": row.missing_status,
            "reported": [
                {"value": value, "files": sorted(files),
                 "providers": sorted({name for filename in files
                                      for name in institutions.get(filename, set())})}
                for value, files in sorted(sources.items())
            ],
        })
    return sorted(result, key=lambda item: item["field_id"])


def confirm_source_conflict(db: Session, client_id: int, field: str) -> MissingDataItem | None:
    if field not in FIELDS:
        return None
    row = db.scalar(select(MissingDataItem).where(
        MissingDataItem.client_id == client_id,
        MissingDataItem.missing_data_item_id == _id(client_id, field),
    ).with_for_update())
    if row is not None:
        row.missing_status = "resolved"
        row.advisory_status = "resolved"
    return row
