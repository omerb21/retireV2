"""Isolated additive PG16 schema. No live application adapter.

Install only in an explicitly authorized local test database. No canonical FK,
no balance column, no destructive downgrade. The owner is a migration role,
never the application role. No rule registry is installed here.
"""
from sqlalchemy import text

TABLES = (
    'c03b_component_source_versions', 'c03b_verification_events',
    'c03b_result_bindings', 'c03b_result_evidence',
)
DDL = (
'''CREATE TABLE c03b_component_source_versions (
 source_version_id uuid PRIMARY KEY, client_id integer NOT NULL CHECK(client_id > 0),
 product_id varchar(64) NOT NULL, component_id varchar(64) NOT NULL,
 component_code varchar(128) NOT NULL, product_version integer NOT NULL CHECK(product_version > 0),
 source_kind varchar(32) NOT NULL CHECK(source_kind IN ('xml','manual','edit','conversion','reverse','unknown')),
 producer_kind varchar(32) NOT NULL, producer_reference varchar(128) NOT NULL,
 source_manifest jsonb NOT NULL CHECK(jsonb_typeof(source_manifest) = 'array'),
 source_set_digest bytea NOT NULL CHECK(octet_length(source_set_digest)=32),
 balance_digest bytea NOT NULL CHECK(octet_length(balance_digest)=32),
 digest_contract_version integer NOT NULL CHECK(digest_contract_version=1),
 provenance_state varchar(32) NOT NULL CHECK(provenance_state IN ('documented','unproven')),
 created_at timestamptz NOT NULL, created_by varchar(128) NOT NULL,
 UNIQUE(client_id, product_id, component_id, product_version),
 UNIQUE(source_version_id, client_id),
 CHECK(provenance_state <> 'documented' OR jsonb_array_length(source_manifest)>0)
)''',
'''CREATE INDEX c03b_source_producer_idx ON c03b_component_source_versions(client_id, producer_kind, producer_reference)''',
'''CREATE TABLE c03b_verification_events (
 event_id uuid PRIMARY KEY, source_version_id uuid NOT NULL, client_id integer NOT NULL,
 revision integer NOT NULL CHECK(revision>0), event_kind varchar(16) NOT NULL CHECK(event_kind IN ('verify','revoke')),
 previous_event_id uuid, previous_revision integer, target_verification_id uuid,
 target_kind varchar(16) CHECK(target_kind='verify'),
 rule_scope varchar(128) NOT NULL, rule_version varchar(64) NOT NULL,
 rule_digest bytea NOT NULL CHECK(octet_length(rule_digest)=32),
 evidence_manifest jsonb NOT NULL CHECK(jsonb_typeof(evidence_manifest)='array' AND jsonb_array_length(evidence_manifest)>0),
 evidence_digest bytea NOT NULL CHECK(octet_length(evidence_digest)=32),
 verification_method varchar(64) NOT NULL, reason text NOT NULL CHECK(length(reason)>0),
 actor_id varchar(128) NOT NULL, authority_reference varchar(128) NOT NULL,
 recorded_at timestamptz NOT NULL, valid_until timestamptz,
 UNIQUE(source_version_id, revision), UNIQUE(previous_event_id),
 UNIQUE(event_id, source_version_id, client_id, revision),
 UNIQUE(event_id, source_version_id, client_id, event_kind),
 FOREIGN KEY(source_version_id,client_id) REFERENCES c03b_component_source_versions(source_version_id,client_id),
 FOREIGN KEY(previous_event_id,source_version_id,client_id,previous_revision)
 REFERENCES c03b_verification_events(event_id,source_version_id,client_id,revision),
 FOREIGN KEY(target_verification_id,source_version_id,client_id,target_kind)
 REFERENCES c03b_verification_events(event_id,source_version_id,client_id,event_kind),
 CHECK((revision=1 AND previous_event_id IS NULL AND previous_revision IS NULL) OR
       (revision>1 AND previous_event_id IS NOT NULL AND previous_revision IS NOT NULL AND previous_revision=revision-1)),
 CHECK((event_kind='verify' AND target_verification_id IS NULL AND target_kind IS NULL AND valid_until IS NOT NULL AND valid_until>recorded_at) OR
       (event_kind='revoke' AND target_verification_id IS NOT NULL AND target_kind IS NOT NULL AND valid_until IS NULL AND revision>1))
)''',
'''CREATE TABLE c03b_result_bindings (
 binding_id uuid PRIMARY KEY, client_id integer NOT NULL CHECK(client_id>0),
 operation_key varchar(128) NOT NULL, result_kind varchar(64) NOT NULL, result_reference varchar(128) NOT NULL, result_version varchar(64) NOT NULL,
 input_digest bytea NOT NULL CHECK(octet_length(input_digest)=32),
 result_digest bytea NOT NULL CHECK(octet_length(result_digest)=32),
 dependency_set_digest bytea NOT NULL CHECK(octet_length(dependency_set_digest)=32),
 dependency_count integer NOT NULL CHECK(dependency_count>=0), contract_version integer NOT NULL CHECK(contract_version=1),
 accepted_at timestamptz NOT NULL,
 UNIQUE(client_id,result_kind,result_reference,result_version), UNIQUE(binding_id,client_id)
)''',
'''CREATE TABLE c03b_result_evidence (
 binding_id uuid NOT NULL, client_id integer NOT NULL, source_version_id uuid NOT NULL,
 verification_event_id uuid NOT NULL, event_kind varchar(16) NOT NULL DEFAULT 'verify' CHECK(event_kind='verify'),
 dependency_role varchar(64) NOT NULL,
 PRIMARY KEY(binding_id,source_version_id,dependency_role),
 FOREIGN KEY(binding_id,client_id) REFERENCES c03b_result_bindings(binding_id,client_id),
 FOREIGN KEY(verification_event_id,source_version_id,client_id,event_kind)
 REFERENCES c03b_verification_events(event_id,source_version_id,client_id,event_kind)
)''',
'''CREATE INDEX c03b_result_proof_idx ON c03b_result_evidence(verification_event_id)''',
'''CREATE FUNCTION c03b_reject_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'C03B evidence is append-only' USING ERRCODE='55000'; END; $$''',
'''CREATE FUNCTION c03b_check_result_count() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE expected integer; actual bigint;
BEGIN
 SELECT dependency_count INTO STRICT expected FROM c03b_result_bindings WHERE binding_id=NEW.binding_id;
 SELECT count(*) INTO actual FROM c03b_result_evidence WHERE binding_id=NEW.binding_id;
 IF actual<>expected THEN RAISE EXCEPTION 'C03B incomplete result evidence' USING ERRCODE='23514'; END IF;
 RETURN NULL;
END; $$''',
'''CREATE CONSTRAINT TRIGGER c03b_binding_complete AFTER INSERT ON c03b_result_bindings
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION c03b_check_result_count()''',
'''CREATE CONSTRAINT TRIGGER c03b_evidence_complete AFTER INSERT ON c03b_result_evidence
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION c03b_check_result_count()''',
) + tuple(f'CREATE TRIGGER c03b_immutable BEFORE UPDATE OR DELETE OR TRUNCATE ON {t} '
          'FOR EACH STATEMENT EXECUTE FUNCTION c03b_reject_mutation()' for t in TABLES)


def install(conn):
    if conn.dialect.name != 'postgresql' or conn.dialect.server_version_info[0] != 16:
        raise RuntimeError('PG16 required')
    for statement in DDL:
        conn.execute(text(statement))
    for table in TABLES:
        conn.execute(text(f'REVOKE ALL ON {table} FROM PUBLIC'))


def grant_append_only(conn, role):
    """Explicit isolated role, must not own tables or inherit owner privileges."""
    if not role.startswith('c03b551a_test_') or not role.isascii() or not role.replace('_','').isalnum():
        raise ValueError('synthetic role only')
    quoted = conn.dialect.identifier_preparer.quote(role)
    for table in TABLES:
        conn.execute(text(f'REVOKE ALL ON {table} FROM {quoted}'))
        conn.execute(text(f'GRANT SELECT, INSERT ON {table} TO {quoted}'))
