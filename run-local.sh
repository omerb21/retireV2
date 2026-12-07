#!/usr/bin/env bash
set -euo pipefail
BUNDLE=$(cd -- "$(dirname -- "$0")" && pwd -P)
CHECKOUT=$(realpath -- "${1:?provide a clean local checkout at the exact base}")
PGBIN=$(realpath -- "${2:?provide the PostgreSQL 16 binary directory}")
PYTHON=$(command -v python)
BASE=82433060694bd06a22aedf1d625a0a1c16cfb4dd
test "$(id -u)" != 0
test "$(git -C "$CHECKOUT" rev-parse HEAD)" = "$BASE"
test -z "$(git -C "$CHECKOUT" status --porcelain)"
"$PGBIN/postgres" --version | grep -Eq '^postgres \(PostgreSQL\) 16(\.|$)'
(cd "$BUNDLE"; sha256sum -c SHA256SUMS)
TMPROOT=$(mktemp -d /tmp/retire551a.XXXXXX)
cleanup() {
    "$PGBIN/pg_ctl" -D "$TMPROOT/db" -m fast -w stop >/dev/null 2>&1 || true
    rm -rf -- "$TMPROOT"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
git clone --quiet --local --no-hardlinks --no-checkout -- "$CHECKOUT" "$TMPROOT/repo"
git -C "$TMPROOT/repo" -c advice.detachedHead=false checkout --quiet --detach "$BASE"
cd "$TMPROOT/repo"
for patch in "$BUNDLE"/0*.patch; do
    git apply --check --whitespace=error-all "$patch"
    git apply --whitespace=error-all "$patch"
done
git diff --check
mkdir -m 700 "$TMPROOT/socket"
"$PGBIN/initdb" -D "$TMPROOT/db" --username=retire551a --auth-local=trust --auth-host=reject --encoding=UTF8 --no-locale >/dev/null
"$PGBIN/pg_ctl" -D "$TMPROOT/db" -l "$TMPROOT/postgres.log" -o "-c listen_addresses='' -k $TMPROOT/socket -p 5432" -w start >/dev/null
unset PGHOSTADDR PGSERVICE PGSERVICEFILE PGPASSWORD PGOPTIONS
for db in c03b_551a_upgrade c03b_551a_test; do
    "$PGBIN/createdb" -h "$TMPROOT/socket" -p 5432 -U retire551a "$db"
done
# Some accepted baseline migrations require a non-owner application role.
# Create the role only in the fresh socket-only cluster, never reuse live settings.
"$PGBIN/psql" -X -v ON_ERROR_STOP=1 -h "$TMPROOT/socket" -p 5432 -U retire551a \
    -d c03b_551a_upgrade -c 'CREATE ROLE retire551a_fixture_app NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT'
cd backend
BASE_ENV=(env -i PATH="$PATH" HOME="$TMPROOT" LANG=C.UTF-8
    PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests
    SYSTEM_ACCESS_PASSWORD=synthetic-test-only OPENAI_API_KEY=synthetic-test-only
    CRTISBA_APPLICATION_DB_ROLE=retire551a_fixture_app
    DATABASE_URL="postgresql+psycopg://retire551a@/c03b_551a_upgrade?host=$TMPROOT/socket&port=5432")
("${BASE_ENV[@]}" "$PYTHON" -m alembic heads) | tee "$TMPROOT/heads"
grep -Fxq 'c03b551a0553 (head)' "$TMPROOT/heads"
test "$(wc -l < "$TMPROOT/heads")" -eq 1
"${BASE_ENV[@]}" "$PYTHON" -m alembic upgrade a474c2d8e190
SQL=("$PGBIN/psql" -X -v ON_ERROR_STOP=1 -h "$TMPROOT/socket" -p 5432 -U retire551a -d c03b_551a_upgrade -At)
test "$("${SQL[@]}" -c "select inet_server_addr() is null and current_setting('server_version_num')::int between 160000 and 169999")" = t
test "$("${SQL[@]}" -c 'select version_num from alembic_version')" = a474c2d8e190
COLUMNS="SELECT table_schema,table_name,column_name,column_default,is_nullable,data_type,character_maximum_length FROM information_schema.columns WHERE table_schema='public' AND table_name NOT LIKE 'c03b_%' ORDER BY 1,2,3;"
"${SQL[@]}" -c "$COLUMNS" > "$TMPROOT/columns.before"
"${BASE_ENV[@]}" "$PYTHON" -m alembic upgrade c03b551a0553
test "$("${SQL[@]}" -c 'select version_num from alembic_version')" = c03b551a0553
"${SQL[@]}" -c "$COLUMNS" > "$TMPROOT/columns.after"
diff -u "$TMPROOT/columns.before" "$TMPROOT/columns.after"
"${SQL[@]}" -c "select table_name from information_schema.tables where table_schema='public' and table_name LIKE 'c03b_%' order by 1" | tee "$TMPROOT/tables"
diff -u <(printf '%s\n' c03b_component_source_versions c03b_result_bindings c03b_result_evidence c03b_verification_events) "$TMPROOT/tables"
"${BASE_ENV[@]}" C03B_551A_PG_SOCKET="$TMPROOT/socket" C03B_551A_PG_USER=retire551a \
  "$PYTHON" -m pytest --noconftest -q -rs -p no:cacheprovider tests/test_c03b_551a_unit.py tests/test_c03b_551a_pg16.py
