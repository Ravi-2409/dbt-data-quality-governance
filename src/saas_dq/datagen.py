"""Deterministic generator for the fictional SaaS company "Lumen Metrics".

It simulates an operational database (accounts, plans, subscriptions), a billing system
(invoices, payments) and a product analytics stream (events), then writes them as CSV
files that play the role of a raw "landing zone" extract.

Two batches can be produced:

* batch 1 - the historical extract, everything that happened *before* ``as_of``.
* batch 2 - the delta extract for the ``as_of`` day: renewals, status changes of
  open invoices, new payments, new events, late-arriving events, plus two "incidents"
  (a new column appears and a null-rate spike) for the observability layer to catch.

Data quality issues are injected on purpose (duplicates, bad casing, orphans, negative
amounts, future timestamps, invalid emails...). The dbt staging layer cleans them and
the tests/observability layer detects them. Everything is driven by ``random.Random``
with a fixed seed, so the same ``seed`` and ``as_of`` always give the same files.
"""

from __future__ import annotations

import calendar
import csv
import random
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path

# --------------------------------------------------------------------------------------
# Static catalog
# --------------------------------------------------------------------------------------

# plan_id, tier, billing_period, price per seat per billing period (cents)
PLANS: list[tuple[str, str, str, int]] = [
    ("pln_starter_m", "starter", "monthly", 2_900),
    ("pln_starter_a", "starter", "annual", 29_000),
    ("pln_growth_m", "growth", "monthly", 7_900),
    ("pln_growth_a", "growth", "annual", 79_000),
    ("pln_enterprise_m", "enterprise", "monthly", 19_900),
    ("pln_enterprise_a", "enterprise", "annual", 199_000),
]
PLAN_BY_ID = {p[0]: p for p in PLANS}

TIER_WEIGHTS = {"starter": 0.55, "growth": 0.33, "enterprise": 0.12}
SEATS_RANGE = {"starter": (1, 5), "growth": (3, 20), "enterprise": (20, 120)}
MONTHLY_CHURN = {"starter": 0.045, "growth": 0.025, "enterprise": 0.01}
SEGMENT_BY_TIER = {"starter": "smb", "growth": "mid_market", "enterprise": "enterprise"}

COUNTRIES = [
    ("US", 0.45),
    ("GB", 0.12),
    ("DE", 0.10),
    ("FR", 0.07),
    ("IN", 0.08),
    ("CA", 0.06),
    ("AU", 0.05),
    ("BR", 0.04),
    ("JP", 0.03),
]
# Messy spellings an upstream form might produce; mapped back by the country seed.
COUNTRY_VARIANTS = {
    "US": ["us", " US ", "USA", "United States"],
    "GB": ["UK", "gb", "GBR"],
    "DE": ["de", "DEU", "Germany"],
}
INDUSTRIES = [
    "software",
    "retail",
    "healthcare",
    "fintech",
    "education",
    "media",
    "manufacturing",
    "logistics",
]
ADJ = [
    "Blue",
    "Bright",
    "Quiet",
    "Rapid",
    "North",
    "Silver",
    "Clever",
    "Golden",
    "Prime",
    "Open",
    "Lucky",
    "Solid",
    "Urban",
    "Green",
    "Swift",
    "Iron",
    "Coral",
    "Amber",
]
NOUN = [
    "Harbor",
    "Peak",
    "Field",
    "River",
    "Forge",
    "Pixel",
    "Cloud",
    "Signal",
    "Grove",
    "Bridge",
    "Atlas",
    "Orbit",
    "Canyon",
    "Beacon",
    "Meadow",
    "Summit",
    "Delta",
]
SUFFIX = ["Labs", "Inc", "Group", "Systems", "Studio", "Partners", "Works", "Analytics"]
FIRST = [
    "alex",
    "sam",
    "jordan",
    "taylor",
    "casey",
    "riley",
    "morgan",
    "jamie",
    "avery",
    "quinn",
    "drew",
    "rowan",
    "kai",
    "noa",
    "ari",
    "remy",
]
LAST = [
    "smith",
    "garcia",
    "chen",
    "patel",
    "mueller",
    "rossi",
    "kim",
    "silva",
    "novak",
    "cohen",
    "okafor",
    "larsen",
    "dubois",
    "tanaka",
]
EVENT_NAMES = [
    ("login", 0.30),
    ("view_dashboard", 0.28),
    ("create_report", 0.12),
    ("export_csv", 0.08),
    ("invite_user", 0.04),
    ("api_call", 0.18),
]
PLATFORMS = [("web", 0.62), ("ios", 0.14), ("android", 0.10), ("api", 0.14)]

HISTORY_DAYS = 540  # ~18 months of billing history
EVENT_DAYS = 45  # product events are only kept for the last 45 days


# --------------------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------------------


def add_months(d: date, months: int) -> date:
    """Add calendar months, clamping the day (Jan 31 + 1 month -> Feb 28/29)."""
    month_index = d.month - 1 + months
    year = d.year + month_index // 12
    month = month_index % 12 + 1
    day = min(d.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def ts(value: datetime | None) -> str:
    return "" if value is None else value.strftime("%Y-%m-%d %H:%M:%S")


def weighted(rng: random.Random, options: list[tuple[str, float]]) -> str:
    return rng.choices([o[0] for o in options], weights=[o[1] for o in options])[0]


def at(d: date, rng: random.Random, start_hour: int = 7, end_hour: int = 20) -> datetime:
    """A random time of day on date ``d``."""
    seconds = rng.randint(start_hour * 3600, end_hour * 3600 - 1)
    return datetime.combine(d, time()) + timedelta(seconds=seconds)


# --------------------------------------------------------------------------------------
# Simulation state
# --------------------------------------------------------------------------------------


@dataclass
class Subscription:
    subscription_id: str
    account_id: str
    plan_id: str
    seats: int
    started_at: datetime
    status: str = "active"
    canceled_at: datetime | None = None
    updated_at: datetime | None = None
    next_cycle: date | None = None

    def as_row(self) -> dict[str, str]:
        return {
            "subscription_id": self.subscription_id,
            "account_id": self.account_id,
            "plan_id": self.plan_id,
            "status": self.status,
            "seats": str(self.seats),
            "started_at": ts(self.started_at),
            "canceled_at": ts(self.canceled_at),
            "updated_at": ts(self.updated_at or self.started_at),
        }


@dataclass
class Dataset:
    """In-memory tables. Keys are table names, values are lists of row dicts."""

    tables: dict[str, list[dict[str, str]]] = field(default_factory=dict)

    def add(self, table: str, row: dict[str, str]) -> None:
        self.tables.setdefault(table, []).append(row)


COLUMNS = {
    "app_accounts": [
        "account_id",
        "account_name",
        "email",
        "country_code",
        "industry",
        "segment",
        "created_at",
        "updated_at",
    ],
    "app_plans": ["plan_id", "plan_name", "tier", "billing_period", "price_cents", "currency"],
    "app_subscriptions": [
        "subscription_id",
        "account_id",
        "plan_id",
        "status",
        "seats",
        "started_at",
        "canceled_at",
        "updated_at",
    ],
    "billing_invoices": [
        "invoice_id",
        "subscription_id",
        "account_id",
        "invoice_date",
        "period_start",
        "period_end",
        "amount_cents",
        "currency",
        "status",
        "updated_at",
    ],
    "billing_payments": ["payment_id", "invoice_id", "amount_cents", "method", "status", "paid_at"],
    "product_events": [
        "event_id",
        "account_id",
        "user_id",
        "event_name",
        "platform",
        "occurred_at",
    ],
}


class Simulator:
    """Simulates the business day by day (billing at month granularity)."""

    def __init__(self, seed: int, as_of: date, n_accounts: int) -> None:
        self.rng = random.Random(seed)
        self.as_of = as_of
        self.start = as_of - timedelta(days=HISTORY_DAYS)
        self.n_accounts = n_accounts
        self.data = Dataset()
        self.subs: list[Subscription] = []
        self.accounts: dict[str, dict[str, str]] = {}
        self.open_invoices: list[dict[str, str]] = []
        self._inv = 0
        self._pay = 0
        self._sub = 0
        self._evt = 0

    # ids ------------------------------------------------------------------------------
    def next_id(self, kind: str) -> str:
        if kind == "inv":
            self._inv += 1
            return f"inv_{self._inv:07d}"
        if kind == "pay":
            self._pay += 1
            return f"pay_{self._pay:07d}"
        if kind == "sub":
            self._sub += 1
            return f"sub_{self._sub:06d}"
        self._evt += 1
        return f"evt_{self._evt:08d}"

    # accounts -------------------------------------------------------------------------
    def make_accounts(self) -> None:
        rng = self.rng
        span = (self.as_of - timedelta(days=15) - self.start).days
        for i in range(1, self.n_accounts + 1):
            account_id = f"acc_{i:05d}"
            created = at(self.start + timedelta(days=rng.randint(0, span)), rng)
            tier = weighted(rng, list(TIER_WEIGHTS.items()))
            name = f"{rng.choice(ADJ)} {rng.choice(NOUN)} {rng.choice(SUFFIX)}"
            domain = name.lower().replace(" ", "") + ".example"
            email = f"{rng.choice(FIRST)}.{rng.choice(LAST)}@{domain}"
            self.accounts[account_id] = {
                "account_id": account_id,
                "account_name": name,
                "email": email,
                "country_code": weighted(rng, COUNTRIES),
                "industry": rng.choice(INDUSTRIES),
                "segment": SEGMENT_BY_TIER[tier],
                "created_at": ts(created),
                "updated_at": ts(created + timedelta(days=rng.randint(0, 30))),
                "_tier": tier,
            }

    # subscriptions + invoices -----------------------------------------------------------
    def start_subscription(self, account_id: str, tier: str, start_day: date) -> None:
        rng = self.rng
        annual = rng.random() < 0.25
        plan_id = f"pln_{tier}_{'a' if annual else 'm'}"
        lo, hi = SEATS_RANGE[tier]
        started = at(start_day, rng)
        sub = Subscription(
            self.next_id("sub"),
            account_id,
            plan_id,
            rng.randint(lo, hi),
            started,
            updated_at=started,
            next_cycle=start_day,
        )
        self.subs.append(sub)

    def bill_cycle(self, sub: Subscription, cycle_start: date) -> None:
        """Issue one invoice for the cycle starting on ``cycle_start``."""
        rng = self.rng
        _, _, period, price = PLAN_BY_ID[sub.plan_id]
        months = 12 if period == "annual" else 1
        period_end = add_months(cycle_start, months)
        days_old = (self.as_of - cycle_start).days
        roll = rng.random()
        if days_old <= 12 and roll < 0.45:
            status = "open"
        elif roll < 0.02:
            status = "void"
        elif roll < 0.045:
            status = "uncollectible"
        else:
            status = "paid"
        issued = datetime.combine(cycle_start, time(2, 0))
        invoice = {
            "invoice_id": self.next_id("inv"),
            "subscription_id": sub.subscription_id,
            "account_id": sub.account_id,
            "invoice_date": cycle_start.isoformat(),
            "period_start": cycle_start.isoformat(),
            "period_end": period_end.isoformat(),
            "amount_cents": str(price * sub.seats),
            "currency": "USD",
            "status": status,
            "updated_at": ts(issued),
        }
        if status == "paid":
            paid_at = issued + timedelta(hours=rng.randint(1, 96))
            if rng.random() < 0.05:  # a failed card attempt before the success
                self.data.add(
                    "billing_payments",
                    self.payment(invoice, "failed", paid_at - timedelta(hours=1)),
                )
            self.data.add("billing_payments", self.payment(invoice, "succeeded", paid_at))
            invoice["updated_at"] = ts(paid_at)
        elif status == "open":
            self.open_invoices.append(invoice)
        if status == "uncollectible" and sub.status == "active":
            sub.status, sub.updated_at = "past_due", issued
        elif status == "paid" and sub.status == "past_due":
            sub.status, sub.updated_at = "active", issued
        self.data.add("billing_invoices", invoice)

    def payment(self, invoice: dict[str, str], status: str, paid_at: datetime) -> dict:
        method = self.rng.choices(["card", "ach", "wire"], weights=[0.8, 0.15, 0.05])[0]
        return {
            "payment_id": self.next_id("pay"),
            "invoice_id": invoice["invoice_id"],
            "amount_cents": invoice["amount_cents"],
            "method": method,
            "status": status,
            "paid_at": ts(paid_at),
        }

    def evolve_at_renewal(self, sub: Subscription, cycle_start: date) -> bool:
        """Apply churn/expansion/contraction/upgrade at a renewal. Returns False on churn."""
        rng = self.rng
        tier = PLAN_BY_ID[sub.plan_id][1]
        period = PLAN_BY_ID[sub.plan_id][2]
        churn_p = MONTHLY_CHURN[tier] * (6 if period == "annual" else 1)
        roll = rng.random()
        when = at(cycle_start, rng, 0, 2)
        if roll < churn_p:
            sub.status, sub.canceled_at, sub.updated_at = "canceled", when, when
            return False
        if roll < churn_p + 0.07:  # expansion: more seats
            sub.seats = max(sub.seats + 1, int(sub.seats * rng.uniform(1.1, 1.4)))
            sub.updated_at = when
        elif roll < churn_p + 0.10:  # contraction: fewer seats
            sub.seats = max(1, int(sub.seats * rng.uniform(0.6, 0.9)))
            sub.updated_at = when
        elif roll < churn_p + 0.12 and tier != "enterprise":  # tier upgrade
            new_tier = "growth" if tier == "starter" else "enterprise"
            sub.plan_id = f"pln_{new_tier}_{'a' if period == 'annual' else 'm'}"
            sub.updated_at = when
        return True

    def run_billing(self, until: date) -> None:
        """Bill every subscription cycle with cycle_start < ``until``."""
        rng = self.rng
        for account_id, acc in self.accounts.items():
            start_day = datetime.fromisoformat(acc["created_at"]).date()
            self.start_subscription(account_id, acc["_tier"], start_day)
        i = 0
        while i < len(self.subs):  # list grows when churned customers come back
            sub = self.subs[i]
            i += 1
            months = 12 if PLAN_BY_ID[sub.plan_id][2] == "annual" else 1
            first = True
            while sub.next_cycle is not None and sub.next_cycle < until:
                cycle = sub.next_cycle
                if not first and not self.evolve_at_renewal(sub, cycle):
                    sub.next_cycle = None
                    if rng.random() < 0.2:  # reactivation 1-4 months later
                        back = add_months(cycle, rng.randint(1, 4))
                        if back < until:
                            tier = PLAN_BY_ID[sub.plan_id][1]
                            self.start_subscription(sub.account_id, tier, back)
                    break
                first = False
                self.bill_cycle(sub, cycle)
                sub.next_cycle = add_months(cycle, months)

    # events -----------------------------------------------------------------------------
    def active_on(self, day: date) -> list[Subscription]:
        out = []
        for s in self.subs:
            end = s.canceled_at.date() if s.canceled_at else None
            if s.started_at.date() <= day and (end is None or end > day):
                out.append(s)
        return out

    def events_for_day(
        self, day: date, platform_null_rate: float = 0.0, with_app_version: bool = False
    ) -> list[dict[str, str]]:
        rng = self.rng
        rows = []
        weekend = day.weekday() >= 5
        for sub in self.active_on(day):
            if rng.random() > (0.35 if weekend else 0.8):
                continue
            tier = PLAN_BY_ID[sub.plan_id][1]
            n_users = min(sub.seats, 8)
            n = rng.randint(1, {"starter": 3, "growth": 5, "enterprise": 8}[tier])
            for _ in range(n):
                platform = weighted(rng, PLATFORMS)
                if rng.random() < platform_null_rate:
                    platform = ""
                row = {
                    "event_id": self.next_id("evt"),
                    "account_id": sub.account_id,
                    "user_id": f"usr_{sub.account_id[4:]}_{rng.randint(1, n_users):02d}",
                    "event_name": weighted(rng, EVENT_NAMES),
                    "platform": platform,
                    "occurred_at": ts(at(day, rng, 0, 24)),
                }
                if with_app_version:
                    row["app_version"] = rng.choice(["5.2.0", "5.2.1", "5.3.0"])
                rows.append(row)
        return rows


# --------------------------------------------------------------------------------------
# Quality issue injection
# --------------------------------------------------------------------------------------


def inject_batch1_issues(data: Dataset, rng: random.Random, as_of: date) -> dict[str, int]:
    """Mutate the clean batch-1 data with realistic defects. Returns counts per issue."""
    counts: dict[str, int] = {}

    def bump(key: str, n: int = 1) -> None:
        counts[key] = counts.get(key, 0) + n

    accounts = data.tables["app_accounts"]
    for row in accounts:
        r = rng.random()
        if r < 0.05:
            row["email"] = f"  {row['email'].upper()} "
            bump("accounts_email_bad_casing")
        elif r < 0.06:
            row["email"] = row["email"].replace("@", ".at.")
            bump("accounts_email_invalid")
        if rng.random() < 0.08:
            row["industry"] = ""
            bump("accounts_industry_null")
        variants = COUNTRY_VARIANTS.get(row["country_code"])
        if variants and rng.random() < 0.3:
            row["country_code"] = rng.choice(variants)
            bump("accounts_country_variant")
    for row in rng.sample(accounts, k=max(1, len(accounts) // 50)):
        dup = dict(row)
        older = datetime.fromisoformat(row["updated_at"]) - timedelta(days=3)
        dup["updated_at"] = ts(older)  # an older version re-sent by the extractor
        dup["industry"] = "unknown_legacy"
        accounts.append(dup)
        bump("accounts_duplicate_id")

    subs = data.tables["app_subscriptions"]
    status_variants = {
        "active": ["Active", "ACTIVE ", " active"],
        "canceled": ["Cancelled", "CANCELED", "cancelled"],
    }
    for row in subs:
        if rng.random() < 0.06 and row["status"] in status_variants:
            row["status"] = rng.choice(status_variants[row["status"]])
            bump("subscriptions_status_variant")
    for k in range(3):
        orphan = dict(rng.choice(subs))
        orphan["subscription_id"] = f"sub_9{k:05d}"
        orphan["account_id"] = f"acc_9{k:04d}"  # account that does not exist
        subs.append(orphan)
        bump("subscriptions_orphan_account")
    for row in rng.sample([s for s in subs if s["canceled_at"]], k=2):
        started = datetime.fromisoformat(row["started_at"])
        row["canceled_at"] = ts(started - timedelta(days=5))
        bump("subscriptions_canceled_before_start")

    invoices = data.tables["billing_invoices"]
    for row in rng.sample(invoices, k=max(1, len(invoices) // 100)):
        invoices.append(dict(row))
        bump("invoices_exact_duplicate")
    for row in rng.sample(invoices, k=3):
        row["amount_cents"] = str(-abs(int(row["amount_cents"])))
        bump("invoices_negative_amount")
    for row in rng.sample(invoices, k=2):
        future = (as_of + timedelta(days=400)).isoformat()
        row["invoice_date"] = future
        bump("invoices_future_date")
    for row in rng.sample(invoices, k=10):
        row["currency"] = "usd"
        bump("invoices_currency_lowercase")

    payments = data.tables["billing_payments"]
    for k in range(3):
        orphan = dict(rng.choice(payments))
        orphan["payment_id"] = f"pay_9{k:06d}"
        orphan["invoice_id"] = f"inv_9{k:06d}"
        payments.append(orphan)
        bump("payments_orphan_invoice")
    for row in rng.sample(payments, k=4):
        row["amount_cents"] = ""
        bump("payments_null_amount")

    events = data.tables["product_events"]
    for row in rng.sample(events, k=max(1, len(events) // 100)):
        events.append(dict(row))  # at-least-once delivery -> duplicate event_id
        bump("events_duplicate_id")
    for row in rng.sample(events, k=max(1, len(events) // 50)):
        row["account_id"] = ""
        bump("events_null_account")
    for row in rng.sample(events, k=5):
        row["occurred_at"] = ts(datetime.combine(as_of + timedelta(days=30), time(12)))
        bump("events_future_timestamp")
    for row in rng.sample(events, k=max(1, len(events) // 40)):
        row["event_name"] = rng.choice([row["event_name"].upper(), row["event_name"].title()])
        bump("events_name_casing")
    return counts


# --------------------------------------------------------------------------------------
# Public API
# --------------------------------------------------------------------------------------


def build_batch1(seed: int, as_of: date, n_accounts: int) -> tuple[Simulator, dict]:
    sim = Simulator(seed, as_of, n_accounts)
    sim.make_accounts()
    sim.run_billing(until=as_of)
    for plan_id, tier, period, price in PLANS:
        sim.data.add(
            "app_plans",
            {
                "plan_id": plan_id,
                "plan_name": tier.title(),
                "tier": tier,
                "billing_period": period,
                "price_cents": str(price),
                "currency": "USD",
            },
        )
    for acc in sim.accounts.values():
        sim.data.add("app_accounts", {k: v for k, v in acc.items() if not k.startswith("_")})
    for sub in sim.subs:
        sim.data.add("app_subscriptions", sub.as_row())
    for offset in range(EVENT_DAYS, 0, -1):
        sim.data.tables.setdefault("product_events", []).extend(
            sim.events_for_day(as_of - timedelta(days=offset))
        )
    issues = inject_batch1_issues(sim.data, random.Random(seed + 1000), as_of)
    return sim, issues


def build_batch2(seed: int, as_of: date, n_accounts: int) -> tuple[Dataset, dict]:
    """Delta extract for the ``as_of`` day, consistent with batch 1."""
    sim, _ = build_batch1(seed, as_of, n_accounts)
    rng = random.Random(seed + 2000)
    sim.rng = rng
    delta = Dataset()
    counts: dict[str, int] = {}

    # 1) renewals due today -> new invoices (+ payments)
    sim.data = delta
    for sub in sim.subs:
        if sub.next_cycle == as_of and sub.status in ("active", "past_due"):
            sim.bill_cycle(sub, as_of)
            counts["renewal_invoices"] = counts.get("renewal_invoices", 0) + 1

    # 2) open invoices from batch 1 get paid today -> same invoice_id, new version
    for inv in sim.open_invoices:
        if inv["invoice_date"] < as_of.isoformat() and rng.random() < 0.6:
            paid_at = at(as_of, rng)
            updated = dict(inv, status="paid", updated_at=ts(paid_at))
            delta.add("billing_invoices", updated)
            delta.add("billing_payments", sim.payment(updated, "succeeded", paid_at))
            counts["invoices_paid_today"] = counts.get("invoices_paid_today", 0) + 1

    # 3) customers change their subscription today -> new SCD2 versions in the snapshot
    for sub in [s for s in sim.subs if s.status in ("active", "past_due")]:
        roll = rng.random()
        if roll > 0.06:
            continue
        when = at(as_of, rng)
        if roll < 0.015:
            sub.status, sub.canceled_at = "canceled", when
        elif roll < 0.045:
            sub.seats += rng.randint(1, 5)
        else:
            sub.seats = max(1, sub.seats - rng.randint(1, 3))
        sub.updated_at = when
        delta.add("app_subscriptions", sub.as_row())
        counts["subscription_changes"] = counts.get("subscription_changes", 0) + 1

    # 4) today's events: an SDK release adds `app_version` and breaks `platform`
    today = sim.events_for_day(as_of, platform_null_rate=0.4, with_app_version=True)
    # 5) late-arriving events from two days ago (mobile clients that were offline)
    late = sim.events_for_day(as_of - timedelta(days=2), with_app_version=True)[:150]
    delta.tables["product_events"] = today + late
    counts["events_today"] = len(today)
    counts["events_late_arriving"] = len(late)
    return delta, counts


def write_dataset(data: Dataset, out_dir: Path) -> dict[str, int]:
    """Write every table to ``out_dir/<table>.csv``. Returns row counts."""
    out_dir.mkdir(parents=True, exist_ok=True)
    written = {}
    for table, rows in sorted(data.tables.items()):
        columns = list(COLUMNS[table])
        extra = sorted({k for r in rows for k in r} - set(columns))
        columns += extra  # schema evolution: new columns go at the end
        with (out_dir / f"{table}.csv").open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=columns, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)
        written[table] = len(rows)
    return written


def generate(
    out_root: Path, seed: int, as_of: date, n_accounts: int, batch: int
) -> dict[str, dict[str, int]]:
    """Generate one batch into ``out_root/batch_<n>/``."""
    if batch == 1:
        sim, issues = build_batch1(seed, as_of, n_accounts)
        data = sim.data
    elif batch == 2:
        data, issues = build_batch2(seed, as_of, n_accounts)
    else:
        raise ValueError("batch must be 1 or 2")
    rows = write_dataset(data, out_root / f"batch_{batch}")
    return {"rows": rows, "issues": issues}
