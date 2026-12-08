"""C-03B evidence-only acceptance cases; all input values and identities invented."""
from decimal import Decimal

import pytest

from app.models.pension_product import COMPONENT_CODES
from app.services.pension_product_import_service import _parse_source
from app.services.pension_product_reconciliation import reconcile
from test_recovery_pension_products import engine  # noqa: F401

CURRENT_REDEMPTION = "ERECH-PIDION-PITZUIM-MAASIK-NOCHECHI"
CURRENT_BALANCE = "YITRAT-PITZUIM-MAASIK-NOCHECHI"
UNSETTLED_ACCUMULATED = "TZVIRAT-PITZUIM-PTURIM-MAAVIDIM-KODMIM"
UNSETTLED_BALANCE = "YITRAT-PITZUIM-LELO-HITCHASHBENOT"
CONTINUITY = "TZVIRAT-PITZUIM-MAAVIDIM-KODMIM-BERETZEF-KITZBA"
SUBSET = "TZVIRAT-PITZUIM-31-12-1999-LEKITZBA"
TOTAL = "YITRAT-PITZUIM"
PREFIX = "/Root[1]/Mutzar[1]/HeshbonOPolisa[1]/PirteiTaktziv[1]/BlockItrot[1]/Yitrot[1]"


def tag(name, value):
    return f"<{name}>{value}</{name}>"


def xml(fields="", totals="", header="", rows="", extra=""):
    return f"""<Root xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
    {header}<KOD-MEZAHE-YATZRAN>synthetic-provider</KOD-MEZAHE-YATZRAN>
    <Mutzar><NetuneiMutzar><SUG-MUTZAR>3</SUG-MUTZAR></NetuneiMutzar>
    <HeshbonOPolisa><MISPAR-HESHBON>synthetic-account</MISPAR-HESHBON>
    <PirteiTaktziv><BlockItrot><Yitrot>{rows}{totals}
    <YitrotShonot>{fields}</YitrotShonot></Yitrot></BlockItrot></PirteiTaktziv>
    {extra}</HeshbonOPolisa></Mutzar></Root>""".encode()


def parsed(raw):
    account = _parse_source(raw)[0]
    facts = [d for d in account["diagnostics"] if d["code"] == "source_xml_fact"]
    warnings = [d for d in account["diagnostics"] if d["code"] == "severance_source_ambiguity"]
    balances = {c: account["components"].get(c, Decimal(0)) for c in COMPONENT_CODES}
    meta = account["metadata"]
    control = reconcile(balances, meta["reported_product_total"],
                        meta["reported_rewards_total"], meta["reported_severance_total"])
    return account, facts, warnings, control


@pytest.mark.parametrize("left,right,first,second,component,expected", [
    (CURRENT_REDEMPTION, CURRENT_BALANCE, 100, 100, 0, 200),
    (UNSETTLED_ACCUMULATED, UNSETTLED_BALANCE, 100, 70, 2, 170),
    (CURRENT_REDEMPTION, CURRENT_BALANCE, 50, 50, 0, 100),
    (CURRENT_REDEMPTION, CURRENT_REDEMPTION, 100, 70, 0, 170),
    (CURRENT_REDEMPTION, CURRENT_BALANCE, 0, 100, 0, 100),
])
def test_multiple_contributors_are_ambiguous_not_deduplicated(left, right, first, second, component, expected):
    raw = xml(tag(left, first) + tag(right, second), tag(TOTAL, expected))
    account, facts, warnings, control = parsed(raw)
    code = COMPONENT_CODES[component]
    assert account["components"][code] == Decimal(expected)
    assert control["severance_discrepancy"] == 0
    observed = [f for f in facts if f["component"] == code and f["contributes_to_component"]]
    assert [f["source_value"] for f in observed] == [str(first), str(second)]
    assert [f["path"] for f in observed] == [
        f"{PREFIX}/YitrotShonot[1]/{left}[1]",
        f"{PREFIX}/YitrotShonot[1]/{right}[{2 if left == right else 1}]",
    ]
    assert warnings == [{
        "code": "severance_source_ambiguity", "reason": "multiple_component_contributors",
        "component": code, "paths": [f["path"] for f in observed], "unresolved": True,
    }]


def test_equal_distinct_targets_and_unmapped_subset_do_not_imply_overlap():
    account, facts, warnings, control = parsed(xml(
        tag(CURRENT_REDEMPTION, 100) + tag(CONTINUITY, 100) + tag(SUBSET, 100), tag(TOTAL, 200)
    ))
    assert account["components"] == {COMPONENT_CODES[0]: Decimal(100), COMPONENT_CODES[4]: Decimal(100)}
    assert control["severance_component_sum"] == 200
    assert not warnings
    subset = next(f for f in facts if f["tag"] == SUBSET)
    assert subset["component"] is None and not subset["contributes_to_component"]


@pytest.mark.parametrize("direct,nested,expected", [(50, 50, 100), (100, 70, 170), ("", 0, 0)])
def test_two_total_paths_preserve_sum_and_warn(direct, nested, expected):
    totals = tag(TOTAL, direct) + "<NesilutTag>" + tag(TOTAL, nested) + "</NesilutTag>"
    account, facts, warnings, control = parsed(xml(tag(CURRENT_REDEMPTION, expected), totals))
    assert account["metadata"]["reported_severance_total"] == Decimal(expected)
    assert control["severance_discrepancy"] == 0
    assert [f["path"] for f in facts if f["tag"] == TOTAL] == [
        f"{PREFIX}/{TOTAL}[1]", f"{PREFIX}/NesilutTag[1]/{TOTAL}[1]",
    ]
    assert warnings == [{
        "code": "severance_source_ambiguity", "reason": "multiple_reported_severance_paths",
        "component": None, "paths": [f"{PREFIX}/{TOTAL}[1]", f"{PREFIX}/NesilutTag[1]/{TOTAL}[1]"],
        "unresolved": True,
    }]


def test_absent_empty_nil_zero_and_value_distinct_and_explicit_header_only():
    header = "<KoteretKovetz><MISPAR-GIRSAT-XML>008</MISPAR-GIRSAT-XML></KoteretKovetz>"
    account, facts, warnings, control = parsed(xml(
        tag(CURRENT_REDEMPTION, "  ") + f'<{CURRENT_BALANCE} xsi:nil="true"/>' +
        tag(UNSETTLED_ACCUMULATED, "0.00") + tag(CONTINUITY, " 1,000.00 "),
        header=header
    ))
    by_tag = {f["tag"]: f for f in facts if f["component"] is not None}
    assert by_tag[CURRENT_REDEMPTION]["presence"] == "empty"
    assert by_tag[CURRENT_REDEMPTION]["source_value"] == "  "
    assert by_tag[CURRENT_BALANCE]["presence"] == "empty"
    assert by_tag[UNSETTLED_ACCUMULATED]["presence"] == "explicit_zero"
    assert by_tag[UNSETTLED_BALANCE]["presence"] == "missing"
    assert by_tag[UNSETTLED_BALANCE]["path"] is None
    assert by_tag[CONTINUITY]["presence"] == "value"
    assert by_tag[CONTINUITY]["source_value"] == " 1,000.00 "
    assert all(f["product_type"] == "3" and f["interface_version"] == "008" for f in facts)
    assert all(f["interface_version_path"] == "/Root[1]/KoteretKovetz[1]/MISPAR-GIRSAT-XML[1]" for f in facts)
    assert account["components"] == {COMPONENT_CODES[2]: Decimal(0), COMPONENT_CODES[4]: Decimal(1000)}
    assert not warnings
    assert all(f["presence"] == "missing" for f in facts if f["tag"] == TOTAL)
    assert control["severance_discrepancy"] is None


def test_repeated_branches_and_no_version_guess():
    extra = "<History><YitrotShonot>" + tag(CURRENT_REDEMPTION, 100) + "</YitrotShonot></History>"
    account, facts, warnings, _ = parsed(xml(tag(CURRENT_REDEMPTION, 100), extra=extra))
    assert account["components"][COMPONENT_CODES[0]] == 200
    assert len(warnings) == 1
    assert warnings[0]["paths"][1].endswith(f"/History[1]/YitrotShonot[1]/{CURRENT_REDEMPTION}[1]")
    assert all(f["interface_version"] is None for f in facts)
    conflicting = "<KoteretKovetz><MISPAR-GIRSAT-XML>008</MISPAR-GIRSAT-XML><MISPAR-GIRSAT-XML>009</MISPAR-GIRSAT-XML></KoteretKovetz>"
    assert all(f["interface_version"] is None for f in parsed(xml(header=conflicting))[1])


def test_product_reported_measures_keep_c03a_semantics_and_existing_diagnostics():
    rows = (
        "<PerutYitrot><KOD-SUG-HAFRASHA>4</KOD-SUG-HAFRASHA>"
        "<TOTAL-CHISACHON-MTZBR>100</TOTAL-CHISACHON-MTZBR><TOTAL-ERKEI-PIDION>70</TOTAL-ERKEI-PIDION></PerutYitrot>"
        "<PerutYitrot><KOD-SUG-HAFRASHA>4</KOD-SUG-HAFRASHA>"
        "<TOTAL-CHISACHON-MTZBR>70</TOTAL-CHISACHON-MTZBR><TOTAL-ERKEI-PIDION>100</TOTAL-ERKEI-PIDION></PerutYitrot>"
    )
    account, facts, warnings, control = parsed(xml(rows=rows))
    assert account["metadata"]["reported_product_total"] == 170
    assert control["product_discrepancy"] == 0
    assert len([d for d in account["diagnostics"] if d["code"] == "reported_total_row_difference"]) == 2
    assert not [d for d in account["diagnostics"] if d["code"] == "reported_total_mismatch"]
    savings = [f for f in facts if f["metric_kind"] == "reported_accumulated_savings"]
    assert [f["source_value"] for f in savings] == ["100", "70"]
    assert savings[1]["path"].endswith("/PerutYitrot[2]/TOTAL-CHISACHON-MTZBR[1]")
    assert not warnings


def test_persisted_evidence_and_financial_response_preserve_existing_contract(engine):
    from sqlalchemy import select
    from sqlalchemy.orm import Session
    from app.models.pension_product import PensionProductSourceLink
    from app.services.pension_product_import_service import import_source_batch

    raw = xml(tag(CURRENT_REDEMPTION, 50) + tag(CURRENT_BALANCE, 50), tag(TOTAL, 100))
    short_warning = {"code": "severance_source_ambiguity", "unresolved": True}
    with Session(engine) as db, db.begin():
        result = import_source_batch(db, 1, [("synthetic.xml", raw)], "test")
        product = result["products"][0]
        assert len(product["components"]) == 11
        assert product["components"][COMPONENT_CODES[0]] == "100.00"
        assert product["reported_severance_total"] == "100.00"
        assert product["reconciliation"]["severance_discrepancy"] == "0.00"
        diagnostics = product["source_history"][0]["diagnostics"]
        legacy = [d for d in diagnostics if d["code"] not in {"source_xml_fact", "severance_source_ambiguity"}]
        assert result["diagnostics"][0]["diagnostics"] == [*legacy, short_warning]
        assert any(d["code"] == "source_xml_fact" for d in diagnostics)
        link = db.scalar(select(PensionProductSourceLink))
        assert link.raw_content == raw and link.diagnostics == diagnostics
        assert any(d["code"] == "severance_source_ambiguity" and d["unresolved"] for d in diagnostics)
    with Session(engine) as db, db.begin():
        retry = import_source_batch(db, 1, [("synthetic.xml", raw)], "test")
        assert retry["products"][0]["source_history"] == product["source_history"]
        assert retry["products"][0]["reconciliation"] == product["reconciliation"]
        assert retry["diagnostics"][0]["diagnostics"] == [*legacy, short_warning]
        from app.services.pension_product_service import get_product, product_response
        detail = product_response(db, get_product(db, 1, product["product_id"]))
        assert detail["source_history"] == product["source_history"]


@pytest.mark.parametrize("nested", [False, True])
def test_repeated_total_same_parent_zero_gap(nested):
    totals = tag(TOTAL, 50) + tag(TOTAL, 50)
    scope = PREFIX
    if nested:
        totals = "<NesilutTag>" + totals + "</NesilutTag>"
        scope += "/NesilutTag[1]"
    account, facts, warnings, control = parsed(xml(tag(CURRENT_REDEMPTION, 50), totals))
    assert account["metadata"]["reported_severance_total"] == Decimal(50)
    assert control["severance_discrepancy"] == 0
    assert warnings == [{
        "code": "severance_source_ambiguity",
        "reason": "repeated_reported_severance_same_parent",
        "component": None, "paths": [f"{scope}/{TOTAL}[1]", f"{scope}/{TOTAL}[2]"],
        "unresolved": True,
    }]


@pytest.mark.parametrize("nested", [False, True])
def test_conflicting_repeated_total_same_parent_still_rejected(nested):
    from app.services.pension_product_service import PensionProductError
    totals = tag(TOTAL, 50) + tag(TOTAL, 70)
    if nested:
        totals = "<NesilutTag>" + totals + "</NesilutTag>"
    with pytest.raises(PensionProductError) as failure:
        parsed(xml(tag(CURRENT_REDEMPTION, 50), totals))
    assert failure.value.code == "AMBIGUOUS_SOURCE_FACT"


@pytest.mark.parametrize("nested", [False, True])
@pytest.mark.parametrize("ambiguous", [False, True])
def test_intake_exception_survives_compaction_without_legacy_exception(engine, nested, ambiguous):
    import json
    from sqlalchemy.orm import Session
    from app.services.pension_product_import_service import import_source_batch
    from test_c03b_540_isolated import exception_files, SHORT_WARNING

    totals = tag(TOTAL, 50) * (2 if ambiguous else 1)
    if nested:
        totals = "<NesilutTag>" + totals + "</NesilutTag>"
    raw = xml(tag(CURRENT_REDEMPTION, 50), totals)
    filename = "synthetic.xml"
    with Session(engine) as db, db.begin():
        result = import_source_batch(db, 1, [(filename, raw)], "test")
        product = result["products"][0]
        assert product["components"][COMPONENT_CODES[0]] == "50.00"
        assert product["reported_severance_total"] == "50.00"
        assert product["reconciliation"]["severance_discrepancy"] == "0.00"
        history = product["source_history"][0]["diagnostics"]
        legacy = [d for d in history if d["code"] not in {"source_xml_fact", "severance_source_ambiguity"}]
        assert exception_files([{"filename": filename, "diagnostics": legacy}]) == []
        warnings = [d for d in history if d["code"] == "severance_source_ambiguity"]
        assert len(warnings) == int(ambiguous)
        if ambiguous:
            assert warnings[0]["reason"] == "repeated_reported_severance_same_parent"
            assert len(warnings[0]["paths"]) == 2
        # The new warning may occur before later detailed facts; all legacy
        # diagnostics retain their original order and values.
        batch = result["diagnostics"][0]["diagnostics"]
        assert batch == [*legacy, *([SHORT_WARNING] if ambiguous else [])]
        assert exception_files(result["diagnostics"]) == ([filename] if ambiguous else [])
        serialized = json.dumps(result, sort_keys=True)
        for item in history:
            if item["code"] in {"source_xml_fact", "severance_source_ambiguity"}:
                assert serialized.count(json.dumps(item, sort_keys=True)) == 1
        if ambiguous:
            assert not any(path in json.dumps(batch) for path in warnings[0]["paths"])
    with Session(engine) as db, db.begin():
        retry = import_source_batch(db, 1, [(filename, raw)], "test")
        assert retry["diagnostics"] == result["diagnostics"]
        assert retry["products"][0]["source_history"] == product["source_history"]
        assert retry["products"][0]["reconciliation"] == product["reconciliation"]
