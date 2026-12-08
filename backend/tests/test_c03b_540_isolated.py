"""Synthetic-only unit tests. No application startup, database or provider I/O."""
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import hashlib
import json

import pytest

from app.services.c03b_import_response import compact_batch_diagnostics
from app.services.c03b_eligibility_prototype import (
    ActiveReview, Binding, Dependency, Manifest, Proof, RecordedUse, Review, Rule, Scope, assess,
)


LEGACY = {"code": "source_fact", "state": "SOURCE_PRESENT_NONZERO_MAPPED", "value": "100.00"}
FACT = {"code": "source_xml_fact", "path": "/Root[1]/Yitrot[1]/YITRAT-PITZUIM[1]", "source_value": "50"}
WARNING = {"code": "severance_source_ambiguity", "unresolved": True, "paths": ["/a[1]", "/a[2]"]}
SHORT_WARNING = {"code": "severance_source_ambiguity", "unresolved": True}


def response_fixture():
    details = [LEGACY, FACT, WARNING]
    products = [{"source_identity": "synthetic-account", "components": {"a": "100.00"},
                 "source_history": [{"checksum": "synthetic-checksum", "diagnostics": deepcopy(details)}]}]
    batch = [{"source_identity": "synthetic-account", "checksum": "synthetic-checksum",
              "filename": "synthetic.xml", "diagnostics": deepcopy(details)}]
    return products, batch


def test_projection_preserves_legacy_envelope_and_single_full_copy():
    products, batch = response_fixture()
    before = deepcopy((products, batch))
    result = compact_batch_diagnostics(products, batch)
    assert result == [{**batch[0], "diagnostics": [LEGACY, SHORT_WARNING]}]
    assert (products, batch) == before
    serialized = json.dumps({"products": products, "diagnostics": result})
    assert serialized.count('"code": "source_xml_fact"') == 1
    assert serialized.count('"code": "severance_source_ambiguity"') == 2
    assert serialized.count(json.dumps(WARNING)) == 1
    assert serialized.count(json.dumps(SHORT_WARNING)) == 1
    assert serialized.count('"paths"') == 1
    assert serialized.count('"code": "source_fact"') == 2
    assert len(serialized) < len(json.dumps({"products": products, "diagnostics": batch}))


@pytest.mark.parametrize("change", ["identity", "checksum", "missing", "different", "partial"])
def test_projection_retains_unpersisted_or_different_evidence(change):
    products, batch = response_fixture()
    source = products[0]["source_history"][0]
    if change == "identity":
        products[0]["source_identity"] = "other-account"
    elif change == "checksum":
        source["checksum"] = "other-checksum"
    elif change == "missing":
        source["diagnostics"] = [LEGACY]
    elif change == "different":
        source["diagnostics"][1]["source_value"] = "70"
    else:
        source["diagnostics"].pop()
    assert compact_batch_diagnostics(products, batch) == batch


def test_same_file_multiple_accounts_are_matched_independently():
    products, batch = response_fixture()
    second = {**batch[0], "source_identity": "another-account"}
    assert compact_batch_diagnostics(products, [*batch, second]) == [
        {**batch[0], "diagnostics": [LEGACY, SHORT_WARNING]}, second,
    ]


def exception_files(rows):
    # Mirrors CreateClientScreen.tsx:51-62 for JSON diagnostics.
    return list(dict.fromkeys(row["filename"] for row in rows for item in row["diagnostics"]
                             if isinstance(item, dict) and (item.get("unresolved") is True
                                 or item.get("code") in {"unmapped_layer", "ambiguous_field"})))


@pytest.mark.parametrize("nested", [False, True])
@pytest.mark.parametrize("ambiguous", [False, True])
def test_zero_gap_batch_only_consumer(nested, ambiguous):
    # Synthetic response matching 538's repeated-total parser cases.
    prefix = "/Root[1]/Mutzar[1]/HeshbonOPolisa[1]/PirteiTaktziv[1]/BlockItrot[1]/Yitrot[1]"
    if nested:
        prefix += "/NesilutTag[1]"
    paths = [f"{prefix}/YITRAT-PITZUIM[{i}]" for i in range(1, 3 if ambiguous else 2)]
    facts = [{"code": "source_xml_fact", "path": path, "source_value": "50"} for path in paths]
    warnings = [{**WARNING, "reason": "repeated_reported_severance_same_parent",
                 "component": None, "paths": paths}] if ambiguous else []
    products, batch = response_fixture()
    products[0]["components"] = {"a": "50.00"}
    products[0]["reported_severance_total"] = "50.00"
    products[0]["reconciliation"] = {"severance_discrepancy": "0.00"}
    items = [LEGACY, *facts, *warnings]
    products[0]["source_history"][0]["diagnostics"] = deepcopy(items)
    batch[0]["diagnostics"] = deepcopy(items)
    before = deepcopy((products, batch))
    compact = compact_batch_diagnostics(products, batch)
    assert exception_files(batch) == exception_files(compact) == (["synthetic.xml"] if ambiguous else [])
    assert compact[0]["diagnostics"] == [LEGACY, *([SHORT_WARNING] if ambiguous else [])]
    assert (products, batch) == before
    serialized = json.dumps({"products": products, "diagnostics": compact})
    for detail in [*facts, *warnings]:
        assert serialized.count(json.dumps(detail)) == 1
    assert not any(path in json.dumps(compact) for path in paths)
    # Old replay with no identical persisted evidence retains the full warning.
    products[0]["source_history"][0]["diagnostics"] = [LEGACY]
    assert compact_batch_diagnostics(products, batch) == batch


NOW = datetime(2026, 12, 6, tzinfo=timezone.utc)
BINDING = Binding(1, "synthetic-product", "synthetic-component", "synthetic-source",
                  1, hashlib.sha256(b"synthetic-balance-100.00").hexdigest())
RULE = Rule("SYNTHETIC_TEST_ONLY", "fixture-1")
PROOF = Proof(BINDING, RULE, "synthetic-test-evidence", NOW - timedelta(days=1), NOW + timedelta(days=1))
ACTIVE = ActiveReview(BINDING, Review.VERIFIED, RULE, PROOF)
MANIFEST = Manifest(1, Scope.C03B, True, (Dependency(BINDING),))


def evaluate(review=ACTIVE, manifest=MANIFEST):
    def provider(client, product, component):
        assert (client, product, component) == (1, BINDING.product_id, BINDING.component_id)
        return review
    return assess(manifest, provider, now=NOW)


def test_positive_synthetic_proof_only():
    assert evaluate().allowed


@pytest.mark.parametrize("review,reason", [
    (None, "NO_EVIDENCE"),
    (replace(ACTIVE, state=Review.UNREVIEWED), "NOT_VERIFIED"),
    # Even with an otherwise valid proof, unresolved ambiguity denies use.
    (replace(ACTIVE, state=Review.UNRESOLVED), "UNRESOLVED_AMBIGUITY"),
    (replace(ACTIVE, proof=None), "NO_POSITIVE_PROOF"),
    (replace(ACTIVE, approved_rule=None), "NO_APPROVED_RULE"),
    (replace(ACTIVE, approved_rule=Rule(RULE.rule_id, "fixture-2")), "PROOF_MISMATCH"),
    (replace(ACTIVE, approved_rule=Rule("other-rule", RULE.version)), "PROOF_MISMATCH"),
    (replace(ACTIVE, proof=replace(PROOF, revoked=True)), "PROOF_NOT_CURRENT"),
    (replace(ACTIVE, proof=replace(PROOF, valid_until=NOW)), "PROOF_NOT_CURRENT"),
    (replace(ACTIVE, proof=replace(PROOF, valid_from=NOW + timedelta(seconds=1))), "PROOF_NOT_CURRENT"),
])
def test_missing_ambiguous_or_invalid_proof(review, reason):
    decision = evaluate(review)
    assert not decision.allowed and decision.reason == reason


@pytest.mark.parametrize("change", [
    {"client_id": 2}, {"product_id": "other"}, {"component_id": "other"},
    {"active_source_id": "old-source"}, {"data_version": 2}, {"balance_fingerprint": "f" * 64},
])
def test_all_binding_fields_are_required(change):
    other = replace(BINDING, **change)
    assert evaluate(replace(ACTIVE, binding=other)).reason == "STALE_OR_MISMATCHED_SOURCE"
    assert evaluate(replace(ACTIVE, proof=replace(PROOF, binding=other))).reason == "PROOF_MISMATCH"


def test_zero_gap_no_warning_replay_and_manual_edit_are_not_proof():
    # Technical reconciliation and provenance are intentionally not inputs to assess.
    # An exact replay with no proof remains unreviewed; a new version is stale.
    technical_only = replace(ACTIVE, state=Review.UNREVIEWED, proof=None)
    assert not evaluate(technical_only).allowed
    assert not evaluate(technical_only).allowed
    assert not evaluate(replace(ACTIVE, binding=replace(BINDING, data_version=2))).allowed
    assert not evaluate(replace(ACTIVE, state=Review.UNRESOLVED)).allowed


def test_provider_failure_and_independent_operation():
    def unavailable(*args):
        raise RuntimeError("synthetic failure")
    assert assess(MANIFEST, unavailable, now=NOW).reason == "EVIDENCE_PROVIDER_FAILURE"
    assert assess(Manifest(1, Scope.INDEPENDENT, True), unavailable, now=NOW).allowed
    assert not assess(replace(MANIFEST, scope=Scope.INDEPENDENT), unavailable, now=NOW).allowed
    assert not assess(Manifest(1, Scope.UNKNOWN, True), unavailable, now=NOW).allowed
    assert not assess(Manifest(1, Scope.C03B, True), unavailable, now=NOW).allowed
    assert not assess(replace(MANIFEST, complete=False), unavailable, now=NOW).allowed


def test_saved_result_requires_original_proof_and_current_authority():
    saved = replace(MANIFEST, saved_result=True)
    assert not evaluate(manifest=saved).allowed
    used = RecordedUse(PROOF.evidence_id, RULE, NOW - timedelta(hours=1))
    saved = replace(saved, dependencies=(Dependency(BINDING, used),))
    assert evaluate(manifest=saved).allowed
    assert not evaluate(replace(ACTIVE, binding=replace(BINDING, data_version=2)), saved).allowed
    assert not evaluate(replace(ACTIVE, proof=replace(PROOF, revoked=True)), saved).allowed
    assert not evaluate(replace(ACTIVE, proof=replace(PROOF, evidence_id="new-proof")), saved).allowed
    assert not evaluate(manifest=replace(saved, dependencies=(Dependency(BINDING, replace(used, used_at=NOW - timedelta(days=2))),))).allowed
    assert not evaluate(manifest=replace(saved, dependencies=(Dependency(BINDING, replace(used, used_at=NOW + timedelta(seconds=1))),))).allowed
    assert not evaluate(manifest=replace(saved, complete=False)).allowed


def test_multi_dependency_all_or_nothing_and_cross_client():
    other = replace(BINDING, component_id="synthetic-other-component")
    manifest = replace(MANIFEST, dependencies=(Dependency(BINDING), Dependency(other)))
    assert not assess(manifest, lambda *args: ACTIVE if args[2] == BINDING.component_id else None, now=NOW).allowed
    assert assess(manifest, lambda *args: ACTIVE if args[2] == BINDING.component_id else replace(ACTIVE, binding=other, proof=replace(PROOF, binding=other)), now=NOW).allowed
    cross_client = replace(MANIFEST, dependencies=(Dependency(replace(BINDING, client_id=2)),))
    assert not evaluate(manifest=cross_client).allowed
