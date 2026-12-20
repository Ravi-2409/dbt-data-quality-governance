# 08 - Data Governance: Ownership, PII, Masking, Access Control and GDPR

> Goal: speak about governance concretely - not as a policy PDF but as mechanisms in
> code: owners, classification tags, masking macros, access levels, grants, and a
> working right-to-be-forgotten procedure. Implementation: `models/_groups.yml`,
> column `meta`, `macros/governance/mask_pii.sql`, `contracts/*.yml`,
> `src/saas_dq/privacy.py`.

## 1. What data governance is

Data governance is the set of **decision rights, policies and controls** that make data
**trustworthy, secure, compliant and usable**. It answers:

- Who owns this dataset and decides how it may be used?
- What does it mean, and is it good enough to use?
- Who may see it, and is sensitive data protected?
- How long do we keep it, and can we delete a person on request?

It is people + process + technology. The technology part is what an engineer is
interviewed on; the people part is why it fails in practice.

### Roles

| Role | Responsibility |
|---|---|
| Data owner | accountable business leader; approves access and use |
| Data steward | defines meaning and quality rules; curates metadata |
| Data custodian / engineer | implements storage, security, pipelines, controls |
| Data consumer | uses data within the agreed purpose |
| DPO (privacy officer) | GDPR oversight, records of processing, requests |

A good governance model is **federated**: a central platform team provides tools and
guardrails (masking macros, CI checks, catalog), and domain teams own their data. That
is also the core idea of **data mesh** (domain ownership, data as a product,
self-serve platform, federated computational governance).

## 2. Ownership in code

Ownership written in a wiki goes stale; ownership in code is enforced and discoverable.

- **dbt groups** (`dbt/models/_groups.yml`): `core`, `finance`, `product`, each with
  an owner name and email. Every mart folder is assigned to one (`+group:` in
  `dbt_project.yml`). Alerts and catalogs can route to that owner.
- **Model access**: `access: public` (an API for other teams/projects),
  `protected` (this project), `private` (this group). dbt fails at parse time if a
  model refs a private model from another group - governance enforced by the compiler.
- **Data contracts** carry `info.owner` and `contact`.
- **Exposures** name the owner of each downstream consumer.

## 3. Classifying data

You cannot protect what you have not labelled. A typical scheme (used in
`contracts/*.yml` and validated in `contracts.py`):

| Level | Meaning | Example here |
|---|---|---|
| public | can be published | plan catalog |
| internal | default for company data | invoices totals |
| confidential | business-sensitive | `account_name` (customer list) |
| pii | identifies a person | `email` |
| restricted | highest sensitivity | health, payment card data, secrets |

PII categories worth naming in an interview:

- **Direct identifiers**: name, email, phone, national ID - identify alone.
- **Quasi-identifiers**: zip code, birth date, job title - identify in combination
  (87% of Americans are identifiable by zip + birth date + sex, a classic study).
- **Sensitive / special categories** (GDPR Art. 9): health, religion, ethnicity,
  biometrics - stricter rules.

Classification is stored as column `meta` in dbt YAML:

```yaml
- name: email
  meta:
    classification: pii
```

`make lineage` (`scripts/lineage_report.py --pii`) reads those tags from
`manifest.json` and prints every PII column and its masking policy - the raw `email`
appears in the source and staging (masking: none) and only masked variants in marts.
That report is an audit artifact; in a catalog the same tags drive policies
automatically. Automated **PII discovery** (scanning column names and sampled values
with regexes/classifiers) is what Macie, Purview, BigQuery DLP and catalog profilers
add on top, catching PII nobody tagged.

## 4. Masking and de-identification techniques

| Technique | Reversible? | Joinable? | Example |
|---|---|---|---|
| Redaction | no | no | `[REDACTED]` |
| Partial masking | no | no | `a***@domain.example` |
| Hashing (unkeyed) | by brute force | yes | `md5(email)` |
| Keyed hash (HMAC) | no without key | yes | `hmac(secret, email)` |
| Tokenization | yes, via vault | yes | `tok_8f3a...` |
| Encryption | yes, with key | no (unless deterministic) | AES |
| Generalization | no | partially | age 34 -> 30-39 |

`macros/governance/mask_pii.sql` implements three of them and `dim_accounts` uses
two:

```sql
cast({{ mask_pii('accounts.email', 'hash') }} as varchar)    as email_hash,
cast({{ mask_pii('accounts.email', 'partial') }} as varchar) as email_masked,
```

An important nuance interviewers probe: **an unkeyed hash of an email is
pseudonymization, not anonymization**. Emails are guessable; an attacker hashes a list
of candidate emails and matches. Under GDPR, pseudonymized data is still personal
data. Production systems use a **keyed hash** (HMAC with a secret from a vault) or
tokenization. The repo uses `md5` to stay dependency-free; the macro is the single
place to swap it.

### Static vs dynamic masking

- **Static masking** (this repo): the mart physically stores masked values. Simple,
  works on any engine, but nobody can see the raw value through that table - not even
  support staff who legitimately need it.
- **Dynamic masking**: the table stores raw values; a **policy evaluated at query
  time** decides per role what the user sees.

```sql
-- Snowflake
create masking policy email_mask as (val string) returns string ->
  case when current_role() in ('SUPPORT_PII') then val
       else regexp_replace(val, '.+@', '***@') end;
alter table marts.dim_accounts modify column email set masking policy email_mask;
```

Equivalents: BigQuery **policy tags** (column-level security) + data masking rules,
Databricks **Unity Catalog column masks** and row filters, Postgres views + RLS. In dbt
you attach them with post-hooks or with packages that read column `meta` tags. The
`pii_unmasked` var in `mask_pii` is a teaching stand-in for "a privileged environment".

**Row-level security** is the row equivalent: a policy that filters rows by the
user's attributes (a regional manager sees only their region's accounts).

## 5. Access control

Principles:

- **Least privilege**: grant the minimum needed, by default nothing.
- **RBAC** (role-based): users get roles (`analyst`, `finance_analyst`), roles get
  privileges. Easy to audit.
- **ABAC** (attribute-based): policies on attributes ("users with
  `department=finance` may read tables tagged `finance`"). Scales better with tags.
- **Separation by layer**: in this design `raw` and `staging` (which contain raw PII)
  are readable only by the transformer role and engineers; `marts` by analysts and BI
  service accounts. Masking in marts is what makes broad mart access acceptable.
- **Environments**: dev/ci schemas (`dev_*`, `ci_*`) never contain more privilege than
  needed; production credentials live only in the orchestrator/CI secrets.

dbt applies grants declaratively with the `grants` config (not used on DuckDB, which
has no GRANT system):

```yaml
models:
  saas_analytics:
    marts:
      +grants:
        select: ["reporter", "bi_service"]
    staging:
      +grants:
        select: ["transformer"]
```

dbt reconciles grants after each build (revoking ones not declared, depending on the
adapter's `copy_grants` behaviour), so access is version-controlled and reviewable in
PRs instead of clicked in a console.

## 6. GDPR essentials for data engineers

GDPR (EU) and similar laws (UK GDPR, CCPA/CPRA in California, LGPD in Brazil) share
principles you should be able to list:

1. **Lawfulness, fairness, transparency** - a legal basis for each processing purpose.
2. **Purpose limitation** - data collected for billing is not reused for ad targeting
   without a basis.
3. **Data minimization** - collect/keep only what is needed. Staging keeps `email`,
   marts expose only hashes: minimization by design.
4. **Accuracy**.
5. **Storage limitation** - retention periods, then delete.
6. **Integrity and confidentiality** - security controls.
7. **Accountability** - be able to *prove* all of the above (records of processing,
   audit logs).

Data subject rights relevant to pipelines: access (export everything about a person),
rectification, **erasure** ("right to be forgotten", Art. 17), restriction,
portability, objection.

## 7. The right to be forgotten in an ELT stack

Why it is hard here:

```
raw (append-only, many versions of the row)  <- deleting the latest is not enough
  -> staging views (fine: rebuilt on read)
  -> marts tables (fine: rebuilt by dbt build)
  -> incremental tables (NOT fine: never forget old rows on their own)
  -> snapshots (history by design)
  -> backups, time travel, exports, logs, ML training sets
```

`src/saas_dq/privacy.py` (`make forget ACCOUNT=acc_00042 REQUEST=REQ-123`) applies a
common, defensible policy:

| Data | Action | Why |
|---|---|---|
| `raw.app_accounts` | overwrite PII in **every** version | keeps the key so invoices stay valid |
| `raw.product_events` | delete | behavioural data, no retention duty |
| incremental marts | delete rows | they would keep the data forever |
| invoices / payments | retain | legal obligation (tax law), no direct PII |
| audit log | `observability.privacy_requests` | proof of compliance |

Then `make build` rebuilds every view and table from the scrubbed raw data, and
`dim_accounts` shows `[erased]` with NULL emails. The function is idempotent (safe to
re-run) and tested (`tests/test_privacy.py`).

What a production design adds:

- **A deletion-request table** fed by the support/legal workflow, processed by a
  scheduled job with an SLA (GDPR: one month).
- **Snapshots**: scrub PII columns in snapshot tables too, or keep PII out of
  snapshots entirely (snapshot only keys and business attributes).
- **Time travel and backups**: Snowflake Time Travel / Delta Lake history still hold
  the old data until retention expires; set retention windows consciously and
  `VACUUM` Delta tables. Backups expire on a schedule documented in the policy.
- **Crypto-shredding**: encrypt each person's PII with a per-person key; to forget,
  delete the key. Makes immutable stores (logs, backups, Kafka topics) compliant.
- **Pseudonymous IDs downstream**: if marts use a surrogate key instead of email or
  name, most downstream tables never need to change.

## 8. Retention

Every dataset should have a retention period stated in its contract or catalog entry:
raw events 13 months, invoices 10 years (tax), logs 90 days. Implement with
partition expiration (BigQuery), scheduled deletes, or table lifecycle policies on
object storage. Retention reduces risk *and* cost.

## 9. Pitfalls

- PII "only in raw" - but raw is where most people with broad access look first.
  Restrict raw.
- Hashing without a key and calling it anonymous.
- Masking in the BI tool only - the warehouse still serves raw values to anyone with
  SQL access.
- Forgetting copies: CSV exports, notebooks, ML training sets, Slack screenshots.
- Ownership by team name with no person/rotation behind it.
- Governance as a gate that slows everything - automate checks (CI, contracts, tags)
  so the compliant path is also the easiest path.

## Check yourself

1. Difference between data owner and data steward?
2. Is `md5(email)` anonymous? What would you use instead?
3. Static vs dynamic masking: one advantage of each.
4. Why can't you satisfy an erasure request by deleting the latest row in
   `raw.app_accounts`?
5. Why does `privacy.py` keep invoices instead of deleting them?
6. How does `access: private` enforce governance in dbt?
7. Name four GDPR principles relevant to pipeline design.

**Answers**

1. The owner is accountable and decides on access/use; the steward defines meaning
   and quality rules and maintains metadata day to day.
2. No - it is pseudonymous; candidate emails can be hashed and matched. Use a keyed
   hash (HMAC with a vaulted secret) or tokenization.
3. Static: simple and engine-agnostic, nobody can leak raw values from that table.
   Dynamic: one copy of data, policy per role at query time, privileged users can still
   see raw values.
4. Raw is append-only: older versions of the row still contain the PII; incremental
   tables, snapshots and backups hold further copies.
5. Tax/accounting law requires retaining financial records; they contain no direct
   PII and keep referential integrity via the pseudonymized account key.
6. dbt refuses to compile a `ref()` to a private model from outside its group, so
   internal models cannot become accidental dependencies.
7. Purpose limitation, data minimization, storage limitation, integrity and
   confidentiality, accountability (any four, plus lawfulness/accuracy).
