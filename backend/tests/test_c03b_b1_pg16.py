"""B1 integration, real canonical importer + accepted PG16 evidence schema.

No app startup, network DB URL, real customer data or migration changes.
Requires the explicit disposable local Unix socket fixture below.
"""
import hashlib
import json
import os
import stat
from pathlib import Path
from decimal import Decimal
from uuid import uuid4
from xml.etree import ElementTree as ET

import pytest
from sqlalchemy import URL, create_engine, event, select, text
from sqlalchemy.orm import Session

from app.db.base import Base, load_all_models
from app.models.client import Client
from app.models.pension_product import (PensionProduct, PensionProductComponent,
    PensionProductSourceLink, PensionProductAuditEvent, SEVERANCE_CODES)
from app.services import c03b_import_source_versions as recorder
from app.services import pension_product_import_service as importer
from app.services.c03b_551a_schema import TABLES, install
from app.services.pension_product_service import PensionProductError, delete_product, update_product
from test_recovery_pension_products import source, edit

pytestmark = pytest.mark.skipif(not os.getenv('C03B_B1_PG_SOCKET'), reason='explicit local PG16 fixture not supplied')
CANON = (PensionProduct, PensionProductComponent, PensionProductSourceLink, PensionProductAuditEvent)
ALL = tuple(m.__tablename__ for m in CANON) + TABLES
CURRENT = 'ERECH-PIDION-PITZUIM-MAASIK-NOCHECHI'
ALIAS = 'YITRAT-PITZUIM-MAASIK-NOCHECHI'
OTHER = 'TZVIRAT-PITZUIM-MAAVIDIM-KODMIM-BERETZEF-KITZBA'


@pytest.fixture
def pg():
    socket = Path(os.environ['C03B_B1_PG_SOCKET']).resolve(strict=True)
    assert socket.is_dir() and stat.S_ISSOCK((socket / '.s.PGSQL.5432').stat().st_mode)
    url = URL.create('postgresql+psycopg', username=os.environ['C03B_B1_PG_USER'],
                     database='c03b_b1_test', query={'host': str(socket), 'port': '5432'})
    admin = create_engine(url, isolation_level='READ COMMITTED')
    schema = 'c03bb1_' + uuid4().hex
    with admin.begin() as conn:
        assert conn.dialect.server_version_info[0] == 16
        assert conn.scalar(text('SELECT inet_server_addr() IS NULL'))
        assert conn.scalar(text("SELECT current_database()='c03b_b1_test'"))
        assert conn.scalar(text("SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relkind IN ('r','p')")) == 0
        conn.execute(text(f'CREATE SCHEMA {schema}'))
    engine = create_engine(url, isolation_level='READ COMMITTED',
                           connect_args={'options': f'-csearch_path={schema},pg_catalog'})
    try:
        load_all_models()
        with engine.begin() as conn:
            Base.metadata.create_all(conn, tables=[Client.__table__])
            # Unused legacy FK target only; do not run unrelated model DDL or
            # claim migration acceptance from this synthetic schema.
            conn.execute(text("CREATE TABLE m02_intake_records (intake_id varchar(64) PRIMARY KEY)"))
            Base.metadata.create_all(conn, tables=[m.__table__ for m in CANON])
            install(conn)
        with Session(engine) as db, db.begin():
            db.add_all([Client(client_id=1, display_name='synthetic one', id_number='fixture-1'),
                        Client(client_id=2, display_name='synthetic two', id_number='fixture-2')])
        yield engine
    finally:
        engine.dispose()
        with admin.begin() as conn:
            conn.execute(text(f'DROP SCHEMA {schema} CASCADE'))  # only disposable fixture schema
        admin.dispose()


def xml(account='A', statement='20260901', fields=''):
    return source(account=account, statement=statement, fields=fields)


def tag(name, value):
    return f'<{name}>{value}</{name}>'


def bulk():
    # Two accounts in one file; a second file adds a distinct fact to A.
    a = ET.fromstring(xml(fields=tag(CURRENT,50)))
    b = ET.fromstring(xml('B', fields=tag(CURRENT,70)))
    a.append(b.find('Account'))
    return [('both.xml', ET.tostring(a)), ('a-more.xml', xml(fields=tag(OTHER,20)))]


def ingest(engine, files, client=1):
    with Session(engine) as db, db.begin():
        return importer.import_source_batch(db, client, files, 'test')


def snapshot(engine):
    with engine.connect() as conn:
        return {t: conn.execute(text(f'SELECT * FROM {t} ORDER BY 1')).all() for t in ALL}


def versions(engine):
    with engine.connect() as conn:
        return conn.execute(text('SELECT * FROM c03b_component_source_versions ORDER BY product_id,product_version,component_code')).mappings().all()


def business(value):
    # Ignore generated identifiers, timestamps and timings. Source history
    # order is checked independently in each run before normalizing by checksum
    # (unique within a product). All other list orders remain significant.
    if isinstance(value, dict):
        return {k: (sorted(business(v), key=lambda item: item['checksum'])
                    if k == 'source_history' else business(v))
                for k,v in value.items() if k not in
                {'product_id','component_id','created_at','updated_at','timings_ms'}}
    if isinstance(value, list):
        return [business(v) for v in value]
    return value


def assert_history_order(db, result):
    # The canonical response contract orders history by created_at, then
    # source_link_id. UUID tie-breaks may differ across otherwise equal runs.
    for product in result['products']:
        links = db.scalars(select(PensionProductSourceLink).where(
            PensionProductSourceLink.client_id == product['client_id'],
            PensionProductSourceLink.product_id == product['product_id'],
        ).order_by(PensionProductSourceLink.created_at,
                   PensionProductSourceLink.source_link_id)).all()
        actual = [item['checksum'] for item in product['source_history']]
        assert len(actual) == len(set(actual))
        assert actual == [link.checksum for link in links]


def compare(engine, monkeypatch, files, *, expected_batches=1):
    before = snapshot(engine)
    # Same canonical importer, with only the B1 write suppressed. Roll back
    # the reference run, then run the candidate from the identical state.
    with monkeypatch.context() as patch:
        patch.setattr(recorder, 'record_import_source_versions', lambda *args: None)
        with Session(engine) as db:
            reference = importer.import_source_batch(db,1,files,'test')
            assert_history_order(db, reference)
            db.rollback()
    assert snapshot(engine) == before
    locks, writes = [], []
    def trace(conn, cursor, statement, params, context, many):
        if 'pg_advisory_xact_lock' in statement:
            locks.append(conn)
        if statement.startswith('INSERT INTO c03b_component_source_versions'):
            writes.append(conn)
    event.listen(engine,'before_cursor_execute',trace)
    try:
        candidate = ingest(engine,files)
    finally:
        event.remove(engine,'before_cursor_execute',trace)
    assert len(locks) == 1 and len(writes) == expected_batches
    assert all(connection is locks[0] for connection in writes)
    with Session(engine) as db:
        assert_history_order(db, candidate)
    assert business(candidate) == business(reference)
    return candidate


def fixture_json(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False)


def fixture_sha(value):
    return hashlib.sha256(fixture_json(value).encode('utf-8')).digest()


def occurrence(code, tag_name, account_index, value):
    # The synthetic source() fixture places these tags directly in Account.
    return (code, tag_name, f'/Root[1]/Account[{account_index}]/{tag_name}[1]', str(value))


def assert_links(engine, result, files, expected, ambiguous=()):
    # expected: account -> filename -> explicit fixture occurrences. No
    # recorder helper is an oracle for the manifest, attribution or digest.
    checksums = {name: hashlib.sha256(raw).hexdigest() for name,raw in files}
    assert {p['account_reference'] for p in result['products']} == set(expected)
    rows = versions(engine)
    with Session(engine) as db:
        for product in result['products']:
            account = product['account_reference']
            pid, version = product['product_id'], product['version']
            selected = [r for r in rows if r['product_id']==pid and r['product_version']==version]
            assert len(selected)==5 and {r['component_code'] for r in selected}==set(SEVERANCE_CODES)
            links = db.scalars(select(PensionProductSourceLink).where(
                PensionProductSourceLink.client_id==1, PensionProductSourceLink.product_id==pid,
                PensionProductSourceLink.batch_identity==result['batch_identity'])).all()
            assert len(links) == len(expected[account])
            assert {l.filename for l in links} == set(expected[account])
            components = {c.component_id:c for c in db.scalars(select(PensionProductComponent).where(PensionProductComponent.product_id==pid))}
            for r in selected:
                code = r['component_code']
                component = components[r['component_id']]
                assert r['client_id']==1 and component.component_code==code
                assert r['source_kind']=='xml' and r['producer_kind']=='import_source_batch'
                assert r['producer_reference']==result['batch_identity'] and r['digest_contract_version']==1
                manifest, amounts = [], []
                for link in links:
                    assert link.checksum == checksums[link.filename]
                    assert link.source_identity == product['source_identity']
                    occurrences = expected[account][link.filename]
                    indices = []
                    for expected_code, tag_name, path, value in occurrences:
                        if expected_code != code:
                            continue
                        matches = [i for i,fact in enumerate(link.diagnostics)
                                   if fact.get('code')=='source_xml_fact'
                                   and fact.get('component')==code
                                   and fact.get('tag')==tag_name and fact.get('path')==path
                                   and fact.get('source_value')==value
                                   and fact.get('presence')=='value'
                                   and fact.get('contributes_to_component') is True]
                        assert len(matches)==1, (account, link.filename, code, path)
                        indices.extend(matches)
                        amounts.append(Decimal(value))
                    warnings = []
                    if (account, link.filename) in ambiguous:
                        # The mixed fixture has two explicit 50 occurrences of
                        # current-employer severance, not one proven 100 fact.
                        paths = [item[2] for item in occurrences]
                        warnings = [i for i,fact in enumerate(link.diagnostics)
                                    if fact.get('code')=='severance_source_ambiguity'
                                    and fact.get('reason')=='multiple_component_contributors'
                                    and fact.get('component')==SEVERANCE_CODES[0]
                                    and fact.get('unresolved') is True
                                    and fact.get('paths')==paths]
                        assert len(warnings)==1
                    manifest.append({'source_link_id':link.source_link_id, 'checksum':checksums[link.filename],
                                     'component_fact_indices':sorted(indices), 'unresolved_fact_indices':warnings})
                assert r['source_manifest']==sorted(manifest,key=fixture_json)
                expected_balance = sum(amounts, Decimal('0.00'))
                assert component.balance == expected_balance
                assert product['components'][code] == format(expected_balance,'.2f')
                documented = len(amounts)==1 and not any(a==account for a,_ in ambiguous)
                assert r['provenance_state']==('documented' if documented else 'unproven')
                source_sha = fixture_sha(sorted(fixture_json(item) for item in manifest))
                assert r['source_set_digest']==source_sha
                assert r['balance_digest']==fixture_sha(['c03b-import-balance-v1',1,pid,
                    component.component_id,code,version,format(expected_balance,'.2f'),source_sha.hex()])
    assert all(not snapshot(engine)[t] for t in TABLES[1:])


def test_b1_01_bulk_multi_account_multi_source(pg, monkeypatch):
    files = bulk()
    result = compare(pg,monkeypatch,files)
    assert result['product_count']==2
    assert_links(pg,result,files,{
        'A': {'both.xml': [occurrence(SEVERANCE_CODES[0],CURRENT,1,50)],
              'a-more.xml': [occurrence(SEVERANCE_CODES[4],OTHER,1,20)]},
        'B': {'both.xml': [occurrence(SEVERANCE_CODES[0],CURRENT,2,70)]},
    })
    assert sorted(len(p['source_history']) for p in result['products'])==[1,2]
    assert len(versions(pg))==10
    # Same raw source in another client must create disjoint link IDs.
    other = ingest(pg,bulk(),2)
    rows = versions(pg)
    left = {m['source_link_id'] for r in rows if r['client_id']==1 for m in r['source_manifest']}
    right = {m['source_link_id'] for r in rows if r['client_id']==2 for m in r['source_manifest']}
    assert left and right and left.isdisjoint(right) and other['product_count']==2


def test_b1_02_single_and_mixed_versions_ambiguity(pg, monkeypatch):
    files = [('a.xml',xml(fields=tag(CURRENT,50)))]
    first = compare(pg,monkeypatch,files)
    assert_links(pg,first,files,{'A': {'a.xml': [occurrence(SEVERANCE_CODES[0],CURRENT,1,50)]}})
    pid = first['products'][0]['product_id']
    old = versions(pg)
    assert next(r for r in old if r['component_code']==SEVERANCE_CODES[0])['provenance_state']=='documented'
    assert all(r['provenance_state']=='unproven' for r in old if r['component_code']!=SEVERANCE_CODES[0])
    files = [('new-a.xml',xml(statement='20261001',fields=tag(CURRENT,50)+tag(ALIAS,50))),('b.xml',xml('B'))]
    result = compare(pg, monkeypatch, files, expected_batches=2)
    assert_links(pg,result,files,{
        'A': {'new-a.xml': [occurrence(SEVERANCE_CODES[0],CURRENT,1,50),
                            occurrence(SEVERANCE_CODES[0],ALIAS,1,50)]},
        'B': {'b.xml': []},
    }, ambiguous={('A','new-a.xml')})
    rows = versions(pg)
    assert len(rows)==15 and all(r in rows for r in old)
    updated = next(p for p in result['products'] if p['product_id']==pid)
    assert updated['version']==2 and updated['components'][SEVERANCE_CODES[0]]=='100.00'
    assert all(r['provenance_state']=='unproven' for r in rows if r['product_id']==pid and r['product_version']==2)
    # B2 records the manual edit, not another B1 XML source version.
    with Session(pg) as db, db.begin():
        p = db.get(PensionProduct,pid)
        update_product(db,1,pid,edit(p),'test')
    after = versions(pg)
    assert all(r in after for r in rows) and len(after)==len(rows)+5
    added = [r for r in after if r not in rows]
    assert {r['component_code'] for r in added}==set(SEVERANCE_CODES)
    assert all(r['product_id']==pid and r['product_version']==3
               and r['source_kind']=='edit' and r['provenance_state']=='unproven'
               and r['source_manifest']==[] for r in added)


def test_b1_03_replay_legacy_overlap_delete(pg, monkeypatch):
    legacy = [('legacy.xml',xml('legacy'))]
    with monkeypatch.context() as patch:
        patch.setattr(recorder,'record_import_source_versions',lambda *args:None)
        ingest(pg,legacy)
    before = snapshot(pg)
    ingest(pg,legacy)
    assert snapshot(pg)==before and not versions(pg)
    files = bulk()
    result = ingest(pg,files)
    before = snapshot(pg)
    ingest(pg,list(reversed(files)))
    assert snapshot(pg)==before
    with pytest.raises(PensionProductError) as error:
        ingest(pg,files[:1])
    assert error.value.code=='PARTIAL_OVERLAP_SOURCE_BATCH' and snapshot(pg)==before
    p = result['products'][0]
    old = versions(pg)
    with Session(pg) as db, db.begin():
        delete_product(db,1,p['product_id'],p['version'],'test')
    assert versions(pg)==old
    before = snapshot(pg)
    with pytest.raises(PensionProductError) as error:
        ingest(pg,files)
    assert error.value.code=='DELETED_SOURCE_PRODUCT' and snapshot(pg)==before


@pytest.mark.parametrize('branch',['bulk','mixed'])
def test_b1_04_real_partial_write_rollback(pg, monkeypatch, branch):
    files = bulk()
    if branch=='mixed':
        ingest(pg,[('old.xml',xml(fields=tag(CURRENT,10)))])
        files = [('new.xml',xml(statement='20261001',fields=tag(CURRENT,20))),('b.xml',xml('B'))]
    before = snapshot(pg)
    # Force batches of two rows. The mixed path writes its two products in
    # separate phases; wait until both phases have written before injecting.
    target = 2 if branch == 'bulk' else 7
    monkeypatch.setattr(recorder, '_VERSION_INSERT_BATCH_SIZE', 2)
    original = recorder._insert_version_batch
    written = []

    def fail_after_write(conn, rows):
        original(conn, rows)
        written.extend(rows)
        if len(written) == target:
            assert conn.scalar(text('SELECT count(*) FROM c03b_component_source_versions')) == len(before[TABLES[0]]) + target
            assert snapshot(pg) == before
            raise RuntimeError('synthetic partial evidence failure')

    monkeypatch.setattr(recorder, '_insert_version_batch', fail_after_write)
    with pytest.raises(RuntimeError, match='synthetic partial evidence failure'):
        ingest(pg, files)
    assert len(written) == target and snapshot(pg) == before


def test_b1_05_duplicate_row_in_second_batch_rolls_back_everything(pg, monkeypatch):
    """A database uniqueness error must not be swallowed or partially committed."""
    from sqlalchemy.exc import IntegrityError

    before = snapshot(pg)
    original = recorder._insert_version_batch
    monkeypatch.setattr(recorder, '_VERSION_INSERT_BATCH_SIZE', 3)
    first_row = None

    def inject_duplicate(conn, rows):
        nonlocal first_row
        if first_row is None:
            first_row = dict(rows[0])
            return original(conn, rows)
        assert conn.scalar(text('SELECT count(*) FROM c03b_component_source_versions')) == 3
        return original(conn, [*rows, first_row])

    monkeypatch.setattr(recorder, '_insert_version_batch', inject_duplicate)
    with pytest.raises(IntegrityError):
        ingest(pg, bulk())
    assert snapshot(pg) == before
