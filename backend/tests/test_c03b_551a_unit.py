"""Offline checks, no DB and no application startup."""
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
import ast
import importlib.util
import pytest
from app.services.c03b_551a_schema import DDL, TABLES
from app.services.c03b_551a_service import (digest, manifest_digest, valid_proof, Rule, Key, Source,
                                          source_values, acquire, Rejected, Harness)


def test_manifest_order_and_duplicate():
    assert manifest_digest([{'a':1},{'b':2}]) == manifest_digest([{'b':2},{'a':1}])
    with pytest.raises(Rejected,match='DUPLICATE_MANIFEST'):
        manifest_digest([{'a':1},{'a':1}])


@pytest.mark.parametrize('change', ['revoke','version','scope','digest','expired','future','missing','unapproved'])
def test_proof_rejects(change):
    now=datetime.now(timezone.utc)
    rule=Rule('scope','1',digest('rule'),approved=True)
    proof=dict(event_kind='verify',rule_scope='scope',rule_version='1',rule_digest=rule.fingerprint,
               recorded_at=now-timedelta(seconds=1),valid_until=now+timedelta(seconds=1))
    assert valid_proof(proof,rule,now)
    changes={'revoke':('event_kind','revoke'),'version':('rule_version','2'),'scope':('rule_scope','other'),
             'digest':('rule_digest',digest('other')),'expired':('valid_until',now),'future':('recorded_at',now+timedelta(seconds=1))}
    if change=='missing': proof=None
    elif change=='unapproved': rule=Rule('scope','1',digest('rule'))
    else:
        k,v=changes[change];proof[k]=v
    assert not valid_proof(proof,rule,now)


def test_source_no_balance_and_manual():
    key=Key('s',1,'p','c')
    source=Source('code',1,'manual','create','op',[{'document':'synthetic'}],digest('50'),True,False)
    v=source_values(key,source)
    assert 'balance' not in v and v['source_kind']=='manual' and v['source_manifest']==source.manifest
    assert v['balance_digest']==digest('50')


def test_lock_order_and_cross_client(monkeypatch):
    import app.services.c03b_551a_service as svc
    calls=[]
    monkeypatch.setattr(svc,'lock',lambda conn,kind,identity:calls.append((kind,identity)))
    conn=SimpleNamespace(dialect=SimpleNamespace(name='postgresql',server_version_info=(16,0)),get_isolation_level=lambda:'READ COMMITTED')
    acquire(conn,1,(Key('z',1,'p','b'),Key('a',1,'p','a')))
    assert calls==[('rule','a'),('rule','z'),('client',1),('component',[1,'p','a']),('component',[1,'p','b'])]
    with pytest.raises(Rejected,match='BAD_SCOPE'): acquire(conn,1,(Key('a',2,'p','a'),))


def test_schema_shape_and_registered_revision(monkeypatch):
    assert len(TABLES)==4
    assert sum(x.startswith('CREATE TABLE ') for x in DDL)==4
    assert 'component_code varchar(128)' in '\n'.join(DDL)
    assert not any('REFERENCES pension_' in x or 'ON DELETE CASCADE' in x for x in DDL)
    assert sum('BEFORE UPDATE OR DELETE OR TRUNCATE' in x for x in DDL)==4
    root=Path(__file__).resolve().parents[1]
    revision=root/'alembic/versions/c03b551a0553_c03b_evidence.py'
    assert not (root/'alembic/c03b_551a_pending.py').exists()
    spec=importlib.util.spec_from_file_location('revision_553',revision)
    module=importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    assert module.revision=='c03b551a0553' and module.down_revision=='a474c2d8e190'
    assert module.branch_labels is None and module.depends_on is None
    conn=object(); calls=[]
    monkeypatch.setattr(module,'op',SimpleNamespace(get_bind=lambda:conn))
    monkeypatch.setattr(module,'install',lambda bind:calls.append(bind))
    module.upgrade(); assert calls==[conn]
    with pytest.raises(RuntimeError,match='destructive downgrade forbidden'): module.downgrade()


def test_no_live_imports_in_new_modules():
    root=Path(__file__).resolve().parents[1]
    for p in (root/'app/services').glob('c03b_551a_*.py'):
        tree=ast.parse(p.read_text())
        assert not any(isinstance(n,ast.ImportFrom) and (n.module or '').startswith(('app.api','app.main','fastapi')) for n in ast.walk(tree))


def test_existing_entrypoint_has_no_551a_wiring():
    root=Path(__file__).resolve().parents[1]
    main=root/'app/main.py'
    if not main.exists(): pytest.skip('full composite checkout unavailable')
    assert 'include_router' in main.read_text()
    for p in (root/'app').rglob('*.py'):
        if p.name.startswith('c03b_551a_'): continue
        assert 'c03b_551a_' not in p.read_text(), str(p)


@pytest.fixture
def memory_harness(monkeypatch):
    """Exercise real capture/accept/history against a mock transactional store.
    No claim of database constraints or PG rollback from this fixture.
    """
    import app.services.c03b_551a_service as svc
    key=Key('s',1,'p','c'); at=datetime.now(timezone.utc)
    rule=Rule('s','1',digest('rule'),approved=True)
    source=Source('code',1,'manual','create','op',[{'document':'synthetic'}],digest('50'),True,False)
    proof=dict(event_id='proof',event_kind='verify',rule_scope='s',rule_version='1',rule_digest=rule.fingerprint,
               recorded_at=at-timedelta(seconds=1),valid_until=at+timedelta(seconds=1))
    state=SimpleNamespace(value='input',rule=rule,locked=False,wrong=False,reads=0)
    data=dict(bindings=[],evidence=[],outputs=[])
    class Conn:
        def execute(self,statement,params):
            assert 'FROM c03b_result_evidence' in str(statement)
            items=[i for i in data['evidence'] if i['binding_id']==params['b'] and i['client_id']==params['c']]
            return SimpleNamespace(mappings=lambda:SimpleNamespace(all=lambda:items))
    class Engine:
        @contextmanager
        def begin(self):
            before=deepcopy(data); state.locked=False
            try: yield Conn()
            except BaseException:
                data.clear(); data.update(before); raise
            finally: state.locked=False
    def acquire(conn,client,keys):
        assert client==1 and keys==(key,); state.locked=True
    def input_digest(conn,client,operation):
        assert state.locked and client==1 and operation=='single'
        state.reads+=1
        return digest(state.value)
    def insert(conn,table,values,json_fields=()):
        assert state.locked
        if table=='c03b_result_bindings': data['bindings'].append(dict(values))
        elif table=='c03b_result_evidence':
            data['evidence'].append(dict(values,dependency_role='wrong') if state.wrong else dict(values))
        else: raise AssertionError(table)
    def row(conn,sql,**params):
        assert 'FROM c03b_result_bindings' in sql
        return next((i for i in data['bindings'] if i['binding_id']==params['b'] and i['client_id']==params['c']),None)
    provider=SimpleNamespace(discover=lambda *a:('c03b',(key,)),source=lambda *a:source,
                             rule=lambda *a:state.rule,input_digest=input_digest)
    monkeypatch.setattr(svc,'acquire',acquire)
    monkeypatch.setattr(svc,'find_source',lambda *a:({'source_version_id':'source'},{}))
    monkeypatch.setattr(svc,'latest',lambda *a:proof)
    monkeypatch.setattr(svc,'now',lambda conn:at)
    monkeypatch.setattr(svc,'insert',insert)
    monkeypatch.setattr(svc,'row',row)
    return Harness(Engine(),provider),state,data


def test_current_input_rederived_under_lock(memory_harness):
    h,state,data=memory_harness
    captured=h.capture(1,'single',digest('input'))
    bid=h.accept(captured,'fixture','result','1',digest('output'))
    before=h.history(1,bid)
    assert h.current_result(1,bid,'single',captured.input_digest,digest('output'))
    state.value='changed'
    fresh=h.capture(1,'single',digest('changed'))
    assert fresh.uses==captured.uses and fresh.input_digest!=captured.input_digest
    with pytest.raises(Rejected,match='INPUT_CHANGED'): h.capture(1,'single',captured.input_digest)
    with pytest.raises(Rejected,match='CAPTURE_CHANGED'):
        h.accept(captured,'fixture','result','2',digest('output'))
    for claimed in (captured.input_digest,fresh.input_digest):
        with pytest.raises(Rejected,match='HISTORICAL_ONLY'):
            h.current_result(1,bid,'single',claimed,digest('output'))
    assert h.history(1,bid)==before and len(data['bindings'])==1
    assert state.reads==8


@pytest.mark.parametrize('rule,error',[(None,'RULE_UNKNOWN'),(Rule('s','1',digest('rule')),'RULE_NOT_APPROVED')])
def test_capture_requires_approved_rule(memory_harness,rule,error):
    h,state,_=memory_harness
    state.rule=rule
    with pytest.raises(Rejected,match=error): h.capture(1,'single',digest('input'))


def test_accept_checks_equal_count_wrong_digest_after_callback(memory_harness):
    h,state,data=memory_harness
    captured=h.capture(1,'single',digest('input')); state.wrong=True
    called=[]
    def write(conn,bid):
        assert len(data['evidence'])==data['bindings'][0]['dependency_count']==1
        data['outputs'].append(bid); called.append(bid)
    with pytest.raises(Rejected,match='RESULT_EVIDENCE_INCOMPLETE'):
        h.accept(captured,'fixture','result','1',digest('output'),write=write)
    assert len(called)==1 and data==dict(bindings=[],evidence=[],outputs=[])
    state.wrong=False
    bid=h.accept(captured,'fixture','result','1',digest('output'),write=write)
    assert data['outputs']==[bid] and len(h.history(1,bid)[1])==1
