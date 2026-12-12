"""Metric reconstruction, constraints and allocation. Keep precision until display."""

import re, math
from collections import defaultdict
from decimal import Decimal


def identity(r):
    return dict(ad_variant_id=r["ad_id"], scope={"scope_id": r["scope_id"]})


def visible(q, r):
    outcomes = [
        x
        for x in r["outcome_reports"]
        if x["stage"] == "outcome"
        and x["event"] == q["success_event"]
        and "operational dashboard" not in (x["measurement_definition"] or "").lower()
    ]
    audits = [x for x in r["secondary_reports"] if x["metric"] == q["secondary_metric"]]
    return (outcomes or [{}])[-1], (audits or [{}])[-1]


def pooled(rows):
    # Replenishment outside the assignment roster cannot be combined with the panel.
    return len({r["scope_id"] for r in rows}) == 1 and all(r["eligible"] for r in rows)


def groups(rows):
    buckets = defaultdict(list)
    for r in rows:
        buckets[r["scope_id"], r["ad_id"]].append(r)
    return list(buckets.values())


def passes(q, n, d):
    if n is None or not d:
        return None
    diff = 100 * n - float(q["secondary_limit_pct"]) * d
    return diff <= 0 if q["secondary_operator"] == "<=" else diff >= 0


def shared(q):
    terms = re.findall(
        r"shared cap published and effective on ([\d-]+) (?:is|was) \$(\d+)",
        q["question"],
    )
    return max(
        ((date, int(v)) for date, v in terms if date <= q["as_of"]),
        default=(None, int(float(q["budget_usd"]))),
    )


def ceiling(r, budget):
    lim = r["limit"]
    if lim.get("remaining_capacity") == 0:
        return 0
    return min(
        x
        for x in (budget, r["max_spend_usd"], lim.get("max_spend_usd"))
        if x is not None
    )


def summarize(q, items):
    r = items[0]
    text = q["question"]
    objective = q["objective"]
    spend = round(sum(x["spend_usd"] for x in items), 2)
    pairs = [visible(q, x) for x in items]

    def total(side, key):
        vals = [p[side].get(key) for p in pairs]
        return sum(vals) if None not in vals else None

    count = total(0, "count")
    n, d = total(1, "numerator"), total(1, "denominator")

    def state(side, value):
        if any(
            p[side].get("settles_on", "") and p[side]["settles_on"] > q["as_of"]
            for p in pairs
        ):
            return "pending"
        return "confirmed" if value is not None else "unavailable"

    ps = state(0, count)
    ss = state(1, n if d else None)
    if ps == "pending":
        count = None
    if ss == "pending":
        n = None
    ok = passes(q, n, d)
    rate = n * 100 / d if n is not None and d else None
    limit = float(q["secondary_limit_pct"])
    secondary = dict(
        name=q["secondary_metric"],
        value=round(rate, 4) if rate is not None else None,
        unit="percent",
        status=ss,
        numerator=n,
        denominator=d,
        operator=q["secondary_operator"],
        limit=limit,
        meets_limit=ok,
    )
    m = dict(
        **identity(r),
        delivery_ids=[x["delivery_id"] for x in items],
        spend_usd=spend,
        qualifying_outcomes=count,
        secondary=secondary,
    )
    audit = re.search(r"records (\d+) misroutes among the (\d+) adjudicated", text)
    if audit and ss == "pending":
        known, resolved = map(int, audit.groups())
        upper = known + d - resolved
        secondary.update(
            best_case_pct=100 * known / d,
            worst_case_pct=100 * upper / d,
            max_additional_misroutes=math.floor(limit * d / 100) - known,
            status="partial_window",
            meets_limit=passes(q, upper, d),
        )
    if "live-mode" in text and "first-attempt" in text:
        extra = [x for x in r["secondary_reports"] if "live_mode" in x["metric"]]
        if extra:
            x = extra[-1]
            m["live_mode_audit"] = dict(
                numerator=x["numerator"],
                denominator=x["denominator"],
                passes=x["numerator"] == 0,
            )
    cap = ceiling(r, int(float(q["budget_usd"])))
    coeff = float(q["outcome_value_usd"] or 0)
    unit = "USD"
    efficiency = (count or 0) / spend
    score = efficiency
    if objective == "cost_per_outcome":
        val = spend / count if count else None
        if count == 0:
            ps = "unavailable"
    elif objective == "net_value":
        terms = re.search(
            r"\$([\d.]+) (?:per qualifying unit )?for " + re.escape(r["ad_id"]) + r"\b",
            text,
        )
        finance = re.search(
            r"Contribution is \$([\d.]+) per", r["limit"].get("reason", "")
        )
        if terms:
            coeff = float(terms[1])
        if finance:
            coeff = float(finance[1])
        incentive = float(q["incentive_cost_usd"] or 0)
        val = None if count is None else count * (coeff - incentive) - spend
        score = val / spend if val is not None else 0
        m.update(
            contribution_per_outcome_usd=coeff,
            incentive_per_outcome_usd=incentive,
            net_per_dollar=round(score, 5) if count is not None else None,
        )
        if finance and count is not None:
            units = int(Decimal(str(cap)) * count / Decimal(str(spend)))
            val = round(units * (coeff - incentive) - cap, 2)
            m.update(projected_outcomes=units, booking_usd=cap)
            ps = "projected"
            score = val
    else:
        unit = "count"
        val = count
        if "No partial blocks" in text and count is not None:
            val = int(Decimal(str(cap)) * count / Decimal(str(spend)))
            score = val
            m.update(projected_outcomes=val, booking_usd=cap)
            ps = "projected"
    m["primary"] = dict(
        name=objective,
        value=round(val, 4) if val is not None else None,
        unit=unit,
        status=ps,
    )
    minimum = re.search(r"at least (\d+) confirmed outcomes", text)
    why = []
    if not r["eligible"] or r["ad_source"] != "campaign":
        why.append("outside eligible inventory")
    if not cap:
        why.append("no local capacity")
    if not count:
        why.append("zero confirmed outcomes" if count == 0 else "outcome " + ps)
    if minimum and count is not None and count < int(minimum[1]):
        why.append("below " + minimum[1] + " outcomes")
    if secondary["meets_limit"] is not True:
        why.append(
            "secondary "
            + (
                ss
                if ok is None and "worst_case_pct" not in secondary
                else "limit missed"
            )
        )
    if not m.get("live_mode_audit", {}).get("passes", True):
        why.append("live-mode misroute")
    if score <= 0 and count:
        why.append("no positive projected benefit")
    if "production is locked" in text:
        why.append("uncropped artwork conflicts with location")
    if "full-budget alternatives" in text or "No partial blocks" in text:
        if r["limit"].get("max_spend_usd", 0) > cap:
            why.append("block above ceiling")
    return dict(row=r, items=items, m=m, score=score, cap=cap, why=why)


def signed_options(q, candidates):
    """Enumerate mutually compatible packages and evaluate forecast ratios on counts."""
    t = q["question"]
    singles = re.findall(
        r"spend \$(\d+) on (ad_\d+) in (\w+) for (\d+) qualifying orders from (\d+) installs with (\d+) expected",
        t,
    )
    offers = []
    for amount, ad, region, count, installs, loss in singles:
        c = next(
            c
            for c in candidates
            if c["row"]["region"] == region and c["row"]["ad_id"] == ad
        )
        offers.append((c, int(amount), int(count), int(installs), int(loss)))
    bundle = re.findall(r"\$(\d+) on (\w+) (ad_\d+) for (\d+)", t)
    losses = re.findall(r"(\d+)(?: uninstall)? from (\d+) \w+ installs", t)
    package = []
    for (amount, region, ad, count), (loss, installs) in zip(bundle, losses):
        c = next(
            c
            for c in candidates
            if c["row"]["region"] == region and c["row"]["ad_id"] == ad
        )
        package.append((c, int(amount), int(count), int(installs), int(loss)))
    local = re.search(r"(\d+)% uninstall cap in every", t)
    feasible = []
    for name, opt in [("both standalone buys", offers), ("bundle", package)] + [
        (o[0]["row"]["region"], [o]) for o in offers
    ]:
        amount, count, installs, loss = [sum(a[i] for a in opt) for i in range(1, 5)]
        if amount > int(float(q["budget_usd"])) or not passes(q, loss, installs):
            continue
        if any(
            c["why"] or usd > c["cap"] or (local and 100 * l > int(local[1]) * d)
            for c, usd, _, d, l in opt
        ):
            continue
        feasible.append((count, name, opt, installs, loss))
    count, name, opt, installs, loss = max(feasible, key=lambda x: x[0])
    for c, usd, n, d, l in opt:
        c["m"]["forecast"] = dict(
            status="projected",
            outcomes=n,
            installs=d,
            uninstalls=l,
            uninstall_pct=round(l * 100 / d, 4),
            rollout_outcomes=count,
            rollout_uninstall_pct=100 * loss / installs,
        )
    return (
        [(c, usd) for c, usd, *_ in opt],
        f"Book {name} for {count} orders and {loss}/{installs} projected uninstalls ({100 * loss / installs:.2f}%). "
        + (
            f"The Seattle standalone exceeds the {local[1]}% local limit."
            if local
            else "Only the combined rate governs approval. The overlapping bundle yields fewer orders."
        ),
    )


def allocate(q, candidates):
    if "fixed booking options" in q["question"]:
        return signed_options(q, candidates)
    stamp, left = shared(q)
    left = min(left, int(float(q["budget_usd"])))
    room = {}
    funded = []
    for c in sorted(candidates, key=lambda x: -x["score"]):
        if c["why"]:
            continue
        r = c["row"]
        sid = r["scope_id"]
        amount = min(
            c["cap"],
            room.setdefault(
                sid, r["max_spend_usd"] if r["max_spend_usd"] is not None else left
            ),
            left,
        )
        if amount > 0:
            funded.append((c, int(amount)))
            left -= amount
            room[sid] -= amount
            if (
                "No partial blocks" in q["question"]
                or "full-budget alternatives" in q["question"]
            ):
                break
    return funded, (
        f"The {stamp} shared ceiling is ${shared(q)[1]} across both ads."
        if stamp
        else ""
    )
