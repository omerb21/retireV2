"""B2 isolated value/adapter tests. Mock I/O is not PG16 acceptance."""
from decimal import Decimal
from types import ModuleType, SimpleNamespace as NS
import sys

import pytest
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from app.services import c03b_manual_source_versions as svc


def test_independent_fixed_digest_vector():
    # Independently computed SHA256 of literal compact JSON [] and the
    # manual balance array, not via the application digest helper.
    p = NS(product_id='p', version=3, source_kind='imported', source_identity='old-xml')
    c = NS(component_id='c', component_code='synthetic', balance=Decimal('999999999999999999.99'))
    r = svc._values(1, p, c, 'update_product')
    assert r == dict(client_id=1, product_id='p', component_id='c', component_code='synthetic',
                     product_version=3, source_kind='edit', producer_kind='update_product',
                     producer_reference='p:3', source_manifest=[], digest_contract_version=1,
                     provenance_state='unproven',
                     source_set_digest=bytes.fromhex('4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945'),
                     balance_digest=bytes.fromhex('f68ac013414af831b54f1bc4bc1ee432b6bfd1bb0ef9c978a2f7f7270e94b04d'))
    assert svc._values(1, NS(product_id='p',version=4), c, 'update_product')['balance_digest'] != r['balance_digest']
    assert svc._values(2, p, c, 'update_product')['balance_digest'] != r['balance_digest']
    assert svc._values(1, p, NS(component_id='c',component_code='synthetic',balance=Decimal('999999999999999999.98')), 'update_product')['balance_digest'] != r['balance_digest']


@pytest.fixture
def adapter(monkeypatch):
    class Base(DeclarativeBase):
        pass
    class Component(Base):
        __tablename__ = 'fixture_b2_component'
        component_id: Mapped[str] = mapped_column(primary_key=True)
        product_id: Mapped[str]
        component_code: Mapped[str]
    codes = tuple(f'code-{i}' for i in range(5))
    model = ModuleType('app.models.pension_product')
    model.PensionProductComponent, model.SEVERANCE_CODES = Component, codes
    monkeypatch.setitem(sys.modules, model.__name__, model)
    products = [NS(product_id='p', client_id=1, version=1, source_kind='manual'),
                NS(product_id='q', client_id=1, version=2, source_kind='imported')]
    rows = [NS(product_id=p.product_id, component_id=f'{p.product_id}-{i}', component_code=code,
               balance=Decimal('0.00')) for p in products for i,code in enumerate(codes)]
    conn = NS(dialect=NS(name='postgresql', server_version_info=(16,)))
    calls, flushes = [], []
    # No begin/commit/rollback or engine on the mock.
    db = NS(in_transaction=lambda: True, connection=lambda: conn,
            flush=lambda: flushes.append(True), scalars=lambda query: rows)
    monkeypatch.setattr(svc, 'inspect', lambda obj: NS(persistent=True, session=db))
    monkeypatch.setattr(svc, 'now', lambda c: 'db-time')
    monkeypatch.setattr(svc, 'insert', lambda *args: calls.append(args))
    return db, conn, products, rows, calls, flushes


@pytest.mark.parametrize('producer,kind,n', [('create_product','manual',1),('update_product','edit',1),('save_selected','edit',2)])
def test_adapter_caller_only_and_unproven(adapter, producer, kind, n):
    db, conn, products, rows, calls, flushes = adapter
    if producer != 'create_product':
        products[0].version = 2
    svc.record_manual_source_versions(db, 1, products[:n], producer)
    assert len(calls) == n*5 and flushes == [True]
    assert len({c[2]['source_version_id'] for c in calls}) == n*5
    for c in calls:
        assert c[0] is conn and c[1] == 'c03b_component_source_versions' and c[3] == ('source_manifest',)
        r = c[2]
        assert r['source_kind'] == kind and r['producer_kind'] == producer
        assert r['source_manifest'] == [] and r['provenance_state'] == 'unproven'
        assert r['created_at'] == 'db-time' and 'balance' not in r
        assert r['producer_reference'] == f"{r['product_id']}:{r['product_version']}"
    assert {c[2]['product_id'] for c in calls} == {p.product_id for p in products[:n]}


@pytest.mark.parametrize('case,reason', [('no_tx','TRANSACTION_REQUIRED'),('pg15','PG16_REQUIRED'),
    ('unknown','PRODUCER_INVALID'),('duplicate','PRODUCT_SET_INVALID'),('other_client','PRODUCT_MISMATCH'),
    ('wrong_kind','PRODUCT_MISMATCH'),('wrong_version','PRODUCT_MISMATCH'),('missing_component','COMPONENT_MISMATCH')])
def test_adapter_rejects_invalid_input(adapter, case, reason):
    db, conn, products, rows, calls, _ = adapter
    selected, producer = products[:1], 'create_product'
    if case == 'no_tx': db.in_transaction = lambda: False
    if case == 'pg15': conn.dialect.server_version_info = (15,)
    if case == 'unknown': producer = 'import_source_batch'
    if case == 'duplicate': selected *= 2
    if case == 'other_client': products[0].client_id = 2
    if case == 'wrong_kind': products[0].source_kind = 'imported'
    if case == 'wrong_version': products[0].version = 2
    if case == 'missing_component': rows.pop(0)
    with pytest.raises(RuntimeError, match=reason):
        svc.record_manual_source_versions(db, 1, selected, producer)
    assert not calls


def test_sqlite_legacy_no_evidence(adapter):
    db, conn, products, rows, calls, flushes = adapter
    conn.dialect.name = 'sqlite'
    svc.record_manual_source_versions(db, 1, products[:1], 'create_product')
    assert not calls and not flushes


def test_insert_failure_propagates_without_own_transaction(adapter, monkeypatch):
    db, conn, products, rows, calls, _ = adapter
    def fail(*args):
        calls.append(args)
        if len(calls) == 2:
            raise RuntimeError('synthetic write failure')
    monkeypatch.setattr(svc, 'insert', fail)
    with pytest.raises(RuntimeError, match='synthetic write failure'):
        svc.record_manual_source_versions(db, 1, products[:1], 'create_product')
    assert len(calls) == 2
