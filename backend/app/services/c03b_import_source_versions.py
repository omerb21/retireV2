"""B1: immutable import provenance only; no verification or eligibility.

Called only after the canonical import has flushed its new source links, while
holding its existing client lock. Never starts or ends a transaction, and never
acquires the isolated 551-A Harness locks. PostgreSQL is the accepted evidence
store. SQLite remains the legacy non-production fixture path (no C03B schema).
"""
from collections import defaultdict
from uuid import uuid4

from sqlalchemy import inspect, select, text
from app.services.c03b_551a_service import (
    Key, Source, canonical, digest, manifest_digest, now, source_values,
)

# Keep each parameterized statement bounded, independent of the input file count.
_VERSION_INSERT_BATCH_SIZE = 250
_VERSION_COLUMNS = (
    'client_id', 'product_id', 'component_id', 'component_code', 'product_version',
    'source_kind', 'producer_kind', 'producer_reference', 'source_manifest',
    'source_set_digest', 'balance_digest', 'digest_contract_version',
    'provenance_state', 'source_version_id', 'created_at', 'created_by',
)


def _insert_version_batch(conn, rows):
    if not rows:
        return
    params = {}
    tuples = []
    for index, row in enumerate(rows):
        bindings = []
        for name in _VERSION_COLUMNS:
            key = f'{name}_{index}'
            value = row[name]
            if name == 'source_manifest':
                bindings.append(f'CAST(:{key} AS jsonb)')
                params[key] = canonical(value)
            else:
                bindings.append(f':{key}')
                params[key] = value
        tuples.append(f"({','.join(bindings)})")
    columns = ','.join(_VERSION_COLUMNS)
    # A single INSERT (not executemany): one round trip per chunk on either
    # PostgreSQL driver. No conflict suppression; any failure aborts the import.
    conn.execute(text(
        f"INSERT INTO c03b_component_source_versions ({columns}) VALUES {','.join(tuples)}"
    ), params)


def _manifest(links, code):
    """Account-level link set plus exact ordinal pointers into preserved facts.

    A single observed contributing occurrence is technical attribution only.
    No values, filenames, account references, raw XML or diagnostic payloads
    are copied. A missing/empty field, merged default zero, multiple contributors,
    or unresolved severance evidence cannot establish component provenance.
    """
    manifest = []
    contributors = 0
    unresolved = False
    for link in links:
        indices, warnings = [], []
        traced = False
        for index, fact in enumerate(link.diagnostics or []):
            if not isinstance(fact, dict):
                continue
            if fact.get('code') == 'source_xml_fact' and fact.get('component') == code:
                traced = True
                if fact.get('contributes_to_component') is True:
                    if (fact.get('presence') in ('value', 'explicit_zero')
                            and isinstance(fact.get('path'), str) and fact['path']):
                        indices.append(index)
                    else:
                        warnings.append(index)
            # Conservatively withhold attribution for any unresolved severance
            # ambiguity in this account, including account-level controls.
            if ((fact.get('code') == 'severance_source_ambiguity' and fact.get('unresolved') is True)
                    or (fact.get('code') == 'source_xml_fact'
                        and fact.get('metric_kind') == 'unmapped_severance_measure')):
                warnings.append(index)
        contributors += len(indices)
        unresolved |= bool(warnings) or not traced
        manifest.append({'source_link_id': link.source_link_id, 'checksum': link.checksum,
                         'component_fact_indices': indices, 'unresolved_fact_indices': warnings})
    return manifest, contributors == 1 and not unresolved


def _values(client_id, product, component, links, batch_identity):
    manifest, documented = _manifest(links, component.component_code)
    # Bind the exact canonical fixed-decimal value, not a reconstructed sum.
    # The hash includes identity, version and the complete account link set.
    balance_digest = digest(['c03b-import-balance-v1', client_id, product.product_id,
                             component.component_id, component.component_code, product.version,
                             format(component.balance, '.2f'), manifest_digest(manifest).hex()])
    key = Key('import-provenance', client_id, product.product_id, component.component_id)
    source = Source(component.component_code, product.version, 'xml', 'import_source_batch',
                    batch_identity, manifest, balance_digest, documented, not documented)
    return source_values(key, source)


def record_import_source_versions(db, client_id, batch_identity, linked):
    """Persist five severance component versions per written product.

    `linked` contains only the newly flushed ORM links from this operation;
    never reconstruct the active set from historical links or response JSON.
    A duplicate version is a technical integrity error, not an upsert.
    """
    from app.models.pension_product import PensionProductComponent, SEVERANCE_CODES

    if not db.in_transaction():
        raise RuntimeError('C03B_IMPORT_TRANSACTION_REQUIRED')
    conn = db.connection()
    if conn.dialect.name == 'sqlite':
        # 551-A is PG-only; preserve the existing non-production SQLite path.
        return
    if conn.dialect.name != 'postgresql' or conn.dialect.server_version_info[0] != 16:
        raise RuntimeError('C03B_IMPORT_PG16_REQUIRED')
    if not linked:
        return
    ids = [product.product_id for product, _ in linked]
    if len(set(ids)) != len(ids):
        raise RuntimeError('C03B_IMPORT_DUPLICATE_PRODUCT')
    # Use the caller's Session, in bounded batches like the canonical importer.
    components = defaultdict(list)
    for start in range(0, len(ids), 500):
        for component in db.scalars(select(PensionProductComponent).where(
                PensionProductComponent.product_id.in_(ids[start:start + 500]),
                PensionProductComponent.component_code.in_(SEVERANCE_CODES),
        ).order_by(PensionProductComponent.product_id, PensionProductComponent.component_code)
          .execution_options(populate_existing=True)):
            components[component.product_id].append(component)
    at = now(conn)
    pending = []
    for product, links in linked:
        if (not inspect(product).persistent or inspect(product).session is not db
                or product.client_id != client_id or not links or len({l.source_link_id for l in links}) != len(links)
                or len({l.checksum for l in links}) != len(links)
                or any(not inspect(l).persistent or inspect(l).session is not db
                       or l.client_id != client_id or l.product_id != product.product_id
                       or l.source_identity != product.source_identity or l.batch_identity != batch_identity
                       or not l.source_link_id or not l.checksum for l in links)):
            raise RuntimeError('C03B_IMPORT_SOURCE_MISMATCH')
        rows = components[product.product_id]
        if len(rows) != len(SEVERANCE_CODES) or {r.component_code for r in rows} != set(SEVERANCE_CODES):
            raise RuntimeError('C03B_IMPORT_COMPONENT_MISMATCH')
        for component in rows:
            values = _values(client_id, product, component, links, batch_identity)
            pending.append(dict(values, source_version_id=str(uuid4()), created_at=at,
                                created_by='producer:import_source_batch'))
            if len(pending) == _VERSION_INSERT_BATCH_SIZE:
                _insert_version_batch(conn, pending)
                pending = []
    _insert_version_batch(conn, pending)
