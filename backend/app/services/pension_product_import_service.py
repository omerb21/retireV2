"""Recognized XML source mapping, without inferred or generic balances.

Mapping authority: immutable FIRST_RECOVERY_PKG_001 definition, section 11.
The accepted real-XML correction authorizes only the explicit V1 role fallback,
not unrelated V1 heuristics.
"""
from __future__ import annotations

import hashlib
import json
from time import perf_counter
from datetime import date, datetime
from decimal import Decimal
from uuid import uuid4
from xml.etree import ElementTree as ET

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models.pension_product import COMPONENT_CODES, PensionProduct, PensionProductComponent, PensionProductSourceLink
from app.schemas.pension_product import ProductMetadata, ProductUpdate, exact_money
from app.services.pension_product_service import PensionProductError, _record_product_audit, _update_locked, audit, component_balances, import_product_responses, lock_client


ROLE_CODES = {"2": "עובד", "8": "עובד", "3": "מעביד", "9": "מעביד"}
PERIOD_CODES = {"1": "עד_2000", "2": "אחרי_2000", "7": "אחרי_2008_לא_משלמת", "9": "אחרי_2008_לא_משלמת", "13": "אחרי_2008_לא_משלמת"}
EMPLOYEE_SUG_CODES = {"2", "4", "8", "10"}
EMPLOYER_SUG_CODES = {"3", "7", "9", "11"}
SEVERANCE_TAGS = {
    "ERECH-PIDION-PITZUIM-MAASIK-NOCHECHI": COMPONENT_CODES[0],
    "YITRAT-PITZUIM-MAASIK-NOCHECHI": COMPONENT_CODES[0],
    "ERECH-PIDION-PITZUIM-LEKITZBA-MAAVIDIM-KODMIM": COMPONENT_CODES[1],
    "TZVIRAT-PITZUIM-PTURIM-MAAVIDIM-KODMIM": COMPONENT_CODES[2],
    "YITRAT-PITZUIM-LELO-HITCHASHBENOT": COMPONENT_CODES[2],
    "TZVIRAT-PITZUIM-MAAVIDIM-KODMIM-BERETZEF-ZECHUYOT": COMPONENT_CODES[3],
    "TZVIRAT-PITZUIM-MAAVIDIM-KODMIM-BERETZEF-KITZBA": COMPONENT_CODES[4],
}
ACCOUNT_TAGS = {"HeshbonOPolisa", "Heshbon", "Account", "Policy", "Polisa", "PensionAccount", "PensionPolicy", "KupatGemel", "BituachMenahalim", "KerenPensia"}
PRODUCT_TYPE_LABELS = {"1": "פוליסת ביטוח חיים משולב חיסכון", "2": "פוליסת ביטוח חיים", "3": "קופת גמל", "4": "קרן פנסיה", "5": "פוליסת חיסכון טהור"}


def rewards_component(role: str, period: str) -> str | None:
    if role not in ROLE_CODES or period not in PERIOD_CODES:
        return None
    return f"תגמולי_{ROLE_CODES[role]}_{PERIOD_CODES[period]}"


def source_identity(provider_identifier: str | None, provider_name: str | None, account_reference: str, source_reference: str | None = None) -> str:
    """Prefer a provider identifier; otherwise exact normalized provider name.

    Missing provider/account identity needs an explicit stable source reference,
    not a checksum (which changes for newer statements) or a guessed identity.
    """
    provider = provider_identifier or provider_name
    if provider and account_reference:
        identity = ["provider-account", "id" if provider_identifier else "name", provider.strip(), account_reference.strip()]
    elif source_reference:
        identity = ["source", source_reference]
    else:
        raise PensionProductError("AMBIGUOUS_PRODUCT_IDENTITY", "חסר זיהוי חד־משמעי של הגוף המנהל והחשבון", 422)
    return hashlib.sha256(json.dumps(identity, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def _values(node: ET.Element, tags: set[str]) -> list[str]:
    return [child.text.strip() for child in node.iter() if child.tag in tags and child.text and child.text.strip()]


def _one(node: ET.Element, tags: set[str], diagnostics: list, field: str) -> str | None:
    values = sorted(set(_values(node, tags)))
    if len(values) > 1:
        diagnostics.append({"code": "ambiguous_field", "field": field, "values": values})
        return None
    return values[0] if values else None


def _date(value: str | None) -> date | None:
    if not value:
        return None
    for pattern in ("%Y%m%d", "%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(value, pattern).date()
        except ValueError:
            pass
    raise PensionProductError("INVALID_SOURCE_DATE", "תאריך המקור אינו תקין", 422)


def _source_fact(diagnostics, value, component, path, *, applied=True, field=None):
    amount = None if value is None else exact_money(value.replace(",", ""))
    state = ("SOURCE_ABSENT" if amount is None else "SOURCE_EXPLICIT_ZERO" if amount == 0
             else "SOURCE_PRESENT_NONZERO_MAPPED" if component or field else "SOURCE_PRESENT_NONZERO_UNMAPPED")
    diagnostics.append({"code": "source_fact", "state": state, "component": component,
                        "value": None if amount is None else format(amount, ".2f"), "path": path,
                        "field": field, "applied": applied, "unresolved": state == "SOURCE_PRESENT_NONZERO_UNMAPPED"})
    return amount


def _current_yitrot(node):
    # Exact current-balance paths only: never a descendant-wide totals scan.
    return node.findall("./PirteiTaktziv/BlockItrot/Yitrot") + node.findall("./BlockItrot/Yitrot")


def _direct_money(node, tags, diagnostics, name):
    values = {exact_money(child.text.strip().replace(",", "")) for child in node
              if child.tag in tags and child.text and child.text.strip()}
    if len(values) > 1:
        diagnostics.append({"code": "ambiguous_field", "field": name, "values": sorted(format(value, ".2f") for value in values)})
        return None
    return next(iter(values)) if values else None


def _reported_total(yitrot, tags, paths, diagnostics, name):
    amounts = [amount for current in yitrot for path in paths for row in current.findall(path)
               if (amount := _direct_money(row, tags, diagnostics, name)) is not None]
    result = sum(amounts, Decimal("0.00")) if amounts else None
    _source_fact(diagnostics, None if result is None else str(result), None,
                 "current_reported_total", field=name)
    return result


def _reported_product_totals(yitrot, diagnostics):
    """Keep savings and redemption values as separate financial source facts.

    The canonical reported_product_total prefers reported accumulated savings,
    falling back to redemption only when no savings balance was reported.
    Different field types must never be added or treated as duplicate aliases.
    Repeated contradictory values of the SAME tag in one row remain invalid.
    """
    savings = []
    redemptions = []
    for current in yitrot:
        for row_number, row in enumerate(current.findall("./PerutYitrot"), start=1):
            accumulated = _direct_money(
                row, ["TOTAL-CHISACHON-MTZBR"], diagnostics, "reported_product_total"
            )
            redemption = _direct_money(
                row, ["TOTAL-ERKEI-PIDION"], diagnostics, "reported_redemption_total"
            )
            if accumulated is not None:
                savings.append(accumulated)
            if redemption is not None:
                redemptions.append(redemption)
            # Preserve both per-row source facts even when equal. Never sum
            # these two measures together to form the account total.
            _source_fact(
                diagnostics, None if accumulated is None else str(accumulated),
                None, "PerutYitrot/TOTAL-CHISACHON-MTZBR",
                field="reported_accumulated_savings", applied=False,
            )
            _source_fact(
                diagnostics, None if redemption is None else str(redemption),
                None, "PerutYitrot/TOTAL-ERKEI-PIDION",
                field="reported_redemption_total", applied=False,
            )
            if (accumulated is not None and redemption is not None
                    and accumulated != redemption):
                diagnostics.append({
                    "code": "reported_total_row_difference",
                    "row": row_number,
                    "accumulated_savings": format(accumulated, ".2f"),
                    "redemption_value": format(redemption, ".2f"),
                })

    accumulated_total = sum(savings, Decimal("0.00")) if savings else None
    redemption_total = sum(redemptions, Decimal("0.00")) if redemptions else None
    selected = accumulated_total if accumulated_total is not None else redemption_total
    diagnostics.append({
        "code": "reported_total_sources",
        "accumulated_savings": None if accumulated_total is None else format(accumulated_total, ".2f"),
        "redemption_value": None if redemption_total is None else format(redemption_total, ".2f"),
        "selected_basis": "accumulated_savings" if accumulated_total is not None
                          else "redemption_value" if redemption_total is not None else None,
    })
    if (accumulated_total is not None and redemption_total is not None
            and accumulated_total != redemption_total):
        diagnostics.append({
            "code": "reported_total_mismatch",
            "accumulated_savings": format(accumulated_total, ".2f"),
            "redemption_value": format(redemption_total, ".2f"),
        })
    _source_fact(
        diagnostics, None if selected is None else str(selected), None,
        "current_reported_total", field="reported_product_total",
    )
    return selected


def _product_type(node, parents, diagnostics):
    direct = _one(node, {"SUG-MUTZAR"}, diagnostics, "product_type")
    current = parents.get(node)
    while current is not None and current.tag != "Mutzar":
        current = parents.get(current)
    if current is None:
        return direct
    metadata = ET.Element("product_metadata")
    for container in current.findall("./NetuneiMutzar"):
        metadata.extend(container.findall("./SUG-MUTZAR"))
    scoped = _one(metadata, {"SUG-MUTZAR"}, diagnostics, "product_type")
    if direct is not None and scoped is not None and direct != scoped:
        raise PensionProductError("AMBIGUOUS_SOURCE_FACT", "סוג המוצר במקור אינו חד־משמעי", 422)
    return scoped if scoped is not None else direct


def _historical_employers(node, parents):
    # Preserve account-local evidence; add only the nearest product's explicit
    # employer metadata, never a sibling product or a wider ancestor scan.
    names = set(_values(node, {"SHEM-MAASIK", "SHEM-MESHALEM", "SHEM-BAAL-POLISA-SHEEINO-MEVUTAH", "SHEM-BAAL-POLISA", "SHEM-MAFKID", "SHEM-BEALIM", "SHEM-HAMESHALLEM"}))
    current = parents.get(node)
    while current is not None and current.tag != "Mutzar":
        current = parents.get(current)
    if current is not None:
        for name in current.findall("./NetuneiMutzar/YeshutMaasik/SHEM-MAASIK"):
            if name.text and name.text.strip():
                names.add(name.text.strip())
    return sorted(names)


def _v1_role_fallback(yitrot, balances, diagnostics):
    # Presence includes an explicit primary zero. Fallback is per role, never
    # per missing period, and never interprets REKIV=4 or SUG-ITRA-LETKUFA.
    primary_roles = {role for role in ("עובד", "מעביד") if any(code.startswith(f"תגמולי_{role}_") for code in balances)}
    for current in yitrot:
        for row in current.findall("./PerutYitrot"):
            role_fields = ET.Element("row_role")
            role_fields.extend(row.findall("./KOD-SUG-HAFRASHA"))
            sug = _one(role_fields, {"KOD-SUG-HAFRASHA"}, diagnostics, "fallback_role")
            role = "עובד" if sug in EMPLOYEE_SUG_CODES else "מעביד" if sug in EMPLOYER_SUG_CODES else None
            component = f"תגמולי_{role}_אחרי_2000" if role else None
            amount = _direct_money(row, ["TOTAL-CHISACHON-MTZBR"], diagnostics, "fallback_amount")
            applied = role is not None and role not in primary_roles
            _source_fact(diagnostics, None if amount is None else str(amount), component,
                         "BlockItrot/Yitrot/PerutYitrot/TOTAL-CHISACHON-MTZBR", applied=applied)
            if amount is None:
                # Redemption is a reported total, never the authorized fallback
                # input. Retain its unresolved amount instead of implying zero.
                redemption = _direct_money(row, ["TOTAL-ERKEI-PIDION"], diagnostics, "reported_product_total")
                if redemption is not None:
                    _source_fact(diagnostics, str(redemption), None,
                                 "BlockItrot/Yitrot/PerutYitrot/TOTAL-ERKEI-PIDION", applied=False)
            if role is None:
                diagnostics.append({"code": "unmapped_fallback_role", "value": sug})
            elif applied and amount is not None:
                balances[component] = balances.get(component, Decimal("0.00")) + amount



def _severance_xml_evidence(root, node, parents, yitrot, product_type, diagnostics):
    """Trace the existing scans; never supply or normalize an amount for mapping.

    Indexed paths use normalized XML local names and one-based same-tag sibling
    indices. An absent field has no actual XML path, only its searched scope.
    """
    indices = {}
    paths = {root: f"/{root.tag}[1]"}

    def path(element):
        if element not in paths:
            chain = []
            current = element
            while current not in paths:
                chain.append(current)
                current = parents[current]
            for child in reversed(chain):
                parent = parents[child]
                if child not in indices:
                    counts = {}
                    for sibling in parent:
                        counts[sibling.tag] = counts.get(sibling.tag, 0) + 1
                        indices[sibling] = counts[sibling.tag]
                paths[child] = f"{paths[parent]}/{child.tag}[{indices[child]}]"
        return paths[element]

    # Only an explicit, unique file-header assertion; no inference from tag
    # names, namespace, a workbook version, or the installed parser.
    versions = root.findall("./KoteretKovetz/MISPAR-GIRSAT-XML")
    version = None
    version_path = None
    if len(versions) == 1 and (versions[0].text or "").strip():
        version = versions[0].text.strip()
        version_path = path(versions[0])

    def fact(element, tag, component, metric, scope, selector, *, contributes=False):
        raw_value = element.text if element is not None else None
        if element is None:
            presence = "missing"
        elif not (raw_value or "").strip():
            presence = "empty"
        else:
            # Some informational fields were never parsed as money before.
            # Diagnostic classification must not introduce a validation failure.
            try:
                zero = Decimal(raw_value.strip().replace(",", "")) == 0
            except (ValueError, ArithmeticError):
                zero = False
            presence = "explicit_zero" if zero else "value"
        entry = {
            "code": "source_xml_fact",
            "tag": tag,
            "path": path(element) if element is not None else None,
            "scope_path": path(scope),
            "selector": selector,
            "source_value": raw_value,
            "presence": presence,
            "product_type": product_type,
            "component": component,
            "metric_kind": metric,
            "interface_version": version,
            "interface_version_path": version_path,
            "contributes_to_component": contributes,
        }
        diagnostics.append(entry)
        return entry

    contributors = {}
    # Trace exactly the descendant scan used by SEVERANCE_TAGS, including
    # repeated tags in different branches. Do not infer overlap from equality.
    for tag, component in SEVERANCE_TAGS.items():
        occurrences = list(node.iter(tag))
        metric = "redemption_value" if tag.startswith("ERECH-PIDION-") else (
            "accumulated_severance" if tag.startswith("TZVIRAT-") else "severance_balance"
        )
        for element in occurrences or [None]:
            contributes = element is not None and bool((element.text or "").strip())
            entry = fact(element, tag, component, metric, node, f".//{tag}", contributes=contributes)
            if contributes:
                contributors.setdefault(component, []).append(entry["path"])

    # Known informational severance fields remain unmapped. No subset rule is
    # inferred, even when the value equals a mapped amount.
    for tag in (
        "ERECH-PIDION-MARKIV-PITZUIM-LEMAS-NOCHECHI",
        "ERECH-PIDION-PITZUIM-MAAVIDIM-KODMIM-RETZEF-ZEHUYUT",
        "ERECH-PIDION-PITZUIM-LEHON-MAAVIDIM-KODMIM",
        "TZVIRAT-PITZUIM-31-12-1999-LEKITZBA",
    ):
        for element in node.iter(tag):
            fact(element, tag, None, "unmapped_severance_measure", node, f".//{tag}")

    # These are the exact two selectors used by reported_severance_total.
    total_paths = {"direct": [], "nesilut": []}
    if not yitrot:
        for prefix in ("./PirteiTaktziv/BlockItrot/Yitrot", "./BlockItrot/Yitrot"):
            for suffix in ("/YITRAT-PITZUIM", "/NesilutTag/YITRAT-PITZUIM"):
                fact(None, "YITRAT-PITZUIM", None, "reported_severance_total", node, prefix + suffix)
            for tag, metric in (
                ("TOTAL-CHISACHON-MTZBR", "reported_accumulated_savings"),
                ("TOTAL-ERKEI-PIDION", "reported_redemption_value"),
            ):
                fact(None, tag, None, metric, node, prefix + "/PerutYitrot/" + tag)
    for current in yitrot:
        scopes = [("direct", current), *(
            ("nesilut", row) for row in current.findall("./NesilutTag")
        )]
        if len(scopes) == 1:
            fact(None, "YITRAT-PITZUIM", None, "reported_severance_total",
                 current, "./NesilutTag/YITRAT-PITZUIM")
        for family, scope in scopes:
            selector = "./YITRAT-PITZUIM"
            occurrences = scope.findall(selector)
            if len(occurrences) > 1:
                diagnostics.append({
                    "code": "severance_source_ambiguity",
                    "reason": "repeated_reported_severance_same_parent",
                    "component": None,
                    "paths": [path(element) for element in occurrences],
                    "unresolved": True,
                })
            for element in occurrences or [None]:
                entry = fact(element, "YITRAT-PITZUIM", None, "reported_severance_total", scope, selector)
                if element is not None:
                    total_paths[family].append(entry["path"])
        # Existing C-03A selection and aggregation are untouched; record the
        # individual source occurrences for the reported account total only.
        for row in current.findall("./PerutYitrot") or [None]:
            for tag, metric in (
                ("TOTAL-CHISACHON-MTZBR", "reported_accumulated_savings"),
                ("TOTAL-ERKEI-PIDION", "reported_redemption_value"),
            ):
                if row is None:
                    fact(None, tag, None, metric, current, f"./PerutYitrot/{tag}")
                else:
                    for element in row.findall(f"./{tag}") or [None]:
                        fact(element, tag, None, metric, row, f"./{tag}")

    for component, occurrence_paths in contributors.items():
        if len(occurrence_paths) > 1:
            diagnostics.append({
                "code": "severance_source_ambiguity",
                "reason": "multiple_component_contributors",
                "component": component,
                "paths": occurrence_paths,
                "unresolved": True,
            })
    if all(total_paths.values()):
        diagnostics.append({
            "code": "severance_source_ambiguity",
            "reason": "multiple_reported_severance_paths",
            "component": None,
            "paths": total_paths["direct"] + total_paths["nesilut"],
            "unresolved": True,
        })


def _parse_source(raw: bytes) -> list[dict]:
    if not raw or len(raw) > 26_214_400:
        raise PensionProductError("INVALID_SOURCE_SIZE", "גודל קובץ המקור אינו תקין", 422)
    try:
        content = raw.decode("utf-8-sig")
        if "<!DOCTYPE" in content.upper() or "<!ENTITY" in content.upper():
            raise ValueError("DTD and entities are not permitted")
        root = ET.fromstring(content)
    except (UnicodeError, ET.ParseError, ValueError) as exc:
        raise PensionProductError("INVALID_SOURCE_XML", "נדרש קובץ מקור XML תקין בקידוד UTF-8", 422) from exc
    # Namespace prefixes do not change the recognized professional field names.
    for node in root.iter():
        node.tag = node.tag.rsplit("}", 1)[-1]
    parents = {child: parent for parent in root.iter() for child in parent}
    nodes = [node for node in root.iter() if node.tag in ACCOUNT_TAGS]
    # Nested account candidates are ambiguous instead of being imported twice.
    if any(any(child in nodes for child in list(node.iter())[1:]) for node in nodes):
        raise PensionProductError("AMBIGUOUS_ACCOUNT_STRUCTURE", "מבנה החשבונות בקובץ אינו חד־משמעי", 422)
    if not nodes:
        raise PensionProductError("NO_SOURCE_ACCOUNTS", "לא נמצאו חשבונות בקובץ", 422)
    results = []
    for node in nodes:
        diagnostics: list[dict] = []
        def field(tags, name):
            return _one(node, set(tags), diagnostics, name)
        def provider_field(tags, name):
            current = node
            while current is not None:
                # Ancestors: only their direct metadata, never another account.
                container = current if current is node else ET.Element("metadata")
                if current is not node:
                    container.extend(child for child in current if child.tag in tags)
                value = _one(container, set(tags), diagnostics, name)
                if value is not None:
                    return value
                if any(item.get("field") == name for item in diagnostics):
                    return None
                current = parents.get(current)
            return None
        provider_name = provider_field(["SHEM-YATZRAN", "SHEM-METAFEL", "SHEM_HA_MOSAD", "Provider", "Company"], "provider_name")
        provider_id = provider_field(["KOD-MEZAHE-YATZRAN", "KOD-YATZRAN", "MEZAHE-YATZRAN"], "provider_identifier")
        account = field(["MISPAR-POLISA-O-HESHBON", "MISPAR-HESHBON", "MISPAR-POLISA"], "account_reference")
        identity = source_identity(provider_id, provider_name, account or "")
        # Sparse facts: absence is not an explicitly reported zero.
        balances: dict[str, Decimal] = {}
        for layer in node.iter("PerutYitraLeTkufa"):
            layer_diagnostics_start = len(diagnostics)
            role = _one(layer, {"REKIV-ITRA-LETKUFA"}, diagnostics, "role")
            period = _one(layer, {"KOD-TECHULAT-SHICHVA"}, diagnostics, "period")
            amount = _one(layer, {"SACH-ITRA-LESHICHVA-BESHACH"}, diagnostics, "layer_amount")
            code = rewards_component(role or "", period or "")
            if code is not None and any(item.get("field") == "layer_amount" and item.get("code") == "ambiguous_field" for item in diagnostics[layer_diagnostics_start:]):
                raise PensionProductError("AMBIGUOUS_SOURCE_FACT", "סכום רכיב המקור אינו חד־משמעי", 422)
            if code is None or amount is None:
                diagnostics.append({"code": "unmapped_layer", "role": role, "period": period, "value": amount})
            else:
                balances[code] = balances.get(code, Decimal("0.00")) + exact_money(amount.replace(",", ""))
            for fact in _values(layer, {"SACH-ITRA-LESHICHVA-BESHACH"}) or [None]:
                _source_fact(diagnostics, fact, code, "PerutYitraLeTkufa/SACH-ITRA-LESHICHVA-BESHACH")
        yitrot = _current_yitrot(node)
        _v1_role_fallback(yitrot, balances, diagnostics)
        for tag, code in SEVERANCE_TAGS.items():
            for amount in _values(node, {tag}):
                balances[code] = balances.get(code, Decimal("0.00")) + exact_money(amount.replace(",", ""))
                _source_fact(diagnostics, amount, code, tag)
        for component in COMPONENT_CODES:
            value = balances.get(component)
            nonzero = any(item.get("component") == component and item.get("applied") and item.get("state") == "SOURCE_PRESENT_NONZERO_MAPPED" for item in diagnostics)
            state = "SOURCE_ABSENT" if value is None else "SOURCE_PRESENT_NONZERO_MAPPED" if nonzero else "SOURCE_EXPLICIT_ZERO"
            diagnostics.append({"code": "component_source_state", "component": component, "state": state,
                                "value": None if value is None else format(value, ".2f")})
        product_type = _product_type(node, parents, diagnostics)
        if product_type and product_type not in PRODUCT_TYPE_LABELS:
            diagnostics.append({"code": "unmapped_product_type", "value": product_type})
        metadata = dict(
            product_name=field(["SHEM-TOCHNIT", "TOCHNIT", "SHEM_TOCHNIT"], "product_name"),
            product_type=product_type,
            provider_name=provider_name, provider_identifier=provider_id, account_reference=account,
            start_date=_date(field(["TAARICH-TCHILAT-HAFRASHA", "TAARICH-TCHILA", "TAARICH-HITZTARFUT-RISHON", "TAARICH-HITZTARFUT"], "start_date")),
            statement_date=_date(field(["TAARICH-NECHONUT-YITROT", "TAARICH-YITROT", "TAARICH-NECHONUT"], "statement_date")),
            historical_employers=_historical_employers(node, parents),
            reported_product_total=_reported_product_totals(yitrot, diagnostics),
            reported_rewards_total=_reported_total(yitrot, ["YITRAT-KASPEY-TAGMULIM"], ["./NesilutTag"], diagnostics, "reported_rewards_total"),
            reported_severance_total=_reported_total(yitrot, ["YITRAT-PITZUIM"], [".", "./NesilutTag"], diagnostics, "reported_severance_total"),
        )
        if any(item.get("code") == "ambiguous_field" and item.get("field") in metadata for item in diagnostics):
            raise PensionProductError("AMBIGUOUS_SOURCE_FACT", "פרטי המקור אינם חד־משמעיים", 422)
        # Raw source is retained in full; enumerate non-authoritative fields too.
        diagnostics.append({"code": "source_fields", "fields": [{"tag": child.tag, "value": child.text.strip()} for child in node.iter() if not len(child) and child.text and child.text.strip()]})
        _severance_xml_evidence(root, node, parents, yitrot, product_type, diagnostics)
        results.append({"identity": identity, "metadata": metadata, "components": {code: exact_money(value) for code, value in balances.items()}, "diagnostics": diagnostics})
    if len({item["identity"] for item in results}) != len(results):
        raise PensionProductError("DUPLICATE_SOURCE_ACCOUNT", "הקובץ מכיל סמכויות מתחרות לאותו חשבון", 422)
    return results


def _personal_comparison_value(field: str, value: str) -> str:
    """Normalize for comparison only. Source evidence remains untouched."""
    if field in {"mobile", "phone"}:
        # Hyphens, spaces and parentheses are formatting, never identity.
        return "".join(char for char in value if char.isascii() and char.isdigit())
    if field == "email":
        return value.casefold()
    if field in {"marital_status_code", "zip_code", "house_number"}:
        return str(int(value)) if value.isascii() and value.isdigit() else value
    return value


def extract_client_identity(files: list[tuple[str, bytes]]) -> dict:
    """Read the explicitly scoped clearinghouse customer, not an account holder guess.

    Customer blocks may be in the statement header or in the direct
    Mutzar/NetuneiMutzar metadata of the statement. Repeated identical
    customer blocks represent one identity; conflicting blocks fail closed.
    """
    if not files:
        raise PensionProductError("EMPTY_SOURCE_BATCH", "לא נבחרו קובצי מקור", 422)
    identities = []
    for filename, raw in files:
        if not raw or len(raw) > 26_214_400:
            raise PensionProductError("INVALID_SOURCE_SIZE", "גודל קובץ המקור אינו תקין", 422)
        if b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
            raise PensionProductError("UNSAFE_IDENTITY_XML", "הקובץ מכיל הגדרות XML שאינן נתמכות", 422)
        try:
            root = ET.fromstring(raw.decode("utf-8-sig"))
        except (UnicodeError, ET.ParseError) as error:
            raise PensionProductError("INVALID_IDENTITY_XML", "מבנה XML אינו תקין", 422) from error
        for node in root.iter():
            node.tag = node.tag.rsplit("}", 1)[-1]
        parents = {child: parent for parent in root.iter() for child in parent}

        def customer_scope(node):
            direct = parents.get(node)
            # The real clearinghouse metadata is directly beneath
            # Mimshak/.../Mutzar/NetuneiMutzar/YeshutLakoach.
            if (direct is not None and direct.tag == "NetuneiMutzar"
                    and parents.get(direct) is not None
                    and parents[direct].tag == "Mutzar"):
                return True
            # Also retain the validated header-level customer form, never
            # any account, employer, beneficiary or insured-party descendant.
            current = node
            while current in parents:
                current = parents[current]
                if current.tag in ACCOUNT_TAGS or current.tag in {
                    "Mutzar", "YeshutMaasik", "Mutav", "Mavotach",
                    "YeshutMutav", "YeshutMevutach",
                }:
                    return False
            return True

        people = [node for node in root.iter()
                  if node.tag in {"YeshutLakoach", "YeshutLakoachMeidaBsisi"}
                  and customer_scope(node)]
        if not people:
            raise PensionProductError("CLIENT_IDENTITY_NOT_UNIQUE",
                                      "לא נמצאה ישות לקוח יחידה ומזוהה בקובץ. יש לפתוח תיק ידנית.", 422)

        def person_identity(person):
            def one(*tags):
                # Preserve exact text (especially leading zeroes in ID).
                values = {n.text.strip() for n in person
                          if n.tag in tags and n.text and n.text.strip()}
                if len(values) > 1:
                    raise PensionProductError("AMBIGUOUS_CLIENT_IDENTITY",
                                              "נתוני הזהות בקובץ אינם חד-משמעיים", 422)
                return next(iter(values), None)
            id_number = one("MISPAR-ZIHUY-LAKOACH", "MISPAR-MEZAHE-LAKOACH",
                            "MISPAR-ZEHUT", "MISPAR-ZIHUY")
            first = one("SHEM-PRATI", "SHEM-PRATI-LAKOACH")
            last = one("SHEM-MISHPACHA", "SHEM-MISHPACHA-LAKOACH")
            dob = one("TAARICH-LEIDA", "TAARICH-LEYDA", "TAARICH-LEIDA-LAKOACH")
            if (not id_number or not id_number.isascii() or not id_number.isdigit()
                    or not (8 <= len(id_number) <= 16) or not first or not last):
                raise PensionProductError("CLIENT_IDENTITY_INCOMPLETE",
                                          "לא קיימים פרטי זיהוי מלאים ואמינים לפתיחת תיק מהקובץ", 422)
            # Production clearinghouse exports may left-pad the same 9-digit
            # Israeli ID to 16 characters. Keep the meaningful nine digits,
            # INCLUDING their own leading zeros. Never strip all zeros.
            if len(id_number) > 9:
                if any(char != "0" for char in id_number[:-9]):
                    raise PensionProductError("CLIENT_IDENTITY_INCOMPLETE",
                                              "מספר הזיהוי אינו בפורמט נתמך", 422)
                id_number = id_number[-9:]
            else:
                id_number = id_number.zfill(9)
            birth_date = _date(dob) if dob else None
            if birth_date is not None and birth_date > date.today():
                raise PensionProductError("CLIENT_BIRTH_DATE_INVALID", "תאריך לידה מאוחר מהיום", 422)
            gender_code = one("MIN")
            gender = {"1": "male", "2": "female"}.get(gender_code)
            return {
                "id_number": id_number, "full_name": first + " " + last,
                "birth_date": birth_date,
                "gender": gender,
                "mobile": one("MISPAR-CELLULARI"),
                "phone": one("MISPAR-TELEPHONE-KAVI"),
                "email": one("E-MAIL"),
                "marital_status_code": one("MATZAV-MISHPACHTI"),
                "city": one("SHEM-YISHUV"),
                "street": one("SHEM-RECHOV"),
                "house_number": one("MISPAR-BAIT"),
                "zip_code": one("MIKUD"),
            }

        file_identities = [person_identity(node) for node in people]
        if any((item["id_number"], item["full_name"]) !=
               (file_identities[0]["id_number"], file_identities[0]["full_name"])
               for item in file_identities[1:]):
            raise PensionProductError("CLIENT_IDENTITY_NOT_UNIQUE",
                                      "ישויות הלקוח בקובץ אינן תואמות", 422)
        identities.extend((filename, entry) for entry in file_identities)

    # Identity is established ONLY by a normalized national ID and the
    # explicitly scoped customer name. Date of birth, gender and contacts
    # are source assertions which may disagree without changing the person.
    customer = identities[0][1]
    for _, entry in identities[1:]:
        if entry["id_number"] != customer["id_number"] or entry["full_name"] != customer["full_name"]:
            raise PensionProductError("CROSS_FILE_CLIENT_IDENTITY_CONFLICT",
                                      "הקבצים כוללים זהויות לקוח שונות. לא בוצעה קליטה.", 409)

    fields = tuple(key for key in customer if key not in {"id_number", "full_name"})
    evidence = {}
    conflicts = {}
    canonical = {"id_number": customer["id_number"], "full_name": customer["full_name"]}
    for key in fields:
        by_value: dict[str, set[str]] = {}
        for filename, entry in identities:
            value = entry[key]
            if value is None:
                continue
            encoded = value.isoformat() if isinstance(value, date) else str(value)
            by_value.setdefault(encoded, set()).add(filename)
        evidence[key] = [
            {"value": value, "files": sorted(filenames)}
            for value, filenames in sorted(by_value.items())
        ]
        normalized = {_personal_comparison_value(key, value) for value in by_value}
        # Compare normalized values, but retain all original representations
        # and the earliest source value for non-conflicting fields.
        if len(normalized) > 1:
            conflicts[key] = evidence[key]
            canonical[key] = None
        elif len(normalized) == 1:
            canonical[key] = next(entry[key] for _, entry in identities
                                  if entry[key] is not None)
        else:
            canonical[key] = None
    canonical["source_evidence"] = evidence
    canonical["source_conflicts"] = conflicts
    return canonical


def _prepare_batch(files: list[tuple[str, bytes]], timings: dict | None = None) -> tuple[str, list[dict], list[dict]]:
    if not files:
        raise PensionProductError("EMPTY_SOURCE_BATCH", "יש לבחור לפחות קובץ אחד", 422)
    selected = []
    checksums: dict[str, str] = {}
    for filename, raw in files:
        if not raw or len(raw) > 26_214_400:
            raise PensionProductError("INVALID_SOURCE_SIZE", f"גודל קובץ המקור אינו תקין: {filename}", 422)
        checksum = hashlib.sha256(raw).hexdigest()
        if checksum in checksums:
            raise PensionProductError("DUPLICATE_BATCH_FILE", f"אותו תוכן נבחר פעמיים: {checksums[checksum]}, {filename}", 422)
        checksums[checksum] = filename
        selected.append({"filename": filename, "raw": raw, "checksum": checksum})
    batch_identity = hashlib.sha256(("pension-source-batch-v1" + "".join(sorted(checksums))).encode()).hexdigest()
    grouped: dict[str, dict] = {}
    diagnostics = []
    parse_elapsed = 0.0
    batch_started = perf_counter()
    for source in sorted(selected, key=lambda item: item["checksum"]):
        filename = source["filename"]
        parse_started = perf_counter()
        try:
            accounts = _parse_source(source["raw"])
            parse_elapsed += perf_counter() - parse_started
        except PensionProductError as error:
            raise PensionProductError(error.code, f"{error.message}: {filename}", error.status_code) from error
        except ValueError as error:
            raise PensionProductError("INVALID_SOURCE_FACT", f"נתון המקור אינו תקין: {filename}", 422) from error
        for account in accounts:
            identity = account["identity"]
            merged = grouped.setdefault(identity, {"identity": identity, "metadata": {}, "components": {}, "sources": []})
            names = sorted({filename, *(item["filename"] for item in merged["sources"])})
            def conflict(field):
                raise PensionProductError("SOURCE_BATCH_CONFLICT", f"נתוני מקור סותרים ({field}) בקבצים: {', '.join(names)}")
            for field, value in account["metadata"].items():
                if field == "historical_employers":
                    merged["metadata"][field] = sorted(set(merged["metadata"].get(field, [])) | set(value))
                elif value is not None:
                    if field in merged["metadata"] and merged["metadata"][field] != value:
                        conflict(field)
                    merged["metadata"][field] = value
            for code, value in account["components"].items():
                if code in merged["components"] and merged["components"][code] != value:
                    conflict(code)
                merged["components"][code] = value
            merged["sources"].append({**source, "statement_date": account["metadata"]["statement_date"], "diagnostics": account["diagnostics"]})
            diagnostics.append({"filename": filename, "checksum": source["checksum"], "source_identity": identity, "diagnostics": account["diagnostics"]})
    for merged in grouped.values():
        metadata = merged["metadata"]
        metadata.setdefault("product_name", "שם תכנית לא נמסר")
        product_type = metadata.get("product_type")
        metadata["product_type"] = PRODUCT_TYPE_LABELS.get(product_type, "סוג מוצר לא ממופה") if product_type else "סוג מוצר לא נמסר"
        metadata.setdefault("reported_product_total", None)
        try:
            merged["metadata"] = ProductMetadata(**metadata)
        except ValueError as error:
            names = ", ".join(sorted(item["filename"] for item in merged["sources"]))
            raise PensionProductError("INVALID_SOURCE_FACT", f"פרטי המקור אינם תקינים: {names}", 422) from error
        merged["components"] = {code: merged["components"].get(code, Decimal("0.00")) for code in COMPONENT_CODES}
    if timings is not None:
        timings["parse_ms"] = round(parse_elapsed * 1000, 2)
        timings["map_prepare_ms"] = round((perf_counter() - batch_started - parse_elapsed) * 1000, 2)
    return batch_identity, [grouped[key] for key in sorted(grouped)], diagnostics


def _new_import_product(client_id, account, actor):
    return PensionProduct(
        product_id=uuid4().hex, client_id=client_id, source_kind="imported",
        source_identity=account["identity"], version=1, created_by=actor, updated_by=actor,
        **account["metadata"].model_dump(),
    )


def _import_components(product, account):
    return [
        PensionProductComponent(
            component_id=uuid4().hex, product_id=product.product_id, component_code=code, balance=value,
        )
        for code, value in account["components"].items()
    ]


def _import_source_links(client_id, product, account, batch_identity):
    return [
        PensionProductSourceLink(
            source_link_id=uuid4().hex, client_id=client_id, product_id=product.product_id,
            source_identity=account["identity"], checksum=source["checksum"], batch_identity=batch_identity,
            filename=source["filename"][:255], raw_content=source["raw"],
            statement_date=source["statement_date"], diagnostics=source["diagnostics"],
        )
        for source in account["sources"]
    ]


def import_source_batch(db: Session, client_id: int, files: list[tuple[str, bytes]], actor: str) -> dict:
    """The sole professional import engine; caller owns the single transaction."""
    from app.services.c03b_import_source_versions import record_import_source_versions

    timings: dict[str, float] = {}
    batch_identity, accounts, diagnostics = _prepare_batch(files, timings)
    persistence_started = perf_counter()
    checksums = {item["checksum"] for account in accounts for item in account["sources"]}
    lock_client(db, client_id)
    previous = list(db.scalars(select(PensionProductSourceLink).where(
        PensionProductSourceLink.client_id == client_id,
        or_(PensionProductSourceLink.checksum.in_(checksums), PensionProductSourceLink.batch_identity == batch_identity),
    )))
    def response(products):
        from app.services.c03b_import_response import compact_batch_diagnostics
        serialized = import_product_responses(db, client_id, products)
        return {"batch_identity": batch_identity, "file_count": len(files), "product_count": len(products),
                "products": serialized, "diagnostics": compact_batch_diagnostics(serialized, diagnostics),
                "timings_ms": {**timings, "database_phase_ms": round(
                    (perf_counter() - persistence_started) * 1000, 2)}}
    if previous:
        if {row.checksum for row in previous} != checksums or any(row.batch_identity != batch_identity for row in previous):
            names = ", ".join(sorted(filename for filename, _ in files))
            raise PensionProductError("PARTIAL_OVERLAP_SOURCE_BATCH", f"הקבצים חופפים לאצוות ייבוא קודמת אך אינם אותה אצווה: {names}")
        ids = sorted({row.product_id for row in previous})
        products = list(db.scalars(select(PensionProduct).where(PensionProduct.client_id == client_id, PensionProduct.product_id.in_(ids)).order_by(PensionProduct.product_id)))
        if len(products) != len(ids):
            names = ", ".join(sorted(filename for filename, _ in files))
            raise PensionProductError("DELETED_SOURCE_PRODUCT", f"מוצר ממקור זה נמחק; ייבוא חוזר לא ישחזר אותו אוטומטית: {names}")
        return response(products)

    # All existing-product checks and request validation precede any product,
    # component, source-link or audit mutation.
    identities = [account["identity"] for account in accounts]
    existing = {}
    for start in range(0, len(identities), 500):
        rows = db.scalars(select(PensionProduct).where(
            PensionProduct.client_id == client_id,
            PensionProduct.source_identity.in_(identities[start:start + 500]),
        ).order_by(PensionProduct.source_identity).with_for_update().execution_options(populate_existing=True))
        existing.update({product.source_identity: product for product in rows})

    if not existing and len(accounts) > 1:
        # Fresh accounts do not depend on each other. Keep the audit snapshot
        # after canonical balances are stored, but before linking this upload.
        products = [_new_import_product(client_id, account, actor) for account in accounts]
        db.add_all(products)
        db.flush()
        for account, product in zip(accounts, products, strict=True):
            db.add_all(_import_components(product, account))
        db.flush()
        snapshots = import_product_responses(db, client_id, products)
        linked = []
        for account, product, snapshot in zip(accounts, products, snapshots, strict=True):
            _record_product_audit(db, product, "import", actor, snapshot)
            links = _import_source_links(client_id, product, account, batch_identity)
            db.add_all(links)
            linked.append((product, links))
        db.flush()
        record_import_source_versions(db, client_id, batch_identity, linked)
        return response(products)

    plan = []
    for account in accounts:
        metadata = account["metadata"]
        product = existing.get(account["identity"])
        request = None
        if product:
            if metadata.statement_date is None or product.statement_date is None or metadata.statement_date <= product.statement_date:
                names = ", ".join(sorted(item["filename"] for item in account["sources"]))
                raise PensionProductError("SOURCE_NOT_NEWER", f"המקור אינו חדש יותר מהנתונים הקיימים: {names}")
            component_balances(db, product.product_id)
            request = ProductUpdate(**metadata.model_dump(), expected_version=product.version, components=account["components"])
        plan.append((account, product, request))
    products = []
    for account, product, request in plan:
        if product:
            product = _update_locked(db, client_id, product.product_id, request, actor)
        else:
            product = _new_import_product(client_id, account, actor)
            db.add(product)
            db.flush()
            db.add_all(_import_components(product, account))
            db.flush()
            audit(db, product, "import", actor)
        links = _import_source_links(client_id, product, account, batch_identity)
        db.add_all(links)
        db.flush()
        record_import_source_versions(db, client_id, batch_identity, [(product, links)])
        products.append(product)
    return response(products)
