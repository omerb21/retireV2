"""551-A isolated persistence harness. No live adapter, route, financial rule or balance.
Provider contract: discover returns complete server-owned dependency keys; read
returns current facts after locks; input_digest derives the current input from
fixture state after locks; every synthetic writer uses the same locks.
No claim that these locks cover existing application producers (551-B).
"""
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
import json
from uuid import uuid4
from sqlalchemy import text


class Rejected(RuntimeError):
    pass


def require(ok, code):
    if not ok:
        raise Rejected(code)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)


def digest(value):
    return sha256(canonical(value).encode()).digest()


def manifest_digest(items):
    require(isinstance(items, list) and all(isinstance(x, dict) and x for x in items), 'BAD_MANIFEST')
    ordered = sorted(canonical(x) for x in items)
    require(len(set(ordered)) == len(ordered), 'DUPLICATE_MANIFEST')
    return digest(ordered)


@dataclass(frozen=True, order=True)
class Key:
    scope: str
    client: int
    product: str
    component: str
    role: str = 'balance'


@dataclass(frozen=True)
class Rule:
    scope: str
    version: str
    fingerprint: bytes
    approved: bool = False


@dataclass(frozen=True)
class Source:
    code: str
    version: int
    kind: str
    producer: str
    reference: str
    manifest: list
    balance_digest: bytes
    documented: bool
    unresolved: bool


@dataclass(frozen=True)
class Use:
    key: Key
    source_id: str
    proof_id: str


@dataclass(frozen=True)
class Capture:
    client: int
    operation: str
    uses: tuple[Use, ...]
    input_digest: bytes


def lock(conn, kind, identity):
    # Stable namespace; not the canonical application lock. Collisions only serialize.
    key = int.from_bytes(digest(['c03b551a', kind, identity])[:8], 'big', signed=True)
    conn.execute(text('SELECT pg_advisory_xact_lock(:k)'), {'k': key})


def acquire(conn, client, keys):
    require(conn.dialect.name == 'postgresql' and conn.dialect.server_version_info[0] == 16, 'PG16_REQUIRED')
    require(conn.get_isolation_level() == 'READ COMMITTED', 'READ_COMMITTED_REQUIRED')
    require(client > 0 and all(k.client == client and k.scope and k.product and k.component and k.role for k in keys), 'BAD_SCOPE')
    require(len(set(keys)) == len(keys), 'DUPLICATE_DEPENDENCY')
    for scope in sorted({k.scope for k in keys}):
        lock(conn, 'rule', scope)
    lock(conn, 'client', client)
    for product, component in sorted({(k.product,k.component) for k in keys}):
        lock(conn, 'component', [client, product, component])


def now(conn):
    return conn.scalar(text('SELECT clock_timestamp()'))


def row(conn, sql, **params):
    return conn.execute(text(sql), params).mappings().one_or_none()


def insert(conn, table, values, json_fields=()):
    # Table/column names are fixed internal literals, never request values.
    cols = ','.join(values)
    args = ','.join(f'CAST(:{k} AS jsonb)' if k in json_fields else f':{k}' for k in values)
    params = {k: canonical(v) if k in json_fields else v for k,v in values.items()}
    conn.execute(text(f'INSERT INTO {table} ({cols}) VALUES ({args})'), params)


def source_values(key, source):
    require(source.version > 0 and len(source.balance_digest)==32 and bool(source.code), 'BAD_SOURCE')
    require(not source.documented or bool(source.manifest), 'MISSING_SOURCE')
    return dict(client_id=key.client, product_id=key.product, component_id=key.component,
                component_code=source.code, product_version=source.version, source_kind=source.kind,
                producer_kind=source.producer, producer_reference=source.reference,
                source_manifest=sorted(source.manifest,key=canonical), source_set_digest=manifest_digest(source.manifest),
                balance_digest=source.balance_digest, digest_contract_version=1,
                provenance_state='documented' if source.documented else 'unproven')


def find_source(conn, key, source):
    values = source_values(key, source)
    existing = row(conn, '''SELECT * FROM c03b_component_source_versions WHERE client_id=:c
      AND product_id=:p AND component_id=:i AND product_version=:v''',
      c=key.client,p=key.product,i=key.component,v=source.version)
    if existing:
        require(all(existing[k]==v for k,v in values.items()), 'SOURCE_VERSION_CONFLICT')
    return existing, values


def latest(conn, source_id):
    return row(conn, '''SELECT * FROM c03b_verification_events WHERE source_version_id=:s
                        ORDER BY revision DESC LIMIT 1''', s=source_id)


def valid_proof(event, rule, at):
    return bool(rule.approved is True and event and event['event_kind']=='verify' and event['rule_scope']==rule.scope
                and event['rule_version']==rule.version and event['rule_digest']==rule.fingerprint
                and event['recorded_at']<=at<event['valid_until'])


def use_manifest(uses):
    return [{'source':u.source_id,'proof':u.proof_id,'role':u.key.role} for u in uses]


class Harness:
    """Synthetic-only adapter; engine owns transaction, errors roll back all writes.
    provider methods are trusted fixture callbacks, not payloads or authorization.
    No provider implementation in application modules.
    """
    def __init__(self, engine, provider):
        self.engine, self.provider = engine, provider

    def _source(self, conn, key):
        source = self.provider.source(conn,key)
        require(isinstance(source, Source), 'SOURCE_UNKNOWN')
        return source

    def _rule(self, conn, key):
        rule = self.provider.rule(conn,key.scope)
        require(isinstance(rule, Rule) and rule.scope==key.scope and bool(rule.version) and len(rule.fingerprint)==32, 'RULE_UNKNOWN')
        require(rule.approved is True, 'RULE_NOT_APPROVED')
        return rule

    def record_source(self, key, actor, produce=None):
        with self.engine.begin() as conn:
            acquire(conn,key.client,(key,))
            require(self.provider.authority(conn,actor,'produce'), 'UNAUTHORIZED')
            if produce is not None:
                produce(conn)  # synthetic producer write in the same transaction
            source = self._source(conn,key)
            existing, values = find_source(conn,key,source)
            if existing:
                return str(existing['source_version_id'])
            sid = str(uuid4())
            insert(conn,'c03b_component_source_versions',dict(values,source_version_id=sid,
                   created_at=now(conn),created_by=actor),('source_manifest',))
            return sid

    def review(self, key, actor, evidence, reason, *, revoke=False, expected_source_id, expected_previous_id=None):
        with self.engine.begin() as conn:
            acquire(conn,key.client,(key,))
            auth = self.provider.authority(conn,actor,'revoke' if revoke else 'verify')
            require(isinstance(auth,str) and bool(auth), 'UNAUTHORIZED')
            source = self._source(conn,key)
            stored,_ = find_source(conn,key,source)
            require(stored and str(stored['source_version_id'])==expected_source_id,'SOURCE_CHANGED')
            previous = latest(conn,expected_source_id)
            require((str(previous['event_id']) if previous else None)==expected_previous_id,'REVIEW_CHANGED')
            at = now(conn)
            if revoke:
                require(previous and previous['event_kind']=='verify','NO_ACTIVE_PROOF')
                rule = Rule(previous['rule_scope'],previous['rule_version'],previous['rule_digest'])
                until = None
            else:
                require(source.documented and not source.unresolved,'UNRESOLVED_SOURCE')
                rule = self._rule(conn,key)
                until = self.provider.valid_until(conn,key,actor,at)
                require(isinstance(until,datetime) and until.tzinfo is not None and until>at,'INVALID_VALIDITY')
            require(bool(evidence) and bool(reason),'MISSING_EVIDENCE')
            eid = str(uuid4())
            insert(conn,'c03b_verification_events',dict(event_id=eid,source_version_id=expected_source_id,
                   client_id=key.client,revision=previous['revision']+1 if previous else 1,
                   event_kind='revoke' if revoke else 'verify',previous_event_id=expected_previous_id,
                   previous_revision=previous['revision'] if previous else None,
                   target_verification_id=expected_previous_id if revoke else None,target_kind='verify' if revoke else None,
                   rule_scope=rule.scope,rule_version=rule.version,rule_digest=rule.fingerprint,
                   evidence_manifest=evidence,evidence_digest=manifest_digest(evidence),verification_method='synthetic',
                   reason=reason,actor_id=actor,authority_reference=auth,recorded_at=at,valid_until=until),('evidence_manifest',))
            return eid

    def _capture(self, conn, client, operation):
        scope, keys = self.provider.discover(conn,client,operation)
        keys = tuple(sorted(keys))
        require((scope=='independent' and not keys) or (scope=='c03b' and bool(keys)), 'SCOPE_UNPROVEN')
        acquire(conn,client,keys)
        scope2, keys2 = self.provider.discover(conn,client,operation)
        require(scope2==scope and tuple(sorted(keys2))==keys,'DEPENDENCIES_CHANGED')
        # Read all authoritative facts under locks; sample DB time afterwards.
        facts=[]
        for key in keys:
            source=self._source(conn,key)
            require(source.documented and not source.unresolved,'UNRESOLVED_SOURCE')
            stored,_=find_source(conn,key,source)
            require(stored,'SOURCE_UNRECORDED')
            proof=latest(conn,stored['source_version_id'])
            facts.append((key,stored,proof,self._rule(conn,key)))
        input_digest=self.provider.input_digest(conn,client,operation)
        require(isinstance(input_digest,bytes) and len(input_digest)==32,'BAD_INPUT_DIGEST')
        at=now(conn)
        uses=[]
        for key,stored,proof,rule in facts:
            require(valid_proof(proof,rule,at),'PROOF_NOT_CURRENT')
            uses.append(Use(key,str(stored['source_version_id']),str(proof['event_id'])))
        return Capture(client,operation,tuple(uses),input_digest),at

    def capture(self,client,operation,input_digest):
        with self.engine.begin() as conn:
            captured,_=self._capture(conn,client,operation)
            require(captured.input_digest==input_digest,'INPUT_CHANGED')
            return captured

    def accept(self, captured, result_kind, result_reference, result_version, result_digest, write=None):
        require(len(result_digest)==32,'BAD_RESULT_DIGEST')
        with self.engine.begin() as conn:
            current,at=self._capture(conn,captured.client,captured.operation)
            require(current==captured,'CAPTURE_CHANGED')
            bid=str(uuid4())
            manifest=use_manifest(current.uses)
            insert(conn,'c03b_result_bindings',dict(binding_id=bid,client_id=current.client,
                   operation_key=current.operation,result_kind=result_kind,result_reference=result_reference,result_version=result_version,
                   input_digest=current.input_digest,result_digest=result_digest,dependency_set_digest=manifest_digest(manifest),
                   dependency_count=len(manifest),contract_version=1,accepted_at=at))
            for use in current.uses:
                insert(conn,'c03b_result_evidence',dict(binding_id=bid,client_id=current.client,
                       source_version_id=use.source_id,verification_event_id=use.proof_id,dependency_role=use.key.role))
            if write is not None:
                write(conn,bid)  # fixture output only; same transaction, no external publication
            # Count is also enforced by a deferred DB constraint; digest is
            # checked here against persisted evidence before the transaction commits.
            self._history(conn,current.client,bid)
            return bid

    def history(self,client,binding_id):
        with self.engine.begin() as conn:
            return self._history(conn,client,binding_id)

    def _history(self,conn,client,binding_id):
        binding=row(conn,'SELECT * FROM c03b_result_bindings WHERE client_id=:c AND binding_id=:b',c=client,b=binding_id)
        require(binding,'RESULT_UNKNOWN')
        items=conn.execute(text('SELECT * FROM c03b_result_evidence WHERE binding_id=:b AND client_id=:c'),dict(b=binding_id,c=client)).mappings().all()
        manifest=[dict(source=str(i['source_version_id']),proof=str(i['verification_event_id']),role=i['dependency_role']) for i in items]
        require(len(items)==binding['dependency_count'] and manifest_digest(manifest)==binding['dependency_set_digest'],'RESULT_EVIDENCE_INCOMPLETE')
        return dict(binding),manifest

    def current_result(self,client,binding_id,operation,input_digest,result_digest):
        with self.engine.begin() as conn:
            current,_=self._capture(conn,client,operation)
            binding,manifest=self._history(conn,client,binding_id)
            require(binding['operation_key']==operation and binding['input_digest']==current.input_digest==input_digest and binding['result_digest']==result_digest
                    and manifest_digest(use_manifest(current.uses))==manifest_digest(manifest),'HISTORICAL_ONLY')
            return binding
