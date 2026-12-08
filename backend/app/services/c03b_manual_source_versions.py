"""B2 technical provenance for canonical manual writes only.

The caller holds the canonical client lock and owns the transaction. An empty
source manifest means no attributed economic source, not a verified zero.
No previous source, XML, verification or result binding is consulted.
"""
from collections import defaultdict
from uuid import uuid4

from sqlalchemy import inspect, select
from app.services.c03b_551a_service import Key, Source, digest, insert, manifest_digest, now, source_values


KINDS = {'create_product': 'manual', 'update_product': 'edit', 'save_selected': 'edit'}


def _values(client_id, product, component, producer):
    kind = KINDS[producer]
    manifest = []
    reference = f'{product.product_id}:{product.version}'
    balance_digest = digest(['c03b-manual-balance-v1', client_id, product.product_id,
                             component.component_id, component.component_code, product.version,
                             format(component.balance, '.2f'), manifest_digest(manifest).hex(),
                             kind, producer, reference])
    key = Key('manual-provenance', client_id, product.product_id, component.component_id)
    source = Source(component.component_code, product.version, kind, producer,
                    reference, manifest, balance_digest, False, True)
    return source_values(key, source)


def record_manual_source_versions(db, client_id, products, producer):
    """Append five unproven versions per product written by this operation."""
    from app.models.pension_product import PensionProductComponent, SEVERANCE_CODES

    if not db.in_transaction():
        raise RuntimeError('C03B_MANUAL_TRANSACTION_REQUIRED')
    conn = db.connection()
    if conn.dialect.name == 'sqlite':
        # Same non-production fixture policy as B1; no PG evidence schema here.
        return
    if conn.dialect.name != 'postgresql' or conn.dialect.server_version_info[0] != 16:
        raise RuntimeError('C03B_MANUAL_PG16_REQUIRED')
    if producer not in KINDS:
        raise RuntimeError('C03B_MANUAL_PRODUCER_INVALID')
    ids = [product.product_id for product in products]
    if not ids or len(set(ids)) != len(ids):
        raise RuntimeError('C03B_MANUAL_PRODUCT_SET_INVALID')
    for product in products:
        if (not inspect(product).persistent or inspect(product).session is not db
                or product.client_id != client_id
                or product.source_kind not in ('manual', 'imported')
                or (producer == 'create_product' and
                    (product.source_kind != 'manual' or product.version != 1))
                or (producer != 'create_product' and product.version <= 1)):
            raise RuntimeError('C03B_MANUAL_PRODUCT_MISMATCH')
    # Flush pending canonical audit rows too; still the caller's transaction.
    db.flush()
    components = defaultdict(list)
    for start in range(0, len(ids), 500):
        for component in db.scalars(select(PensionProductComponent).where(
                PensionProductComponent.product_id.in_(ids[start:start + 500]),
                PensionProductComponent.component_code.in_(SEVERANCE_CODES),
        ).order_by(PensionProductComponent.product_id, PensionProductComponent.component_code)
          .execution_options(populate_existing=True)):
            components[component.product_id].append(component)
    for product in products:
        rows = components[product.product_id]
        if len(rows) != len(SEVERANCE_CODES) or {r.component_code for r in rows} != set(SEVERANCE_CODES):
            raise RuntimeError('C03B_MANUAL_COMPONENT_MISMATCH')
    at = now(conn)
    for product in products:
        for component in components[product.product_id]:
            values = _values(client_id, product, component, producer)
            # Duplicate versions fail the existing UNIQUE constraint; no upsert.
            insert(conn, 'c03b_component_source_versions', dict(values, source_version_id=str(uuid4()),
                   created_at=at, created_by=f'producer:{producer}'), ('source_manifest',))
