# 551-A isolated local candidate

This is an incremental additions-only patch. Required parent: exact
82433060694bd06a22aedf1d625a0a1c16cfb4dd plus accepted 536/538/540/541.
553 changes only files introduced by 551-A. No production wiring or rule authority exists.

## 553: registered revision; A0/A1 execution still pending
The supervisor reports the unique composite head `a474c2d8e190`. Revision
`c03b551a0553` uses that exact parent and replaces the pending file. The full
revision graph and database upgrade were not checked in the build container.
On a verified composite checkout, use only a disposable PG16 database with
synthetic data and a local Unix socket. Inspect the Alembic configuration and
resolved database URL before any command that connects. Confirm the target
is the disposable database, PG16, Unix socket, and no customer data. From
`backend`, run `alembic heads` (expect only c03b551a0553), `alembic history`
(check its parent), and `alembic current` on that database. For a fresh empty
DB, run `alembic upgrade a474c2d8e190` first; never stamp to bypass migrations.
Record the existing schema inventory and `alembic current` (expect parent),
then run `alembic upgrade c03b551a0553`. Check `alembic current`, exactly four
additional tables, their constraints/indexes/triggers, and no changes to
existing canonical tables. Run the PG16 tests separately on the empty fixture
DB described below; they exercise the same install function, not the revision
graph. No destructive downgrade; discard only the disposable test database.

## Commands (from repository root, no application startup)

```
git apply --check RETIRE_V2_551A_incremental.patch
git apply RETIRE_V2_551A_incremental.patch
git apply --check RETIRE_V2_553_incremental.patch
git apply RETIRE_V2_553_incremental.patch
PYTHONPATH=backend python -m pytest --noconftest -q backend/tests/test_c03b_551a_unit.py backend/tests/test_c03b_551a_pg16.py backend/tests/test_c03b_540_isolated.py
```

PG16 integration: requires a locally installed PG16 server and psycopg 3,
a disposable empty database named `c03b_551a_test`, and a local Unix socket
at port 5432. Use a local test administrator able to create a schema and role
and SET ROLE; never a production role. Explicitly set `C03B_551A_PG_SOCKET`
and `C03B_551A_PG_USER` to the local fixture socket directory and test user.
The test checks server version, socket transport, database name and empty public
schema before creating fixtures. No TCP or fallback to DATABASE_URL. Each test
creates a uniquely named schema and NOLOGIN role and removes only those test
objects. Fixture timing intervals are test data, not a validity policy.

## Acceptance boundaries
A0 exact composite/head and A1 actual migration: supervisor required.
A2-A5: real PG16 execution required; skipped is not PASS. The isolated advisory
lock namespace is NOT the canonical app lock. All fixture writers follow it.
The future adapter must prove shared locks with all actual producers and
consumers before 551-B; no such wiring is included. Rule replacement locks the
stable scope, not the version. The DB clock is read after all locks. Results
bind a complete provider-discovered set; result currentness rechecks it.
The service owns its transaction, and fixture output callback shares it.
No external side effect may be put in that callback. A provider is trusted
fixture code, not client input; no real authority or role grant is provided.
The role proof is SELECT/INSERT versus UPDATE/DELETE/TRUNCATE, not a claim
that a compromised migration owner or arbitrary SQL writer cannot forge new
rows. Future real verification authority must be separately authorized.
The schema checks chain ownership, positive event kind and dependency count;
the service checks manifest fingerprints, rule/source currentness and complete
set. 553 re-reads persisted count and digest after the output callback and before
commit; the DB constraint checks count only. Input digest is derived by the
fixture provider under locks, not reused from the capture or request. Rule
approval must be explicit; no real rule or authority is provided. It is not a balance store. A new positive review replaces the previous
one without editing it; revocation targets the latest positive review of the
current source. Old source results remain history, not eligible for new use.

A6 targeted negative tests are included; mutation campaign not executed on PG.
A7 static full-checkout entrypoint scan and unchanged route registration required;
no new routes or changes to existing files in this patch. Full app regression,
actual Alembic upgrade and live-route inventory not executed in build container.
No 551-B, real data, staging, deployment, backfill or destructive downgrade.
