# ✨ RSMate ✨

### A modern, web-based application for managing Amazon Redshift users, roles, and privileges

[![License: MIT](https://img.shields.io/badge/License-AGPL-blue.svg)](https://opensource.org/license/agpl-v3)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![PRs Welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg)](CONTRIBUTING.md)

![RSMate Screencast](./img/rsmate_screen_record_um.gif)

[Features](#-features) • [Installation](#-installation) • [Usage](#-usage) • [Contributing](#-contributing) • [License](#-license) • [Repo](https://github.com/kaungsithu/rs-mate)


## 🌟 Why RSMate?

Managing database users and their privileges on [Amazon Redshift](https://aws.amazon.com/redshift/) is not that easy -- at least it is for me. Thus, I decided to make a UI for that and I'm sure it will be useful for fellow *data engineers* out there using Amazon Redshift.  

Honestly, RSMate is a by-product of me trying to learn [FastHTML](https://fastht.ml) and trying to force myself to read Amazon Redshift documentations for system tables 😄.  

I'm hoping RSMate to be a companion tool for *data engineers* working with Amazon Redshift. It currently has basic users, roles, groups and privileges management functionalities. Over the time, I will be adding more complete privileges management functionality and other helpful features dealing with Amazon Redshift -- for instance, UI for tracing hierarchical dependencies of a relation. So, stay tuned!, my fellow *data engineering* folks! and click on the **star** and **watch** buttons to stay up to date and to let me know there are users RSMate is helping in a way. That will give me motivations and energy to keep coding ⚡️.


## 🚀 Features  

- **User**: View, create, update, and delete Redshift database users
- **Role**: View, create, update, and delete Redshift roles
- **Nested Roles**: Create role hierarchies by assigning roles to other roles
- **Group**: Assign users to groups _(So far, I found groups only useful in **WLM**)_
- **Fine-grained Privileges**: Manage access at schema, table, view, function, and procedure levels
- **Privilege Management**: Grant and revoke specific privileges (SELECT, INSERT, UPDATE, DELETE, EXECUTE)
- **Password Reset**: Reset a user's password from their detail page (with confirmation)
- **Bulk Privileges**: Grant/revoke a whole schema or all tables in a schema in one statement
- **Default Privileges**: View and manage `ALTER DEFAULT PRIVILEGES` so future tables/functions inherit access automatically
- **IAM authentication**: connect with temporary credentials minted
  from the environment's AWS identity — no stored DB password
  (provisioned + Serverless; password auth remains as fallback)
- **Honest errors + confirmations**: destructive actions ask first (UI dialog + server-side check), and failures show the actual Redshift/validation message instead of a generic error


## ⚙️ Installation

Requires **Python 3.11+**.

### Quick Start

```bash
# Clone the repository
git clone https://github.com/kaungsithu/rs-mate.git
cd rs-mate

# Create and activate a virtual environment
python -m venv venv
source venv/bin/activate   # Windows: venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

# Run the application
python app.py
```

Then open <http://localhost:5001> and connect to your cluster.

Optional environment variables (see `.env.example` for the full list):

| Variable | Default | Purpose |
|---|---|---|
| `RSMATE_FERNET_KEY` | per-process key | Encrypts session connection details; set it so sessions survive restarts |
| `RSMATE_POOL_SIZE` | `5` | Max pooled Redshift connections per cluster identity |
| `RSMATE_SSLMODE` | `verify-ca` | Default SSL mode for the connect form (`verify-ca`, `verify-full`, `disable` for local emulator only) |
| `RSMATE_SESSION_TIMEOUT_SECONDS` | `1800` | Session inactivity timeout; `0` disables |
| `RSMATE_METADATA_TTL` | `60` | Metadata cache TTL in seconds; `0` disables |
| `RSMATE_DEBUG` | off | `1` enables debug/live-reload (local development only) |

### Running tests

```bash
pip install -r requirements-dev.txt
pytest            # unit tests; integration tests skip without an emulator
```

Integration tests run against a Postgres-based Redshift emulator:

```bash
docker compose up -d   # emulator on localhost:5439, fixtures auto-applied
pytest
```

> **Emulator vs. real cluster:** the emulator is Postgres with a
> Redshift-shaped catalog. It executes most generated DDL/DCL for
> real, but Redshift-only syntax (e.g. `GRANT ROLE ... TO ROLE`,
> `FOR USER` default privileges, `SVV_*` views) cannot run there —
> those paths are covered by exact-SQL unit tests instead. Treat a
> green suite as strong evidence, not proof, until verified against
> a real cluster (see Limitations).

## 🚦 Usage

Once the application is running:

1. Go to `http://localhost:5001` in your browser
2. Connect to your Redshift cluster by providing connection details in the web interface
  - The app is sort of a database client, as long as your network is accessible to Redshift, it should get connected.
3. Changes are applied directly to your Redshift cluster by running SQL commands

![Connection Screen](/img/connection-screen.png)

## 🔒 Security Notes

- The application requires superuser privileges to manage Redshift users and roles
- Connection details are encrypted in the session (Fernet); set
  `RSMATE_FERNET_KEY` so sessions survive restarts
- **SSL is on by default**: the connect form offers `verify-ca`
  (default), `verify-full`, or `disable` (local emulator only)
- **CSRF protection** on every state-changing request and a 30-minute
  **session inactivity timeout** (`RSMATE_SESSION_TIMEOUT_SECONDS`)
- All DDL identifiers/keywords are validated against strict allowlists
  before SQL is built; system users (id ≤ 100, `rdsdb`/`awsuser`) and
  system roles (`sys:*`) cannot be modified, enforced server-side
- For production use, host in the same **VPC** as your Redshift cluster

## 🔑 IAM authentication

On the connect form, switch **Authentication** to *IAM (no
password)* when the environment RSMate runs in has an AWS identity:
an EC2/ECS/EKS instance or task role, `AWS_ACCESS_KEY_ID`/
`AWS_SECRET_ACCESS_KEY`, or an AWS profile (`AWS_PROFILE`, including
SSO after `aws sso login`). RSMate mints short-lived database
credentials (15-60 minutes) and re-mints them transparently before
expiry, so long sessions keep working. **No database password is
stored**, temporary credentials are never logged, and IAM
connections always use SSL. If no AWS credentials or region can be
found, connecting fails with a message saying what to fix — RSMate
never silently falls back to password authentication.

Fill in **one** of:

- **Cluster identifier** (provisioned), or
- **Workgroup name** (Serverless),

plus the **AWS region** (or set `AWS_DEFAULT_REGION`). Optional:
**DbUser**, an **IAM role to assume**, credential duration, and
auto-create for a named DbUser (provisioned only).

How the database user is chosen:

- **DbUser left blank** (recommended): the user is derived from the
  IAM identity (`IAM:<user>` / `IAMR:<role>`) via
  `GetClusterCredentialsWithIAM` (provisioned) or
  `redshift-serverless:GetCredentials` (Serverless). Group
  membership then follows the IAM role: a role named e.g.
  `rsmate-admins` maps to the database group of the same name, so
  grant privileges to that group once and every identity assuming
  the role inherits them.
- **DbUser filled in** (provisioned only): classic
  `GetClusterCredentials`, optionally auto-creating that user.

> **IAM auth does not grant database privileges.** It only proves
> who you are. The mapped database user (or its group) still needs
> the privileges RSMate requires — superuser to manage users and
> roles. Create/grant that once as an admin, e.g. make the
> `IAMR:<role>` user a superuser, or put it in a group that has
> what it needs.

The identity RSMate runs as (or the role it assumes) needs
permission to mint credentials, scoped to the one cluster/workgroup
and database user. Provisioned example:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "RSMateProvisioned",
      "Effect": "Allow",
      "Action": [
        "redshift:GetClusterCredentialsWithIAM",
        "redshift:GetClusterCredentials"
      ],
      "Resource": [
        "arn:aws:redshift:ap-southeast-1:123456789012:cluster:my-cluster",
        "arn:aws:redshift:ap-southeast-1:123456789012:dbname:my-cluster/dev",
        "arn:aws:redshift:ap-southeast-1:123456789012:dbuser:my-cluster/IAMR:rsmate"
      ]
    }
  ]
}
```

Serverless equivalent: allow `redshift-serverless:GetCredentials`
on the workgroup ARN
(`arn:aws:redshift-serverless:ap-southeast-1:123456789012:workgroup/<workgroup-id>`).
If you use **IAM role to assume**, the base identity also needs
`sts:AssumeRole` on that role, and the policy above goes on the
assumed role.


## ⚡ Performance on large clusters

RSMate is built for clusters with tons of users and tables:

- **Constant query counts**: list pages run batched/set-based
  catalog queries (users/roles: 4, groups: 3) at any catalog size —
  no per-row queries.
- **Server-side pagination + search** (25/50/100 per page): the
  browser never receives thousands of rows.
- **Lazy detail pages**: schema tabs and object pickers load on
  demand with server-side search; nothing catalog-sized is stored
  in the session.
- **Metadata cache** (TTL 60s by default) for name lists, invalidated
  immediately by any change made through RSMate.
- **Connection pooling** instead of a new connection per query.

Measured on a synthetic catalog (2,000 users, 500 roles, 500 groups,
50 schemas, 10,000 tables; simulated 2 ms/query latency, so treat
wall times as illustrative and query counts as the robust claim —
reproduce with `python scripts/benchmark_large_catalog.py`):

| Page | Queries before → after | HTML before → after |
|---|---:|---:|
| Users list | 4,001 → **4** | 3,970 KB → **42 KB** |
| Roles list | 1,001 → **4** | ~1,056 KB → **43 KB** |
| Groups list | 501 → **3** | ~940 KB → **34 KB** |
| User detail | 208 → **9** | all 10k tables in session → **none** |

## ⚠️ Limitations

- **Cache TTL**: changes made outside RSMate (e.g. in psql) can take
  up to `RSMATE_METADATA_TTL` (default 60s) to appear. Changes made
  through RSMate invalidate the cache immediately.
- **Schema caps**: a schema tab shows the first 300 relations;
  search narrows server-side beyond that. Object pickers cap at 100
  options and name pickers at 50, both with server-side search.
- **Authentication**: database username/password, or IAM temporary
  credentials (see IAM authentication above). App-level SSO login
  is not included. The connecting user needs superuser privileges
  to manage users and roles either way.
- **Not yet**: datashares, privilege-hierarchy graphs, relation
  dependency visualization, multi-cluster connections.
- **Verification status**: v1.0.0 is verified against the Postgres
  emulator plus exact-SQL unit tests. It has **not yet been verified
  against a real Redshift cluster** — do that on a throwaway
  cluster/workgroup before relying on it in production.

## 🛠️ Technologies Used

- [FastHTML](https://github.com/python-fasthtml/fasthtml) - A Python library for building dynamic web interfaces with a declarative syntax
- [MonsterUI](https://github.com/monster-ui/monster-ui) - A modern UI component library for creating responsive web applications
- [Redshift Connector](https://github.com/aws/amazon-redshift-python-driver) - Official Amazon Redshift Python driver for database connectivity
- [Cryptography](https://cryptography.io/en/latest/) - Provides cryptographic recipes and primitives for secure data handling
- [boto3](https://boto3.amazonaws.com/v1/documentation/api/latest/index.html) - AWS SDK, used only to mint IAM temporary credentials


## 🔮 Future Development

v1.0.0 is code-complete (see [CHANGELOG.md](CHANGELOG.md)); it will grow based on community feedback. *Please feel free to report issues, contribute to help make RSMate better for all of us!*

### v1 plan

v1 is done when a data engineer who has never seen this repo can clone
it, run it in under 5 minutes, connect to a cluster, and safely do the
full access-management job — fast, even on clusters with tons of users
and tables — with tests proving the generated SQL is correct.

- [x] **Make it run** — install/boot from this README, debug off by default
- [x] **Make tests real** — SQL-generation unit tests + emulator
      integration tests, green CI; connection pooling in the data layer
- [x] **Security wiring** — CSRF/session expiry enforced on every
      route, DDL validation audit (identifier/keyword/numeric
      allowlists), SSL option (verify-ca default), server-side
      system-user/role guard
- [x] **Core-loop hardening** — honest errors (actual failure reason
      in the toast + server log, no print-and-swallow), confirmation
      dialogs + server-side confirmation on destructive actions,
      groups/roles saves independent, select-widget bugs fixed
- [x] **Missing admin features** — password reset, default privileges
      (view/grant/revoke), bulk grant/revoke (whole schema / all
      tables), exact-SQL tests + emulator execution tests
- [x] **Performance + UI** — batched catalog queries (list pages:
      4 queries at any catalog size, was 2-per-row), server-side
      pagination/search, lazy schema tabs, TTL metadata cache with
      write invalidation, slicker admin UI (sidebar, cards, badges,
      skeletons, dark/light, `/` search). Measured before/after on a
      synthetic 2,000-user/10,000-table catalog:
      `scripts/benchmark_large_catalog.py`
- [x] **Release prep** — docs, CHANGELOG, version 1.0.0 in code
      (tag applied after merge + real-cluster verification)

Later ideas: graphical views of privilege hierarchies, database
relation dependency visualization, datashares, app-level SSO login.

## 🤝 Contributing

Contributions are welcome! Whether you're fixing bugs, improving documentation, or adding new features, your help is appreciated.

Please see [CONTRIBUTING.md](CONTRIBUTING.md) for detailed guidelines on how to contribute to this project, including:

## 📄 License

This project is licensed under the AGPL-3.0 License - see the [LICENSE](LICENSE) file for details.

---

<div align="center">
  <sub>Built with ❤️</sub>
</div>
