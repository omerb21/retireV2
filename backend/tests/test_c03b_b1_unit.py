"""Pure B1 evidence tests; no database or application startup."""
from decimal import Decimal
from types import SimpleNamespace as NS

import pytest
from app.services.c03b_import_source_versions import _manifest, _values
from app.services.c03b_551a_service import manifest_digest

CODE = 'synthetic-component'


def fact(presence='value', **changes):
    return dict(dict(code='source_xml_fact', component=CODE, presence=presence,
                     contributes_to_component=presence in ('value', 'explicit_zero'),
                     path='/Root[1]/Account[1]/Field[1]', source_value='SECRET-FIXTURE'), **changes)


def link(identity, *facts):
    return NS(source_link_id=identity, checksum=identity * 64, diagnostics=list(facts),
              raw_content=b'not copied', filename='not copied', source_identity='not copied')


@pytest.mark.parametrize('facts,documented', [
    ([fact()], True), ([fact('explicit_zero')], True), ([fact('missing')], False),
    ([fact('empty')], False), ([], False), ([fact(), fact()], False),
    ([fact(), fact(path=None)], False),
    ([fact(), dict(code='severance_source_ambiguity', unresolved=True, component=None)], False),
    ([fact(), dict(code='source_xml_fact', metric_kind='unmapped_severance_measure')], False),
])
def test_attribution(facts, documented):
    manifest, actual = _manifest([link('a', *facts)], CODE)
    assert actual is documented
    assert set(manifest[0]) == {'source_link_id', 'checksum', 'component_fact_indices', 'unresolved_fact_indices'}
    assert 'SECRET-FIXTURE' not in str(manifest)
    assert 'not copied' not in str(manifest)


def test_cross_file_contributors_and_missing_trace():
    assert _manifest([link('a', fact()), link('b', fact())], CODE)[1] is False
    assert _manifest([link('a', fact()), link('b')], CODE)[1] is False
    manifest, documented = _manifest([link('a', fact()), link('b', fact('missing'))], CODE)
    assert documented and manifest[0]['component_fact_indices'] == [0]
    assert manifest[1]['component_fact_indices'] == []


def test_fingerprint_exact_identity_version_balance_and_link_set():
    product = NS(product_id='p', version=1)
    component = NS(component_id='c', component_code=CODE, balance=Decimal('999999999999999999.99'))
    a, b = link('a', fact()), link('b', fact('missing'))
    first = _values(1, product, component, [a,b], 'batch')
    assert first == _values(1, product, component, [b,a], 'batch')
    assert first['source_set_digest'] == manifest_digest(first['source_manifest'])
    assert first['provenance_state'] == 'documented' and 'balance' not in first
    for client, p, c, links in [
        (2, product, component, [a,b]), (1, NS(product_id='p',version=2), component,[a,b]),
        (1, NS(product_id='other',version=1),component,[a,b]),
        (1, product, NS(component_id='other',component_code=CODE,balance=component.balance),[a,b]),
        (1, product, NS(component_id='c',component_code=CODE,balance=Decimal('999999999999999999.98')),[a,b]),
        (1, product, component, [a]),
    ]:
        assert _values(client,p,c,links,'batch')['balance_digest'] != first['balance_digest']



def test_fixed_fingerprint_vector():
    # Expected manifest is handwritten. SHA-256 constants were calculated
    # independently with hashlib over the compact sorted-key JSON strings:
    # source = JSON array of the two canonical manifest entry JSON strings;
    # balance = JSON array [domain, client, product, component, code, version,
    # exact decimal string, source SHA hex]. No application helper computed
    # either expected constant.
    a = link('a', {'code':'unrelated'}, fact())
    b = link('b', fact('missing'))
    result = _values(1, NS(product_id='p',version=3),
                     NS(component_id='c',component_code=CODE,balance=Decimal('999999999999999999.99')),
                     [b,a], 'batch')
    assert result['source_manifest'] == [
        {'checksum':'a'*64,'source_link_id':'a','component_fact_indices':[1],'unresolved_fact_indices':[]},
        {'checksum':'b'*64,'source_link_id':'b','component_fact_indices':[],'unresolved_fact_indices':[]},
    ]
    assert result['source_set_digest'].hex() == '93655cc99150db3f15ee0950024f8248b7e377f69163f7c00d43ab6d407a5c5d'
    assert result['balance_digest'].hex() == '044fa7d0c2dbf447ff91b3d098616822db5fc0df17530b1d4dc6a9f71accb6f5'
    assert result['provenance_state'] == 'documented'

@pytest.fixture
def adapter_fixture(monkeypatch):
    """Exercise the adapter with mocked DB I/O, not a PG transaction proof."""
    import sys
    from types import ModuleType
    from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
    from app.services import c03b_import_source_versions as svc

    class Base(DeclarativeBase):
        pass

    class Component(Base):
        __tablename__ = 'fixture_component'
        component_id: Mapped[str] = mapped_column(primary_key=True)
        product_id: Mapped[str]
        component_code: Mapped[str]

    codes = tuple(f'code-{i}' for i in range(5))
    model = ModuleType('app.models.pension_product')
    model.PensionProductComponent, model.SEVERANCE_CODES = Component, codes
    monkeypatch.setitem(sys.modules, model.__name__, model)
    rows = [NS(product_id='p', component_id=f'c{i}', component_code=code, balance=Decimal('0.00')) for i,code in enumerate(codes)]
    conn = NS(dialect=NS(name='postgresql',server_version_info=(16,)))
    # No begin/commit/rollback or engine on these mocks: adapter must not use them.
    db = NS(in_transaction=lambda: True, connection=lambda: conn, scalars=lambda query: rows)
    product = NS(product_id='p', client_id=1, source_identity='account', version=1)
    source = NS(source_link_id='l', checksum='a'*64, diagnostics=[], client_id=1,
                product_id='p', source_identity='account', batch_identity='batch')
    monkeypatch.setattr(svc,'inspect',lambda obj:NS(persistent=True,session=db))
    monkeypatch.setattr(svc,'now',lambda connection:'db-time')
    calls = []
    monkeypatch.setattr(svc, '_insert_version_batch', lambda conn, rows: calls.append((conn, rows)) if rows else None)
    return svc,db,conn,product,source,calls


def test_adapter_uses_only_caller_connection(adapter_fixture):
    svc,db,conn,p,l,calls = adapter_fixture
    svc.record_import_source_versions(db,1,'batch',[(p,[l])])
    assert len(calls) == 1
    actual_conn, rows = calls[0]
    assert actual_conn is conn and len(rows) == 5
    assert all(row['provenance_state'] == 'unproven' and row['created_at'] == 'db-time' for row in rows)
    assert len({row['component_id'] for row in rows}) == 5


def test_adapter_chunks_without_dropping_a_remainder(adapter_fixture, monkeypatch):
    svc, db, conn, p, l, calls = adapter_fixture
    monkeypatch.setattr(svc, '_VERSION_INSERT_BATCH_SIZE', 2)
    svc.record_import_source_versions(db, 1, 'batch', [(p, [l])])
    assert [len(rows) for _, rows in calls] == [2, 2, 1]
    assert all(actual_conn is conn for actual_conn, _ in calls)
    assert len({row['source_version_id'] for _, rows in calls for row in rows}) == 5


@pytest.mark.parametrize('field,value',[('client_id',2),('product_id','other'),('batch_identity','old'),('source_identity','other')])
def test_adapter_rejects_mismatched_link(adapter_fixture,field,value):
    svc,db,conn,p,l,calls = adapter_fixture
    setattr(l,field,value)
    with pytest.raises(RuntimeError,match='SOURCE_MISMATCH'):
        svc.record_import_source_versions(db,1,'batch',[(p,[l])])
    assert not calls


def test_adapter_requires_existing_transaction(adapter_fixture):
    svc,db,conn,p,l,calls = adapter_fixture
    db.in_transaction=lambda:False
    with pytest.raises(RuntimeError,match='TRANSACTION_REQUIRED'):
        svc.record_import_source_versions(db,1,'batch',[(p,[l])])
    assert not calls
