"""B2 real PG16 integration, using the accepted B1 disposable socket fixture.

Only synthetic data. No app startup, external DB or migration acceptance claim.
"""
import hashlib
import json
import os
from decimal import Decimal
from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import event, select, text
from sqlalchemy.orm import Session

from app.models.pension_product import PensionProduct, PensionProductComponent, SEVERANCE_CODES
from app.schemas.pension_product import ProductCreate, SaveSelected
from app.services import c03b_manual_source_versions as recorder
from app.services.c03b_551a_schema import TABLES
from app.services.c03b_551a_service import insert, now
from app.services.pension_product_service import (PensionProductError, create_product,
    update_product, save_selected, product_response)
from test_recovery_pension_products import edit
from test_c03b_b1_pg16 import (pg, snapshot, versions, ingest, xml, tag, CURRENT,
    business, assert_history_order)

pytestmark = pytest.mark.skipif(not os.getenv('C03B_B1_PG_SOCKET'), reason='explicit local PG16 fixture not supplied')


def create(db, client=1, name='manual fixture'):
    return create_product(db, client, ProductCreate(product_name=name, product_type='קופת גמל',
        account_reference=name, reported_product_total='123.45'), 'test')


def update(db, pid, value='2.25', version=None, client=1):
    p = db.get(PensionProduct, pid)
    return update_product(db, client, pid, edit(p,value,version), 'test')


def selected(db, ids, stale=None):
    requests = []
    for pid in ids:
        p = db.get(PensionProduct, pid)
        requests.append(dict(edit(p,'3.50',p.version-1 if pid==stale else p.version).model_dump(), product_id=pid))
    return save_selected(db, 1, SaveSelected(products=requests), 'test')


def run(engine, action):
    with Session(engine) as db, db.begin():
        products = action(db)
        result = [product_response(db,p) for p in products]
        assert_history_order(db, {'products':result})
        return result


def compare(engine, monkeypatch, action):
    # Same candidate with only B2 disabled, not an independent base checkout.
    before = snapshot(engine)
    with monkeypatch.context() as patch:
        patch.setattr(recorder,'record_manual_source_versions',lambda *args:None)
        with Session(engine) as db:
            reference = [product_response(db,p) for p in action(db)]
            assert_history_order(db, {'products':reference})
            db.rollback()
    assert snapshot(engine) == before
    locks = []
    def trace(conn,cursor,statement,params,context,many):
        if 'pg_advisory_xact_lock' in statement:
            locks.append(statement)
    event.listen(engine,'before_cursor_execute',trace)
    try:
        actual = run(engine,action)
    finally:
        event.remove(engine,'before_cursor_execute',trace)
    assert len(locks)==1
    # Manual creation's source_identity is its generated product_id.
    def normalized(rows):
        return business([dict(p,source_identity='generated-manual-id') if p['source_kind']=='manual' else p for p in rows])
    assert normalized(actual)==normalized(reference)
    return actual


def assert_added(engine, before, result, producer, amount, prior_proofs=None):
    after = versions(engine)
    assert len(after)==len(before)+5*len(result) and all(r in after for r in before)
    added = [r for r in after if r not in before]
    kind = 'manual' if producer=='create_product' else 'edit'
    source_sha = hashlib.sha256(b'[]').digest()
    with Session(engine) as db:
        for p in result:
            rows = [r for r in added if r['product_id']==p['product_id']]
            assert len(rows)==5 and {r['component_code'] for r in rows}==set(SEVERANCE_CODES)
            components = {c.component_id:c for c in db.scalars(select(PensionProductComponent).where(
                PensionProductComponent.product_id==p['product_id']))}
            for r in rows:
                c = components[r['component_id']]
                assert c.component_code==r['component_code'] and c.balance==Decimal(amount)
                assert p['components'][c.component_code]==amount
                assert r['client_id']==p['client_id'] and r['product_version']==p['version']
                assert r['source_kind']==kind and r['producer_kind']==producer
                assert r['producer_reference']==f"{p['product_id']}:{p['version']}"
                assert r['source_manifest']==[] and r['provenance_state']=='unproven'
                assert r['digest_contract_version']==1 and r['source_set_digest']==source_sha
                payload = ['c03b-manual-balance-v1',p['client_id'],p['product_id'],c.component_id,
                           c.component_code,p['version'],amount,source_sha.hex(),kind,producer,r['producer_reference']]
                assert r['balance_digest']==hashlib.sha256(json.dumps(payload,ensure_ascii=False,separators=(',',':')).encode()).digest()
    state = snapshot(engine)
    assert state[TABLES[1]] == (prior_proofs or [])
    assert all(not state[t] for t in TABLES[2:])


def test_b2_01_manual_create(pg, monkeypatch):
    result = compare(pg,monkeypatch,lambda db:[create(db)])
    assert result[0]['version']==1 and result[0]['source_kind']=='manual'
    assert set(result[0]['components'].values())=={'0.00'} and result[0]['source_history']==[]
    assert_added(pg,[],result,'create_product','0.00')


@pytest.mark.parametrize('kind',['manual','imported'])
def test_b2_02_edit_and_unchanged_balance(pg, monkeypatch, kind):
    if kind=='manual':
        first = run(pg,lambda db:[create(db)])[0]
    else:
        first = ingest(pg,[('a.xml',xml(fields=tag(CURRENT,50)))])['products'][0]
    pid = first['product_id']
    old = versions(pg)
    if kind=='imported':
        documented = next(r for r in old if r['provenance_state']=='documented')
        # Synthetic historical proof only: test that an edit never copies it.
        # No real authority, rule activation or professional consumer.
        with pg.begin() as conn:
            at = now(conn)
            manifest = [{'fixture':'prior-proof'}]
            insert(conn,TABLES[1],dict(event_id=str(uuid4()),
                source_version_id=str(documented['source_version_id']),client_id=1,
                revision=1,event_kind='verify',rule_scope='fixture',rule_version='1',
                rule_digest=hashlib.sha256(b'fixture-rule').digest(),evidence_manifest=manifest,
                evidence_digest=hashlib.sha256(b'[\"{\\\"fixture\\\":\\\"prior-proof\\\"}\"]').digest(),
                verification_method='fixture',reason='synthetic prior proof',actor_id='fixture',
                authority_reference='fixture-only',recorded_at=at,valid_until=at+timedelta(hours=1)),
                ('evidence_manifest',))
    prior_proofs = snapshot(pg)[TABLES[1]]
    links = snapshot(pg)['pension_product_source_links']
    for version in (2,3):
        before = versions(pg)
        result = compare(pg,monkeypatch,lambda db:[update(db,pid)])
        assert result[0]['version']==version and result[0]['source_kind']==kind
        assert result[0]['source_history']==first['source_history']
        assert_added(pg,before,result,'update_product','2.25',prior_proofs)
    assert all(r in versions(pg) for r in old)
    assert snapshot(pg)['pension_product_source_links']==links
    before = snapshot(pg)
    with pytest.raises(PensionProductError) as err:
        run(pg,lambda db:[update(db,pid,version=2)])
    assert err.value.code=='STALE_PRODUCT_VERSION' and snapshot(pg)==before


def test_b2_03_save_selected_mixed_and_preflight(pg, monkeypatch):
    a = run(pg,lambda db:[create(db)])[0]
    b = ingest(pg,[('b.xml',xml('B',fields=tag(CURRENT,70)))])['products'][0]
    other = run(pg,lambda db:[create(db,2,'other client')])[0]
    ids = [b['product_id'],a['product_id']]
    before = versions(pg)
    result = compare(pg,monkeypatch,lambda db:selected(db,ids))
    assert [p['product_id'] for p in result]==ids and all(p['version']==2 for p in result)
    assert_added(pg,before,result,'save_selected','3.50')
    assert all(r['product_version']==1 for r in versions(pg) if r['product_id']==other['product_id'])
    for bad_ids, stale, code in [(ids,ids[1],'STALE_PRODUCT_VERSION'),
                                ([ids[0],other['product_id']],None,'PRODUCT_NOT_FOUND')]:
        state = snapshot(pg)
        with pytest.raises(PensionProductError) as err:
            run(pg,lambda db:selected(db,bad_ids,stale))
        assert err.value.code==code and snapshot(pg)==state


@pytest.mark.parametrize('branch',['create','update','selected'])
def test_b2_04_real_partial_write_rollback(pg, monkeypatch, branch):
    if branch=='create':
        action = lambda db:[create(db)]
        limit = 2
    else:
        a = run(pg,lambda db:[create(db)])[0]['product_id']
        b = ingest(pg,[('b.xml',xml('B'))])['products'][0]['product_id']
        action = (lambda db:[update(db,a)]) if branch=='update' else (lambda db:selected(db,[a,b]))
        limit = 2 if branch=='update' else 7
    before = snapshot(pg)
    original = recorder.insert
    calls = []
    def fail_after_partial(conn,table,values,json_fields=()):
        original(conn,table,values,json_fields)
        calls.append(values['source_version_id'])
        if len(calls)==limit:
            assert conn.scalar(text('SELECT count(*) FROM c03b_component_source_versions'))==len(before[TABLES[0]])+limit
            assert conn.scalar(text('SELECT count(*) FROM pension_product_audit_events'))==len(before['pension_product_audit_events'])+(2 if branch=='selected' else 1)
            # The separate connection sees only the committed pre-write state.
            assert snapshot(pg)==before
            raise RuntimeError('synthetic B2 partial evidence failure')
    monkeypatch.setattr(recorder,'insert',fail_after_partial)
    with pytest.raises(RuntimeError,match='synthetic B2 partial evidence failure'):
        run(pg,action)
    assert len(calls)==limit and snapshot(pg)==before
