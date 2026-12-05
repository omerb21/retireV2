# RETIRE V2 | Directive 475 | Staging release candidate preparation

Status: PREPARED, NOT DEPLOYED. No approval to merge or deploy.

## Exact live staging baseline

- Railway project: RETIRE V2
- Environment: staging
- Application service: retire-v2-app
- PostgreSQL service: retire-v2-postgres
- Live application SHA observed on 2026-12-02: `c7aa27d44caca4e8fe0be1f6403edc287d550fed`
- Live application branch: `codex/stage6-completion-406-reconciled`
- Existing pre-deploy command: `python -m alembic upgrade head`
- Existing readiness endpoint: `/healthz/ready`
- New migration: `a474c2d8e190`, parent `f330a1c2d3e4`
- The candidate includes package 415 and workflow simplification on branch `codex/471-workflow-simplification`, PR #8.

The live baseline is an ancestor of the candidate, but this does NOT prove the
database is already at the migration parent. Verify actual `alembic_version`
on the live database BEFORE running any pre-deploy. The repository commit and
database revision are different identifiers.

## Go / no-go conditions

1. Latest candidate HEAD and TREE recorded together and five targeted CI jobs PASS,
   including historical PostgreSQL 16 upgrade/downgrade safety and Chromium browser test.
2. Confirm the candidate's migration heads, actual staging alembic_version,
   required application DB role and deployment environment variables.
3. Verify known-good, restorable Staging database backup immediately before upgrade.
   On inspection 2026-12-02 the Railway service listed **no existing volume backups
   and no backup schedule**. A complete logical PostgreSQL dump plus a tested
   volume backup or equivalent validated recovery point is required.
4. Restore backup into a disposable PostgreSQL 16 instance and verify row counts,
   selected scenario histories, foreign keys, and alembic_version.
5. Confirm owner/supervisor authorizes staging deployment separately.

## Approved order after future explicit deployment authorization

1. Freeze application writes to Staging for the backup and migration window.
2. Record deployed SHA and environment configuration without exposing credentials.
3. Capture and verify both logical backup and platform volume recovery point.
4. Execute a schema-only preflight for migration `a474c2d8e190` against a
   *copy* of the then-current database. Validate historical scenario revisions,
   decision IDs, amount types and DB permissions.
5. Change application source to the single candidate, keeping the pre-deploy
   migration step ordered before web startup.
6. Verify that `alembic_version` reaches the target before releasing traffic.
7. Check `/healthz/ready`, client isolation, new scenario dates, distinct planned
   capitalization, inline severance CAS, assumptions, comparison, and draft M12.
8. Perform professional owner acceptance in the staging UI using synthetic data.

## Recovery decision tree

- If app deployment fails *before* schema migration: restore previous application
  commit and pre-deploy configuration, verify readiness.
- If the additive migration completes but no new scenario date/capitalization data
  has been written: assess the tested downgrade and app rollback on a copy first.
- If new dates or capitalization decisions exist: **do not** use the guarded
  downgrade. Reverting application code does not restore the database. Preserve
  all post-upgrade data, diagnose compatibility, and use a professionally approved
  forward fix or recover the *paired* DB+app state from verified backup, with
  explicit handling of transactions made after the backup.
- A restored volume may also revert unrelated clients. Obtain explicit approval
  for any destructive database recovery; never automate production-style restore
  based solely on a failed health check.

## Scope restrictions

No production data in automated tests. No Stage 6 rewrite, personal tax engine,
NPV engine, or capitalization payout estimator. Unknown financial results are
not displayed as zero. No merge, deployment or migration of a live database
under Directive 475.
