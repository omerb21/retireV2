"""Explicit local PG16 only. No TCP, default DSN, real clients or live startup.
Run with --noconftest and C03B_551A_PG_SOCKET, C03B_551A_PG_USER.
The fixed database c03b_551a_test must be disposable and initially empty.
"""
import os
import stat
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from threading import Event
from time import sleep
from uuid import uuid4
import pytest
from sqlalchemy import create_engine, text, URL
from sqlalchemy.exc import DBAPIError
from app.services.c03b_551a_schema import install, grant_append_only, TABLES
from app.services.c03b_551a_service import (Harness, Key, Source, Rule, Rejected, digest,
                                            acquire, lock, now, canonical, insert)

pytestmark = pytest.mark.skipif(not os.getenv('C03B_551A_PG_SOCKET'), reason='explicit local PG16 socket not supplied')
KEY=Key('synthetic-rule',1,'p','c')
KEY2=Key('synthetic-rule',1,'p','d')
OTHER=Key('synthetic-rule',2,'p','c')
EVIDENCE=[{'fixture':'positive-review'}]


class Provider:
    """Fixture state is shared by independent DB connections, not a fifth migration table."""
    def __init__(self):
        self.discovered=None
        self.seconds=120

    def discover(self,conn,client,operation):
        if self.discovered: self.discovered.set()
        if operation=='independent': return 'independent',()
        if operation=='unknown': return 'unknown',()
        if operation=='multi': return 'c03b',(KEY,KEY2)
        return 'c03b',(KEY if client==1 else OTHER,)

    def source(self,conn,key):
        data=conn.scalar(text('SELECT value FROM fixture_state WHERE key=:k'),{'k':self.source_key(key)})
        if data is None: return None
        return Source('synthetic-code',data['version'],data['kind'],'fixture',data['ref'],data['manifest'],digest(data['balance']),data['documented'],data['unresolved'])

    def rule(self,conn,scope):
        version=conn.scalar(text("SELECT value FROM fixture_state WHERE key='rule'"))
        if version not in ('v1','v2','unapproved'): return None
        return Rule(scope,version,digest(['synthetic-rule',version]),approved=version in ('v1','v2'))

    def input_digest(self,conn,client,operation):
        value=conn.scalar(text('SELECT value FROM fixture_state WHERE key=:k'),{'k':f'input:{client}:{operation}'})
        return digest(value) if value is not None else None

    def put_input(self,conn,client,operation,value):
        _,keys=self.discover(conn,client,operation)
        acquire(conn,client,keys)
        conn.execute(text('INSERT INTO fixture_state(key,value) VALUES (:k,CAST(:v AS jsonb)) ON CONFLICT(key) DO UPDATE SET value=excluded.value'),dict(k=f'input:{client}:{operation}',v=canonical(value)))

    def authority(self,conn,actor,permission):
        return 'fixture-grant:'+permission if actor=='synthetic-authorized' else None

    def valid_until(self,conn,key,actor,at):
        return at+timedelta(seconds=self.seconds)  # test timing only, no product policy

    @staticmethod
    def source_key(key): return f'{key.client}:{key.product}:{key.component}'

    def put_source(self,conn,key,**changes):
        acquire(conn,key.client,(key,))
        data=dict(version=1,kind='manual',ref='fixture-source',manifest=[{'doc':'fixture'}],balance='50.00',documented=True,unresolved=False)
        data.update(changes)
        conn.execute(text('INSERT INTO fixture_state(key,value) VALUES (:k,CAST(:v AS jsonb)) ON CONFLICT(key) DO UPDATE SET value=excluded.value'),dict(k=self.source_key(key),v=canonical(data)))

    def put_rule(self,conn,version):
        lock(conn,'rule',KEY.scope)
        conn.execute(text("INSERT INTO fixture_state(key,value) VALUES ('rule',CAST(:v AS jsonb)) ON CONFLICT(key) DO UPDATE SET value=excluded.value"),dict(v=canonical(version)))


@pytest.fixture
def pg():
    socket=Path(os.environ['C03B_551A_PG_SOCKET']).resolve(strict=True)
    assert socket.is_dir() and stat.S_ISSOCK((socket/'.s.PGSQL.5432').stat().st_mode)
    user=os.environ['C03B_551A_PG_USER']
    url=URL.create('postgresql+psycopg',username=user,database='c03b_551a_test',query={'host':str(socket),'port':'5432'})
    admin=create_engine(url,isolation_level='READ COMMITTED')
    name='c03b551a_'+uuid4().hex
    role='c03b551a_test_'+uuid4().hex
    with admin.begin() as conn:
        assert conn.dialect.server_version_info[0]==16
        assert conn.scalar(text('SELECT inet_server_addr() IS NULL'))
        assert conn.scalar(text("SELECT current_database()='c03b_551a_test'"))
        assert conn.scalar(text("SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relkind IN ('r','p')"))==0
        conn.execute(text(f'CREATE SCHEMA {name}'))
        conn.execute(text(f'CREATE ROLE {role} NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT'))
        conn.execute(text(f'GRANT USAGE ON SCHEMA {name} TO {role}'))
    engine=create_engine(url,isolation_level='READ COMMITTED',connect_args={'options':f'-csearch_path={name},pg_catalog'})
    try:
        provider=Provider()
        with engine.begin() as conn:
            install(conn)
            grant_append_only(conn,role)
            conn.execute(text('CREATE TABLE fixture_state(key text PRIMARY KEY,value jsonb NOT NULL)'))
            provider.put_rule(conn,'v1')
            # separate transactions for distinct clients; no inverted lock order
        for key in (KEY,KEY2,OTHER):
            with engine.begin() as conn: provider.put_source(conn,key)
        for client in (1,2):
            for operation in ('single','multi','independent'):
                if client==2 and operation=='multi': continue
                with engine.begin() as conn: provider.put_input(conn,client,operation,'input')
        yield engine,provider,Harness(engine,provider),role
    finally:
        engine.dispose()
        with admin.begin() as conn:
            conn.execute(text(f'DROP SCHEMA {name} CASCADE'))  # disposable test schema only
            conn.execute(text(f'DROP ROLE {role}'))
        admin.dispose()


def verify(h,key=KEY,previous=None):
    sid=h.record_source(key,'synthetic-authorized')
    eid=h.review(key,'synthetic-authorized',EVIDENCE,'fixture',expected_source_id=sid,expected_previous_id=previous)
    return sid,eid


def capture(h,client=1,operation='single'):
    return h.capture(client,operation,digest('input'))


def accept(h,c): return h.accept(c,'fixture','result','1',digest('output'))


def test_positive_history_and_revoke(pg):
    _,_,h,_=pg
    sid,eid=verify(h)
    c=capture(h); bid=accept(h,c)
    before=h.history(1,bid)
    assert h.current_result(1,bid,'single',digest('input'),digest('output'))
    h.review(KEY,'synthetic-authorized',EVIDENCE,'revoke',revoke=True,expected_source_id=sid,expected_previous_id=eid)
    with pytest.raises(Rejected,match='PROOF_NOT_CURRENT'): capture(h)
    with pytest.raises(Rejected): h.current_result(1,bid,'single',digest('input'),digest('output'))
    assert h.history(1,bid)==before
    with pytest.raises(Rejected,match='RESULT_UNKNOWN'): h.history(2,bid)


def test_unproven_wrong_authority_and_independent(pg):
    e,p,h,_=pg
    with pytest.raises(Rejected,match='SOURCE_UNRECORDED'): capture(h)
    sid=h.record_source(KEY,'synthetic-authorized')
    with pytest.raises(Rejected,match='UNAUTHORIZED'):
        h.review(KEY,'logged-in-only',EVIDENCE,'fixture',expected_source_id=sid)
    with e.begin() as conn: p.put_source(conn,KEY,unresolved=True)
    with pytest.raises(Rejected,match='UNRESOLVED_SOURCE'): capture(h)
    with pytest.raises(Rejected,match='UNRESOLVED_SOURCE'):
        h.review(KEY,'synthetic-authorized',EVIDENCE,'fixture',expected_source_id=sid)
    with pytest.raises(Rejected,match='SCOPE_UNPROVEN'): capture(h,operation='unknown')
    assert accept(h,capture(h,operation='independent'))


def test_source_change_and_reimport(pg):
    e,p,h,_=pg
    sid,eid=verify(h); c=capture(h)
    assert h.record_source(KEY,'synthetic-authorized')==sid
    with e.begin() as conn: p.put_source(conn,KEY,version=2,kind='edit',ref='edited')
    with pytest.raises(Rejected,match='SOURCE_UNRECORDED'): accept(h,c)
    sid2,eid2=verify(h)
    assert sid2!=sid and eid2!=eid
    with pytest.raises(Rejected,match='CAPTURE_CHANGED'): accept(h,c)
    with e.begin() as conn: p.put_source(conn,KEY,version=2,kind='edit',ref='different-same-amount')
    with pytest.raises(Rejected,match='SOURCE_VERSION_CONFLICT'): capture(h)


def test_two_dependencies_and_atomic_rollback(pg):
    e,_,h,_=pg
    verify(h); verify(h,KEY2)
    c=capture(h,operation='multi')
    def fail(conn,bid):
        conn.execute(text("INSERT INTO fixture_state VALUES ('output','null')"))
        raise RuntimeError('synthetic output failure')
    with pytest.raises(RuntimeError,match='synthetic output failure'):
        h.accept(c,'fixture','result','1',digest('output'),write=fail)
    with e.connect() as conn:
        assert conn.scalar(text('SELECT count(*) FROM c03b_result_bindings'))==0
        assert conn.scalar(text('SELECT count(*) FROM c03b_result_evidence'))==0
        assert conn.scalar(text("SELECT count(*) FROM fixture_state WHERE key='output'"))==0
    bid=accept(h,c)
    assert len(h.history(1,bid)[1])==2


def test_rule_replacement_while_waiting(pg):
    e,p,h,_=pg
    verify(h); c=capture(h)
    ready=Event(); p.discovered=ready
    with ThreadPoolExecutor(max_workers=1) as pool:
        with e.begin() as conn:
            p.put_rule(conn,'v2')
            future=pool.submit(accept,h,c)
            assert ready.wait(5)
            assert not future.done()
        with pytest.raises(Rejected,match='PROOF_NOT_CURRENT'): future.result(timeout=10)


def test_expiry_while_waiting(pg):
    e,p,h,_=pg
    p.seconds=3; verify(h); c=capture(h)
    ready=Event(); p.discovered=ready
    with ThreadPoolExecutor(max_workers=1) as pool:
        with e.begin() as conn:
            lock(conn,'rule',KEY.scope)
            future=pool.submit(accept,h,c)
            assert ready.wait(5)
            sleep(3.2)
            assert not future.done()
        with pytest.raises(Rejected,match='PROOF_NOT_CURRENT'): future.result(timeout=10)


def test_source_change_while_waiting(pg):
    e,p,h,_=pg
    verify(h); c=capture(h)
    ready=Event(); p.discovered=ready
    with ThreadPoolExecutor(max_workers=1) as pool:
        with e.begin() as conn:
            p.put_source(conn,KEY,version=2)
            future=pool.submit(accept,h,c)
            assert ready.wait(5)
            assert not future.done()
        with pytest.raises(Rejected,match='SOURCE_UNRECORDED'): future.result(timeout=10)


def test_competing_reviews(pg):
    _,_,h,_=pg
    sid=h.record_source(KEY,'synthetic-authorized')
    def run(): return h.review(KEY,'synthetic-authorized',EVIDENCE,'fixture',expected_source_id=sid)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures=[pool.submit(run) for _ in range(2)]
        successes=failures=0
        for f in futures:
            try: f.result(timeout=10); successes+=1
            except Rejected as exc: assert str(exc)=='REVIEW_CHANGED'; failures+=1
    assert (successes,failures)==(1,1)


def test_cross_source_and_client_fk_and_count(pg):
    e,_,h,_=pg
    sid,eid=verify(h); sid2,eid2=verify(h,KEY2); sid3,eid3=verify(h,OTHER)
    bid=accept(h,capture(h))
    for client,source,proof in [(1,sid,eid2),(1,sid3,eid3),(2,sid3,eid3)]:
        with pytest.raises(DBAPIError):
            with e.begin() as conn:
                insert(conn,'c03b_result_evidence',dict(binding_id=bid,client_id=client,source_version_id=source,verification_event_id=proof,dependency_role='wrong'))
    with pytest.raises(DBAPIError):
        with e.begin() as conn:
            insert(conn,'c03b_result_evidence',dict(binding_id=bid,client_id=1,source_version_id=sid2,verification_event_id=eid2,dependency_role='extra'))
    assert len(h.history(1,bid)[1])==1


def test_application_role_cannot_mutate(pg):
    e,_,h,role=pg
    verify(h); accept(h,capture(h))
    for table in TABLES:
        for statement in (f'DELETE FROM {table}',f'UPDATE {table} SET client_id=client_id',f'TRUNCATE {table}'):
            with pytest.raises(DBAPIError) as err:
                with e.begin() as conn:
                    conn.execute(text(f'SET LOCAL ROLE {role}'))
                    assert conn.scalar(text(f'SELECT count(*) FROM {table}'))>0
                    conn.execute(text(statement))
            assert err.value.orig.sqlstate=='42501'
    # Owner-level ordinary DML is also rejected by the immutable trigger.
    with pytest.raises(DBAPIError) as err:
        with e.begin() as conn: conn.execute(text('DELETE FROM c03b_verification_events'))
    assert err.value.orig.sqlstate=='55000'


def test_producer_and_provenance_atomic(pg):
    e,p,h,_=pg
    sid,_=verify(h)
    def conflicting_write(conn): p.put_source(conn,KEY,ref='different-same-version')
    with pytest.raises(Rejected,match='SOURCE_VERSION_CONFLICT'):
        h.record_source(KEY,'synthetic-authorized',produce=conflicting_write)
    with e.connect() as conn: assert p.source(conn,KEY).reference=='fixture-source'
    new=h.record_source(KEY,'synthetic-authorized',produce=lambda conn:p.put_source(conn,KEY,version=2,kind='reverse'))
    assert new!=sid
    with pytest.raises(Rejected,match='PROOF_NOT_CURRENT'): capture(h)


def test_revoke_while_waiting(pg):
    e,p,h,_=pg
    sid,eid=verify(h); c=capture(h)
    # Hold a successful review transaction at its final insert, before commit.
    # The service itself owns its transaction; hook only the synthetic fixture.
    entered=Event(); release=Event(); discovered=Event()
    original=p.authority
    def authority(conn,actor,permission):
        if permission=='revoke':
            entered.set()
            assert release.wait(10)
        return original(conn,actor,permission)
    p.authority=authority
    p.discovered=discovered
    with ThreadPoolExecutor(max_workers=2) as pool:
        rev=pool.submit(h.review,KEY,'synthetic-authorized',EVIDENCE,'revoke',revoke=True,expected_source_id=sid,expected_previous_id=eid)
        try:
            assert entered.wait(5)
            use=pool.submit(accept,h,c)
            assert discovered.wait(5)
            assert not use.done()
        finally:
            release.set()
        rev.result(timeout=10)
        with pytest.raises(Rejected,match='PROOF_NOT_CURRENT'): use.result(timeout=10)


def test_provider_failure_and_no_retroactive_history(pg):
    _,p,h,_=pg
    verify(h); c=capture(h); bid=accept(h,c)
    before=h.history(1,bid)
    def fail(*args): raise RuntimeError('fixture provider unavailable')
    p.rule=fail
    with pytest.raises(RuntimeError,match='provider unavailable'): capture(h)
    assert h.history(1,bid)==before
    with pytest.raises(Rejected,match='RESULT_UNKNOWN'): h.history(1,str(uuid4()))


@pytest.mark.parametrize('version,error',[('unapproved','RULE_NOT_APPROVED'),('unknown-rule','RULE_UNKNOWN')])
def test_rule_without_approval(pg,version,error):
    e,p,h,_=pg
    sid=h.record_source(KEY,'synthetic-authorized')
    with e.begin() as conn: p.put_rule(conn,version)
    with pytest.raises(Rejected,match=error):
        h.review(KEY,'synthetic-authorized',EVIDENCE,'fixture',expected_source_id=sid)
    with e.connect() as conn:
        assert conn.scalar(text('SELECT count(*) FROM c03b_verification_events'))==0
    with e.begin() as conn: p.put_rule(conn,'v1')
    verify(h); c=capture(h); bid=accept(h,c)
    with e.begin() as conn: p.put_rule(conn,version)
    with pytest.raises(Rejected,match=error): accept(h,c)
    with pytest.raises(Rejected,match=error):
        h.current_result(1,bid,'single',digest('input'),digest('output'))


def test_input_only_change(pg):
    e,p,h,_=pg
    verify(h); c=capture(h); bid=accept(h,c)
    before=h.history(1,bid)
    with e.begin() as conn: p.put_input(conn,1,'single','changed-input')
    fresh=h.capture(1,'single',digest('changed-input'))
    assert fresh.uses==c.uses and fresh.input_digest!=c.input_digest
    with pytest.raises(Rejected,match='INPUT_CHANGED'): capture(h)
    with pytest.raises(Rejected,match='CAPTURE_CHANGED'): accept(h,c)
    for claimed in (c.input_digest,fresh.input_digest):
        with pytest.raises(Rejected,match='HISTORICAL_ONLY'):
            h.current_result(1,bid,'single',claimed,digest('output'))
    assert h.history(1,bid)==before


def test_equal_count_wrong_digest_rolls_back_after_output(pg,monkeypatch):
    import app.services.c03b_551a_service as svc
    e,_,h,_=pg
    verify(h); c=capture(h)
    original=svc.insert
    def wrong_evidence(conn,table,values,json_fields=()):
        if table=='c03b_result_evidence':
            values=dict(values,dependency_role='wrong-role')  # valid FK and count, different digest
        return original(conn,table,values,json_fields)
    monkeypatch.setattr(svc,'insert',wrong_evidence)
    callback_ran=[]
    def write(conn,bid):
        conn.execute(text("INSERT INTO fixture_state VALUES ('output','null')"))
        assert conn.scalar(text('SELECT count(*) FROM c03b_result_evidence'))==1
        assert conn.scalar(text('SELECT dependency_count FROM c03b_result_bindings'))==1
        # The DB count constraints accept this set; only the service digest check rejects it.
        conn.execute(text('SET CONSTRAINTS c03b_binding_complete, c03b_evidence_complete IMMEDIATE'))
        callback_ran.append(True)
    with pytest.raises(Rejected,match='RESULT_EVIDENCE_INCOMPLETE'):
        h.accept(c,'fixture','result','1',digest('output'),write=write)
    assert callback_ran==[True]
    with e.connect() as conn:
        assert conn.scalar(text('SELECT count(*) FROM c03b_result_bindings'))==0
        assert conn.scalar(text('SELECT count(*) FROM c03b_result_evidence'))==0
        assert conn.scalar(text("SELECT count(*) FROM fixture_state WHERE key='output'"))==0
    monkeypatch.setattr(svc,'insert',original)
    assert accept(h,c)  # failed attempt did not reserve the result identity
