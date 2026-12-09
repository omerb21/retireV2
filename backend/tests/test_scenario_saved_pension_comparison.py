"""Saved source authority and identity rules for the comparison-only series."""
import pytest
from app.services.scenario_saved_pension_comparison import saved_sources
from app.services.scenario_stage6_monthly_comparison_service import _representative_at_target

F="f"*64

def values():
    pension={"source_id":"manual:one","source_fingerprint":F,"pension_start_date":"2040-01-15",
       "source_calculation_ready":True,"blocking_facts":[],
       "temporal_authority":{"temporal_origin_date":"2040-01-01","temporal_authority_kind":"none",
                             "temporal_authority_ready":True}}
    classification={"source_id":"manual:one","source_kind":"PENSION","admission_state":"INCLUDED",
             "decision_state":"CURRENT","income_basis":"GROSS","income_basis_provenance":"EXPLICIT_PROFESSIONAL",
             "price_basis_provenance":"OWNER_DECISION_OD2","source_fingerprint":F,"source_comparison_fingerprint":"a"*64}
    admission={"source_id":"manual:one","upstream_identity":{"source_fingerprint":F},
               "native_price_evidence":{"temporal_origin_date":"2040-01-01","temporal_authority_kind":"none"},
               "admission_state":"INCLUDED","applicability":{"start_date":"2040-01-15"},
               "native_amount":{"amount":"777.77","currency":"ILS","frequency":"MONTHLY"}}
    return pension,classification,admission

def project(p,b,a, alias=None, alias_state=None):
    other=[{"source_id":"income:2","decision_state":alias_state}] if alias is not None else []
    return saved_sources({"pension_inputs":[p],"excluded_sources":[alias] if alias else []},
                         {"source_comparisons":[b,*other]}, {"source_entries":[a]})

def test_enters_on_exact_start_date_and_suppresses_only_exact_canonical_alias():
    p,b,a=values()
    alias={"source_id":"income:2","canonical_source_id":"manual:one","inclusion_state":"excluded",
           "reason":"same_canonical_pension"}
    (saved,),delegated=project(p,b,a,alias,"NOT_APPLICABLE_DELEGATED")
    assert delegated=={"income:2"} and saved["monthly_amount_gross_ils"]=="777.77"
    assert saved["authority_fingerprint"]=="a"*64
    assert _representative_at_target({"sources":[saved]},"2040-01-14")[0] is None
    wanted, rows, blockers=_representative_at_target({"sources":[saved]},"2040-01-15")
    assert wanted=="777.77" and not blockers and len(rows)==1
    _,stale=project(p,b,a,alias,"DELEGATION_STALE")
    assert not stale
    _,other=project(p,b,a,{**alias,"canonical_source_id":"manual:two"},"NOT_APPLICABLE_DELEGATED")
    assert not other

@pytest.mark.parametrize("invalid", ["manual_indexation","source_stale","gross_missing","duplicate_reference",
                                    "wrong_date","wrong_currency","not_admitted"])
def test_missing_or_ambiguous_authority_does_not_become_an_estimate(invalid):
    p,b,a=values()
    if invalid=="manual_indexation": p["temporal_authority"]["temporal_authority_kind"]="fixed_manual"
    if invalid=="source_stale": b["source_fingerprint"]="2"*64
    if invalid=="gross_missing": b["income_basis"]="NET"
    if invalid=="duplicate_reference": p["blocking_facts"]=["potential_duplicate_source"]
    if invalid=="wrong_date": a["applicability"]["start_date"]="2040-01-16"
    if invalid=="wrong_currency": a["native_amount"]["currency"]="USD"
    if invalid=="not_admitted": a["admission_state"]="UNRESOLVED"
    (saved,),_=project(p,b,a)
    assert saved["source_state"]=="BLOCKED" and saved["monthly_amount_gross_ils"] is None
    assert _representative_at_target({"sources":[saved]},"2040-02-01")[0] is None

def test_base_amount_date_is_not_retroactive():
    p,b,a=values()
    p["temporal_authority"]["temporal_origin_date"]="2040-02-01"
    a["native_price_evidence"]["temporal_origin_date"]="2040-02-01"
    (saved,),_=project(p,b,a)
    assert saved["source_state"]=="READY"
    assert _representative_at_target({"sources":[saved]},"2040-01-20")[0] is None
    assert _representative_at_target({"sources":[saved]},"2040-02-01")[0]=="777.77"
