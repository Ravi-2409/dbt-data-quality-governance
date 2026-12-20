# 05 - Data Contracts

> Goal: explain what a data contract is, how it differs from a dbt model contract, how
> to enforce one, and how to manage breaking changes. Implementation:
> `contracts/*.yml`, `src/saas_dq/contracts.py`, and the `contract:` blocks in
> `dbt/models/marts/**/_*__models.yml`.

## 1. The problem contracts solve

A backend engineer renames `amount` to `total_amount` in the billing service. Nothing
in their CI fails - the service works. Three hours later the nightly pipeline breaks,
or worse, it does *not* break and silently loads NULLs, and the CFO's dashboard shows
a 40% revenue drop. Classic causes:

- producers don't know who consumes their data;
- the "interface" (a table, a topic, a file) is implicit;
- nobody agreed what "valid" or "fresh" means;
- problems are discovered downstream, by the people least able to fix them.

A **data contract** makes the interface explicit and enforceable - the same idea as an
API spec (OpenAPI) or a protobuf schema, applied to datasets. It moves quality
**left**, towards the producer, where fixing is cheapest.

```
 without contracts                        with contracts
 producer --(anything)--> consumer        producer --(contract)--> consumer
            breakage found by consumer        ^ CI checks the contract before deploy
                                              ^ runtime checks on every load
```

## 2. What goes into a contract

`contracts/fct_invoices.yml` is a good template. A contract has five parts:

| Part | Content | Example field |
|---|---|---|
| Identity | id, version, owner, contact | `info.version: 1.2.0` |
| Schema | names, types, required | `type: decimal(18,2)` |
| Semantics | unique, ranges, allowed values, patterns | `min: 0`, `pattern` |
| Governance | classification, masking | `classification: pii` |
| Service levels | freshness, volume, availability | `max_age_hours: 48` |

```yaml
apiVersion: v1
kind: DataContract
id: lumen.finance.fct_invoices
info: {title: Invoices fact table, version: 1.2.0, owner: finance-analytics}
dataset: {table: marts.fct_invoices, grain: one row per invoice_id}
columns:
  - {name: invoice_id, type: varchar, required: true, unique: true,
     pattern: "inv_[0-9]{7}"}
  - {name: amount_usd, type: decimal(18,2), required: true, min: 0, max: 1000000}
  - {name: invoice_status, type: varchar,
     allowed_values: [paid, open, void, uncollectible]}
sla:
  freshness: {column: loaded_at, max_age_hours: 48}
  min_row_count: 1000
```

The format is a simplified version of the **Open Data Contract Standard (ODCS)**,
maintained under the Linux Foundation (Bitol project). Other formats exist
(datacontract.com spec, internal YAML); what matters is that the contract is
machine-readable, versioned in git, and enforced.

## 3. Two validations: the document and the data

`src/saas_dq/contracts.py` does two separate things.

**`parse_contract(doc)`** validates the *contract itself* - like compiling code:

- required keys (`kind`, `id`, `info.owner`, `info.version`, `dataset.table`);
- semantic version format (`1.2.0`, not `v1`);
- every column has `name` and `type`, no duplicates, no unknown keys (typos like
  `nullable:` instead of `required:` are rejected, not ignored);
- classification is one of `public/internal/confidential/pii/restricted`;
- **governance rule**: a `pii` column *must* declare a masking policy;
- regex patterns compile; the freshness column exists in the contract.

All problems are collected and reported at once (`ContractSpecError.problems`), so the
author fixes everything in one pass. It runs in pre-commit and CI:
`python -m saas_dq validate-contracts contracts` - no database needed.

**`validate_contract(con, contract, table)`** validates the *data* against the
contract and returns one `CheckResult` per rule:

- schema: each promised column exists with the promised type (types normalized, so
  `string` == `varchar`, `decimal(18, 2)` == `DECIMAL(18,2)`); undocumented extra
  columns are a WARN (consumers may not rely on them);
- semantics: required -> null count, unique -> duplicate keys, allowed values, min,
  max, regex pattern - one cheap aggregate query per rule;
- SLAs: minimum row count and freshness.

Results go to `observability.dq_results` with `check_type = 'contract'`, next to the
observability checks, so one table answers "is this dataset healthy?".

## 4. dbt model contracts vs data contracts

People confuse these. They are complementary:

| | dbt model contract | data contract (this repo) |
|---|---|---|
| Where | model YAML `contract: enforced` | `contracts/*.yml` |
| Checks | column names, types, constraints | + semantics, SLAs, owner, PII |
| When | at build time, before data lands | after build, on data |
| Failure | model not built | result row FAIL, exit code |
| Scope | dbt models only | any table (also non-dbt) |

How the dbt contract works: with `contract: enforced: true`, dbt first runs the
model's SQL with `limit 0` (or reads its schema), compares column names and types
with the YAML, and **refuses to build** if they differ. Then it creates the table with
explicit DDL - including `constraints` like `not_null` and `primary_key` - and inserts
into it. On DuckDB/Postgres those constraints are enforced; on Snowflake/BigQuery
most are metadata only (only `not_null` is enforced), which is why tests remain
necessary.

Three models in this repo are contract-enforced: `dim_accounts`, `fct_invoices` and
`rpt_saas_metrics_monthly` - exactly the ones with `access: public`. That pairing is
deliberate: **public models are APIs, and APIs need contracts.**

Try breaking it: change `cast(amount_usd as decimal(18, 2))` to `as double` in
`fct_invoices.sql` and run `make build`. dbt stops with a "contract enforcement"
error listing the mismatched column - before anything is written.

## 5. Where contracts are enforced

```
  producer repo            CI of producer            pipeline runtime        consumers
  ------------             --------------            ----------------        ---------
  contract.yml  -->  lint + compat check vs   -->  validate data on    -->  trust the
  (versioned)        previous version (breaking?)   every load; block        interface
                     dbt contract: build fails      or quarantine on FAIL
```

1. **Design time** - the contract lives in git, reviewed like code. Ideally in the
   *producer's* repo, with the consumer as a reviewer.
2. **CI time** - lint the contract; check backward compatibility against the previous
   version (removed column or changed type without a major version bump = fail);
   build with dbt contracts.
3. **Runtime** - validate each new load (`make dq`). On FAIL: stop publishing
   (circuit breaker), quarantine, or alert - the contract's severity decides.
4. **Streaming** - a schema registry (Confluent, Apicurio) with compatibility modes
   (BACKWARD, FORWARD, FULL) enforces the schema part at produce time for Avro/
   Protobuf topics.

## 6. Versioning and breaking changes

Use semantic versioning for contracts:

- **PATCH** (1.2.0 -> 1.2.1): documentation, tighter description; no data change.
- **MINOR** (1.2.0 -> 1.3.0): additive - a new optional column, a new allowed value
  that consumers can ignore (debatable: adding an enum value can break consumers with
  exhaustive CASE logic).
- **MAJOR** (1.x -> 2.0.0): breaking - rename/remove a column, change a type, change
  grain, change meaning. `dim_accounts` is at 2.0.0 because the raw `email` column
  was removed in favour of masked columns.

Process for a breaking change (the part interviewers care about):

1. Publish the new version **alongside** the old one. In dbt, model versions:

   ```yaml
   models:
     - name: fct_invoices
       latest_version: 2
       versions:
         - v: 1
           deprecation_date: 2027-03-31
         - v: 2
           columns:
             - include: all
               exclude: [amount_usd]
   ```

   `ref('fct_invoices', v=1)` keeps working; `ref('fct_invoices')` resolves to the
   latest; dbt warns consumers of deprecated versions.
2. Announce with a deprecation date; use lineage/exposures to find every consumer.
3. Migrate consumers; watch query logs to confirm v1 is no longer read.
4. Remove v1 after the date.

## 7. The human side

Contracts are as much an organizational tool as a technical one:

- **Ownership**: every contract names an owning team (`info.owner`) - the same groups
  as in `models/_groups.yml`.
- **Negotiation**: the consumer states needs (freshness, fields), the producer commits
  to what they can sustain. A contract nobody agreed to is just documentation.
- **Scope**: start with the few datasets that matter (revenue, customers), not every
  table. Contracts at the boundaries between teams give the most value: source
  systems -> data platform, and data platform -> consumers (public marts).

## 8. Pitfalls

- Writing contracts nobody enforces - they rot within weeks. Enforce in CI and at
  runtime from day one.
- Contracts that only cover schema. Most incidents are semantic (wrong values,
  missing rows), not structural.
- Putting contracts only on the consumer side - the producer must feel the failure.
- Over-tight rules (exact row counts, narrow ranges) that fail on normal variation and
  train people to ignore failures.
- No versioning: changing a contract in place is itself a breaking change.

## Check yourself

1. What does a data contract add on top of a dbt model contract?
2. What does `parse_contract` reject that a naive YAML load would accept?
3. Which models in this repo are contract-enforced, and why those?
4. Is adding a new allowed value to `invoice_status` breaking? Discuss.
5. Outline the steps to rename `amount_usd` to `total_usd` without breaking consumers.
6. Why must a PII column declare a masking policy?

**Answers**

1. Semantics (ranges, allowed values, uniqueness, patterns), SLAs (freshness,
   volume), ownership, governance metadata (classification, masking) and versioning,
   enforced on the data at runtime - not just names and types at build time.
2. Missing required keys, bad semver, unknown keys (typos), duplicate columns,
   invalid classification/masking, PII without masking, invalid regex, freshness on a
   non-existent column.
3. `dim_accounts`, `fct_invoices`, `rpt_saas_metrics_monthly` - the `access: public`
   models, i.e. the project's published interfaces.
4. Technically additive (MINOR), but consumers with exhaustive logic (CASE without
   ELSE, enum types) can break or silently mis-bucket rows, so announce it and treat
   it carefully; some teams treat enum changes as breaking.
5. Create v2 (dbt model version) with `total_usd`; keep v1 with a deprecation date;
   bump the data contract to 2.0.0; notify consumers found via lineage/exposures;
   migrate them; monitor usage; drop v1.
6. Classification without a protection rule is just a label; requiring a policy makes
   the contract fail fast if someone publishes PII without deciding how it is
   protected (enforced in `parse_contract`).
