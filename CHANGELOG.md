# Changelog

All notable changes to RSMate are documented here.
Format follows [Keep a Changelog](https://keepachangelog.com/);
versions follow [Semantic Versioning](https://semver.org/).

## [1.0.0] - Unreleased

First release where a data engineer who has never seen the repo can
clone it, run it in under five minutes, connect to a cluster, and
safely do the full access-management job — fast, even on clusters
with tons of users and tables — with tests proving the generated
SQL is correct.

> Release status: code-complete locally. The v1.0.0 tag is applied
> after merge and after verification against a real (throwaway)
> Redshift cluster; until then the emulator caveats in the README
> apply.

### Added

- **IAM authentication**: connect to provisioned clusters
  (`GetClusterCredentialsWithIAM`, or classic
  `GetClusterCredentials` with an explicit DbUser/auto-create) and
  Serverless workgroups (`redshift-serverless:GetCredentials`) with
  temporary credentials minted from the environment's AWS identity
  — no stored DB password, transparent refresh before expiry in
  the connection pool, optional role assumption, SSL always on,
  and honest errors (never a silent password fallback) when the
  environment has no AWS credentials. Password auth unchanged.

- **Password reset** from the user detail page, with Redshift
  password-rule validation and typed confirmation.
- **Bulk privileges**: grant/revoke a whole schema or all tables in
  a schema in one statement, for user/role/group grantees.
- **Default privileges**: view current `ALTER DEFAULT PRIVILEGES`
  and grant/revoke them, so future tables/functions inherit access.
- **Connection pooling** (thread-safe, `RSMATE_POOL_SIZE`, default 5)
  instead of a new connection per query.
- **Metadata cache** for schema/role/group/user name lists and
  per-schema relations (TTL `RSMATE_METADATA_TTL`, default 60s),
  invalidated by any successful DDL/DCL through the app.
- **SSL mode** on the connect form: `verify-ca` (default),
  `verify-full`, or `disable` (local emulator only);
  `RSMATE_SSLMODE` sets the default.
- **Session inactivity timeout** (default 30 min,
  `RSMATE_SESSION_TIMEOUT_SECONDS`, 0 disables) and CSRF
  protection enforced on every state-changing route.
- **Server-side pagination + search** for users/roles/groups
  (25/50/100 per page, shareable URLs), lazy schema tabs on detail
  pages, and capped object pickers with server-side search.
- **Admin UI refresh**: sidebar + topbar shell, cards, capped pill
  badges, skeleton loading, dark/light toggle, `/` search shortcut.
- Exact-SQL unit tests, emulator integration tests, synthetic
  large-catalog benchmark (`scripts/benchmark_large_catalog.py`),
  and CI that requires the emulator instead of silently skipping.

### Changed

- List pages now run a constant number of batched catalog queries
  (4 for users/roles, 3 for groups) at any catalog size, instead of
  2 queries per row. On a synthetic 2,000-user / 10,000-table
  catalog the users list went from 4,001 queries / ~4 MB HTML to
  4 queries / ~42 KB (simulated latency; see README).
- Debug/live-reload are off by default (`RSMATE_DEBUG=1` opts in,
  local development only).
- FastHTML upgraded to 0.15.3; dependencies pinned to versions
  verified to install and boot together. Dev dependencies split
  into `requirements-dev.txt`.
- Destructive actions require confirmation in the UI **and**
  server-side; failures show the actual Redshift/validation
  message instead of a generic error.

### Fixed

- Install/boot from the README (unused import, stale pins).
- Session storage of connection info (never stored after an earlier
  refactor; every post-connect page was broken), set serialization,
  Fernet key parsing, `LIKE 'pg_%'` parameter crash.
- Groups/roles saves overwriting each other's unsaved edits;
  select-widget value parsing; empty `ALTER USER` statements;
  privilege save revoking privileges in schemas never opened
  (diff is now scoped to schemas actually rendered).
- Test suite: it imported a class that did not exist and had never
  passed. Security middleware existed but was never wired in.

### Security

- Every DDL/DCL path validates identifiers, keywords, and numeric
  values against strict allowlists before SQL is built.
- System users (id ≤ 100, `rdsdb`/`awsuser`) and system roles
  (`sys:*`) cannot be modified, enforced server-side before any
  SQL is sent.
- Connection details are Fernet-encrypted in the session; set
  `RSMATE_FERNET_KEY` so sessions survive restarts.

### Known limitations

- Metadata cache TTL: changes made outside RSMate can take up to
  the TTL (default 60s) to appear. Changes made through RSMate
  invalidate immediately.
- A schema tab shows the first 300 relations; search narrows
  server-side beyond that. Object/name pickers cap at 100/50
  options with server-side search.
- No IAM/SSO authentication, datashares, hierarchy graphs, or
  multi-cluster connections (post-v1 ideas).
- Verified against a Postgres-based emulator, not yet against a
  real Redshift cluster. Redshift-only syntax (e.g. `GRANT ROLE
  ... TO ROLE`, `FOR USER` default privileges, `SVV_*` views) is
  exact-SQL unit-tested but not executed; see the release
  checklist before relying on it in production.

## [0.x] - 2025-03 to 2026-01

Initial MVP: users/roles/groups/nested-role and fine-grained
privilege management UI, followed by emulator/test-foundation and
security-hardening phases. No tagged releases.
