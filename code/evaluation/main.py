"""Audit the generated CSV and recorded decisions against the original archive."""

import csv, json, math, sys, hashlib, re
from pathlib import Path
from datetime import date, timedelta
from collections import Counter
from decimal import Decimal

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from archive import BASE, DATA, Archive, read_csv
from decisions import allocate, groups, summarize

REPORT = BASE / "evaluation"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def shape(path, requests):
    raw = path.read_bytes()
    require(b"\r" not in raw, "Not LF")
    with (DATA / "output.csv").open(encoding="utf8") as template:
        header = next(csv.reader(template))
    with path.open(encoding="utf8") as saved:
        require(next(csv.reader(saved)) == header, "Header")
    records = read_csv(path)
    require(len(records) == len(requests) == 500, "Coverage")
    require(
        Counter(x["case_id"] for x in records)
        == Counter(x["case_id"] for x in requests),
        "Case IDs",
    )
    for p in records:
        for key in header:
            if key.endswith("_json"):
                require("\n" not in p[key], "Multiline JSON")
                p[key] = json.loads(p[key])
                require(
                    isinstance(p[key], list)
                    and all(isinstance(x, dict) for x in p[key]),
                    key,
                )
        p["unallocated_budget_usd"] = int(p["unallocated_budget_usd"])
    return {p["case_id"]: p for p in records}


def verify(q, plan, trace, db):
    rows = db.retrieve(q)
    indexed = {r["delivery_id"]: r for r in rows}
    budget = int(q["budget_usd"])
    key = lambda a: (a["scope"]["scope_id"], a["ad_variant_id"])
    refs = {x["source_id"] for x in plan["evidence_refs_json"] if x["detail"]}
    file, brief = db.briefs[q["campaign_id"]]
    require(
        trace["brief"] == file
        and trace["brief_sha256"] == hashlib.sha256(brief.encode()).hexdigest(),
        "Brief",
    )
    require(
        set(trace["retrieved"]) == refs
        and q["campaign_id"] in refs
        and q["case_id"] in refs,
        "Provenance",
    )
    require(trace["as_of"] == q["as_of"], "Cutoff")
    permitted = {q["case_id"], q["campaign_id"]}
    for r in rows:
        permitted.update([r["delivery_id"], r["scope_id"], r["ad_id"]])
        if r["limit"]:
            permitted.add(r["limit"]["limit_id"])
            require(r["limit"]["limit_id"] in refs, "Limit missing")
        for dataset, idfield in [
            ("outcome_reports", "report_id"),
            ("secondary_reports", "report_id"),
            ("ab_tests", "comparison_id"),
            ("video_segment_metrics", "segment_report_id"),
        ]:
            for row in r[dataset]:
                permitted.add(row[idfield])
                require(
                    row["reported_on"] <= q["as_of"] and row[idfield] in refs,
                    "Report provenance",
                )
        require(
            {r["delivery_id"], r["scope_id"], r["ad_id"]} <= refs, "Missing delivery"
        )
    for k in refs - permitted:
        require(
            k in db.ads
            and db.ads[k][0]["ad_source"] == "peer"
            and db.ads[k][0]["brand"] in q["question"],
            "Foreign citation",
        )
    require(
        all(s in refs for s in re.findall(r"delivery_\d+", q["question"])), "Benchmark"
    )
    metrics = {key(m): m for m in plan["decision_metrics_json"]}
    require(len(metrics) == len(plan["decision_metrics_json"]), "Duplicate metric")
    scores = {}
    for k, m in metrics.items():
        rs = [indexed[i] for i in m["delivery_ids"]]
        require(
            all((r["scope_id"], r["ad_id"]) == k for r in rs),
            "Pooled different placements",
        )
        require(len(rs) == len(set(m["delivery_ids"])), "Repeated delivery")
        spend = round(sum(x["spend_usd"] for x in rs), 2)
        require(spend == m["spend_usd"], "Spend")

        def latest(r, table, test):
            items = [x for x in r[table] if test(x) and x["reported_on"] <= q["as_of"]]
            return sorted(items, key=lambda x: x["reported_on"])[-1] if items else {}

        amounts = [
            latest(
                r,
                "outcome_reports",
                lambda x: (
                    x["stage"] == "outcome"
                    and x["event"] == q["success_event"]
                    and "Operational dashboard" not in str(x["measurement_definition"])
                ),
            ).get("count")
            for r in rs
        ]
        count = None if None in amounts else sum(amounts)
        require(count == m["qualifying_outcomes"], "Outcome snapshot")
        reports = [
            latest(
                r, "secondary_reports", lambda x: x["metric"] == q["secondary_metric"]
            )
            for r in rs
        ]

        def total(field):
            values = [x.get(field) for x in reports]
            return None if None in values else sum(values)

        n, d = total("numerator"), total("denominator")
        p, s = m["primary"], m["secondary"]
        require(
            p["name"] == q["objective"]
            and s["name"] == q["secondary_metric"]
            and s["limit"] == float(q["secondary_limit_pct"])
            and s["operator"] == q["secondary_operator"],
            "Metric identity",
        )
        require(n == s["numerator"] and d == s["denominator"], "Audit populations")
        if n is not None and d:
            ratio = 100 * n / d
            require(
                abs(ratio - s["value"]) < 0.0001 and s["status"] == "confirmed",
                "Secondary arithmetic",
            )
            require(
                s["meets_limit"]
                == (
                    ratio <= s["limit"]
                    if s["operator"] == "<="
                    else ratio >= s["limit"]
                ),
                "Limit result",
            )
        elif "worst_case_pct" in s:
            known, done = map(
                int,
                re.search(
                    r"records (\d+) misroutes among the (\d+)", q["question"]
                ).groups(),
            )
            require(
                s["worst_case_pct"] == 100 * (known + d - done) / d
                and s["meets_limit"] == (s["worst_case_pct"] <= s["limit"]),
                "Audit bounds",
            )
        else:
            require(
                s["meets_limit"] is None and s["value"] is None,
                "Unknown treated as zero",
            )
        value = count
        if p["status"] == "projected":
            price = rs[0]["limit"]["max_spend_usd"]
            value = int(Decimal(str(price)) * count / Decimal(str(spend)))
            require(
                value == m["projected_outcomes"] and price == m["booking_usd"],
                "Forecast floor",
            )
        if p["name"] == "net_value" and count is not None:
            coeff = m["contribution_per_outcome_usd"]
            require(
                coeff > 0
                and (
                    not q["outcome_value_usd"] or coeff == float(q["outcome_value_usd"])
                ),
                "Missing contribution",
            )
            value = value * (coeff - float(q["incentive_cost_usd"] or 0)) - m.get(
                "booking_usd", spend
            )
        if p["name"] == "cost_per_outcome":
            value = spend / count if count else None
        require(
            p["value"] is None if value is None else abs(value - p["value"]) < 0.0001,
            "Primary arithmetic",
        )
        scores[k] = (
            value
            if p["status"] == "projected"
            else (value if p["name"] == "net_value" else count) or 0
        ) / (1 if p["status"] == "projected" else spend)
    eligible = {
        (r["scope_id"], r["ad_id"]): r
        for r in rows
        if r["eligible"]
        and r["ad_source"] == "campaign"
        and r["campaign_id"] == q["campaign_id"]
    }
    require(eligible.keys() <= metrics.keys(), "Coverage of options")
    amounts = {key(a): a["allocation_usd"] for a in plan["allocations_json"]}
    require(
        len(amounts) == len(plan["allocations_json"])
        and amounts.keys() <= eligible.keys(),
        "Invalid booking",
    )
    used = Counter()
    forecast = Counter()
    shared_terms = re.findall(
        r"shared cap published and effective on (\S+) \w+ \$(\d+)", q["question"]
    )
    cap = min(
        budget,
        int(
            max((x for x in shared_terms if x[0] <= q["as_of"]), default=("", budget))[
                1
            ]
        ),
    )
    require(
        sum(amounts.values()) <= cap
        and budget - sum(amounts.values()) == plan["unallocated_budget_usd"],
        "Budget",
    )
    require(
        trace["balance"] == plan["unallocated_budget_usd"]
        and trace["funded"] == plan["allocations_json"],
        "Trace differs",
    )
    for k, usd in amounts.items():
        r = eligible[k]
        m = metrics[k]
        used[k[0]] += usd
        lim = r["limit"]
        require(
            0 < usd
            and (lim.get("max_spend_usd") is None or usd <= lim["max_spend_usd"])
            and lim.get("remaining_capacity") != 0,
            "Ad cap",
        )
        require(
            r["max_spend_usd"] is None or used[k[0]] <= r["max_spend_usd"], "Scope cap"
        )
        require(
            m["secondary"]["meets_limit"]
            and m["qualifying_outcomes"]
            and scores[k] > 0,
            "Unqualified spend",
        )
        if m["primary"]["status"] == "projected":
            require(len(amounts) == 1 and usd == m["booking_usd"], "Divided block")
        if "forecast" in m:
            f = m["forecast"]
            forecast.update({x: f[x] for x in ("installs", "uninstalls", "outcomes")})
            local = re.search(r"(\d+)% uninstall cap in every", q["question"])
            require(not local or f["uninstall_pct"] <= int(local[1]), "Local forecast")
    if forecast:
        require(
            100 * forecast["uninstalls"]
            <= float(q["secondary_limit_pct"]) * forecast["installs"],
            "Portfolio guardrail",
        )
    check = trace["review"]
    if check:
        require(all(k[1] == check["accepted"] for k in amounts), "Creative mismatch")
        require(
            any(
                c["ad_variant_id"] == check["accepted"] and c["reference"]
                for c in plan["creative_recommendations_json"]
            ),
            "No visual reference",
        )
        signals = [ad for ad, (hit, detail) in check["checks"].items() if hit]
        if len(signals) == 1:
            require(signals[0] == check["accepted"], "Contradicted by optical evidence")
        for k in amounts:
            r = eligible[k]
            if r["window"]:
                start, end = r["window"]
                ref = plan["creative_recommendations_json"][0]["reference"]
                require(f"{start / 1000:.3f}–{end / 1000:.3f}s" in ref, "Clip")
    # If a better eligible line could replace any booked dollar, reject the plan.
    if not forecast and "production is locked" not in q["question"]:
        for k, r in eligible.items():
            m = metrics[k]
            if check and check["accepted"] != k[1]:
                continue
            if (
                not m["secondary"]["meets_limit"]
                or not m.get("live_mode_audit", {}).get("passes", True)
                or scores[k] <= 0
            ):
                continue
            threshold = re.search(r"at least (\d+) confirmed outcomes", q["question"])
            if threshold and m["qualifying_outcomes"] < int(threshold[1]):
                continue
            adcap = r["limit"].get("max_spend_usd")
            if adcap is None:
                adcap = budget
            room = r["max_spend_usd"] if r["max_spend_usd"] is not None else budget
            if adcap <= amounts.get(k, 0) or r["limit"].get("remaining_capacity") == 0:
                continue
            require(
                not any(
                    scores[k] > scores[other] + 1e-8
                    and (other[0] == k[0] or used[k[0]] < room)
                    for other in amounts
                ),
                "Dominated allocation",
            )
            if "booking_usd" not in m:
                require(
                    sum(amounts.values()) == cap or used[k[0]] >= room,
                    "Unused eligible capacity",
                )
    tests = plan["comparisons_json"]
    assignments = [x for r in rows for x in r["ab_tests"]]
    require(
        {x["comparison_id"] for x in assignments}
        == {c["comparison_id"] for c in tests if c["status"] == "analyzed"},
        "Missing experiment",
    )
    for test in tests:
        require(
            len(test["arms"]) == 2 and test["varied"] and test["held_fixed"],
            "Experiment design",
        )
        if test["status"] == "analyzed":
            require(
                set(test["arms"]) == {x["arm_id"] for x in assignments}, "Arm identity"
            )
            require(
                all(a["delivery_id"] in test["finding"] for a in assignments),
                "Missing assignment",
            )
            if len({r["cta"] for r in rows if r["ab_tests"]}) > 1:
                require("CTA" in str(test["varied"]), "CTA confounding")
            if any("Refill delivery" in a["assignment_method"] for a in assignments):
                require("Do not pool" in test["finding"], "Invalid pool")
        else:
            require(
                test["comparison_id"] is None
                and q["secondary_metric"].replace("_", " ") in test["decision_rule"]
                and q["secondary_limit_pct"] + "%" in test["decision_rule"],
                "Switch rule",
            )
            if "fits_budget" in test:
                amount = test["estimated_cost_usd"]
                require(
                    test["available_for_test_usd"] == plan["unallocated_budget_usd"]
                    and test["fits_budget"]
                    == (amount <= plan["unallocated_budget_usd"]),
                    "Test budget",
                )
                require(
                    amount
                    <= float(
                        re.search(r"Testing allowance\*\* Up to USD ([\d.]+)", brief)[
                            1
                        ].rstrip(".")
                    ),
                    "Brief allowance",
                )
            for slot in test.get("alternatives", [test]):
                if "fits_deadline" in slot:
                    end = date.fromisoformat(slot["start_date"]) + timedelta(
                        days=math.ceil(slot["sample_per_arm"] / slot["per_arm_per_day"])
                        + slot["review_days"]
                    )
                    require(
                        slot["result_date"] == str(end)
                        and slot["fits_deadline"]
                        == (str(end) <= slot["result_deadline"])
                        and slot["fits_inventory"]
                        == (slot["sample_per_arm"] <= slot["available_per_arm"]),
                        "Timing or capacity",
                    )
    if "settled count of zero" in q["question"]:
        require(
            bool(tests)
            == any(metrics[k]["qualifying_outcomes"] == 0 for k in eligible),
            "Premature test",
        )
    if (
        "rollout-ready" in q["question"]
        or "draft creative question" in q["question"]
        or "per arm" in q["question"]
    ):
        require(sum(t["status"] == "proposed" for t in tests) == 1, "Follow-up missing")
    decisions = (
        ", ".join(f"{ad} in {sid} ${v}" for (sid, ad), v in amounts.items()) or "hold"
    )
    detail = " / ".join(t["status"] for t in tests) or "no test"
    return f"{len(refs)} sources through {q['as_of']}, {len(metrics)} options checked, {detail}. {decisions}, ${budget - sum(amounts.values())} left."


def sample_check(db):
    worked = {x["case_id"]: x for x in read_csv(DATA / "sample_output.csv")}
    correct = 0
    for q in read_csv(DATA / "sample_marketing_requests.csv"):
        a, _ = allocate(q, [summarize(q, g) for g in groups(db.retrieve(q))])
        got = sorted((c["row"]["scope_id"], c["row"]["ad_id"], usd) for c, usd in a)
        expected = sorted(
            (x["scope"]["scope_id"], x["ad_variant_id"], x["allocation_usd"])
            for x in json.loads(worked[q["case_id"]]["allocations_json"])
        )
        correct += got == expected
    return f"{correct}/{len(worked)} worked allocation sets matched exactly (scope, ad and amount)."


def evaluate():
    requests = read_csv(DATA / "marketing_requests.csv")
    db = Archive()
    plans = shape(BASE.parent / "output.csv", requests)
    traces = {
        tr["case_id"]: tr
        for tr in map(json.loads, (REPORT / "traces.jsonl").read_text().splitlines())
    }
    results = []
    errors = []
    for q in requests:
        k = q["case_id"]
        try:
            note = verify(q, plans[k], traces[k], db)
            results.append(f"| {k} | PASS | {note} |")
        except Exception as exc:
            errors.append((k, repr(exc)))
            results.append(f"| {k} | FAIL | {exc} |")
    intro = f"""# Campaign evaluation

{len(results) - len(errors)}/{len(results)} passed the local checks. {sample_check(db)}

The audit reopens the archive, verifies cutoff and provenance, recomputes metric arithmetic, checks caps and compares funded options with alternatives. It checks assignments, flags pooled refill cohorts, and reviews proposed experiments for switch rules and feasibility. The planner and evaluator share archive retrieval. Pixel interpretation and qualitative wording are only partly checked. A pass is not an official score.

| Case | Verdict | Evidence, reasoning and decision |
|---|---|---|
"""
    (REPORT / "evaluation.md").write_text(
        intro + "\n".join(results) + "\n", encoding="utf8"
    )
    print(intro.splitlines()[2])
    if errors:
        raise ValueError(errors[:12])


if __name__ == "__main__":
    evaluate()
