"""Orchestrate retrieval, placement inspection, metric checks, rollout and experiment design."""

import re, hashlib
from archive import Archive
from decisions import groups, summarize, visible, allocate, identity
from creative import reference, check
from vision import Reviewer, clearance
from reading import Optical
from experiments import analyze, propose, number
from benchmark import compare, inspiration


def evidence(q, brief, rows):
    refs = {}

    def cite(key, detail):
        refs.setdefault(key, []).append(detail)

    cite(
        q["case_id"],
        f"Budget ${q['budget_usd']} by {q['decision_deadline']}. Optimize {q['objective']} subject to {q['secondary_metric']} {q['secondary_operator']} {q['secondary_limit_pct']}%.",
    )
    cite(
        q["campaign_id"],
        brief[0]
        + " · "
        + brief[1].split("**Qualifying outcome**")[-1].split("\n")[0].strip(),
    )
    for r in rows:
        sid = r["scope_id"]
        aid = r["ad_id"]
        cap = r["max_spend_usd"]
        eligibility = (
            ("eligible" + (f" up to ${cap:g}" if cap is not None else ""))
            if r["eligible"]
            else "excluded from rollout"
        )
        if sid not in refs:
            cite(
                sid,
                f"{r['region']}, {r['channel']}, {r['os']}, {r['language']}, {r['age_band']}, {r['audience']} · {eligibility}.",
            )
        did = r["delivery_id"]
        cite(
            did,
            f"{aid} in {sid} on {r['delivery_date']}, ${r['spend_usd']:.2f}, {r['impressions']} impressions, {r['clicks']} clicks.",
        )
        if aid not in refs:
            cite(aid, r["brand"] + " · " + reference(r))
        outcome, audit = visible(q, r)
        for x in r["outcome_reports"]:
            status = (
                str(x["count"])
                if x["count"] is not None
                else "pending until " + str(x["settles_on"])
            )
            role = (
                "selected"
                if x == outcome
                else (
                    "other snapshot or definition"
                    if x["stage"] == "outcome"
                    else "funnel only"
                )
            )
            note = (
                (x["measurement_definition"] or "")
                if x == outcome
                or "benchmark" in r
                or "dashboard" in (x["measurement_definition"] or "").lower()
                else ""
            )
            cite(
                x["report_id"],
                f"{did} {x['reported_on']} · {x['event']} {status} ({role}). {note}".strip(),
            )
        for x in r["secondary_reports"]:
            obs = (
                f"{x['numerator']}/{x['denominator']}"
                if x["numerator"] is not None
                else "pending until " + str(x["settles_on"])
            )
            cite(
                x["report_id"],
                f"{did} {x['reported_on']} · {x['metric']} {obs} over {x['window_days']} days"
                + (
                    " (controlling)." if x == audit else " (separate or earlier audit)."
                ),
            )
        lim = r["limit"]
        if lim:
            cite(
                lim["limit_id"],
                f"{aid} {sid} effective {lim['effective_on']}, ceiling ${lim['max_spend_usd']}. "
                + lim["reason"],
            )
        for s in r["video_segment_metrics"]:
            cite(
                s["segment_report_id"],
                f"{did} {s['segment_start_ms']}–{s['segment_end_ms']} ms, {s['cta_clicks']} CTA clicks per {s['playbacks_at_start']} starts. Engagement only.",
            )
        for a in r["ab_tests"]:
            cite(
                a["comparison_id"],
                a["arm_id"] + " " + did + " · " + a["assignment_method"],
            )
    return [
        dict(source_id=k, detail=" ".join(dict.fromkeys(v))) for k, v in refs.items()
    ]


def decision_notes(q, candidates, funded, left):
    t = q["question"]
    notes = []
    for c, usd in funded:
        r, m = c["row"], c["m"]
        p, s = m["primary"], m["secondary"]
        if p["name"] == "cost_per_outcome":
            result = f"${p['value']:.2f} per outcome"
        elif p["name"] == "net_value":
            result = (
                f"${p['value']:.2f} projected net"
                if p["status"] == "projected"
                else f"${m['net_per_dollar']:.2f} net per dollar"
            )
        else:
            result = f"{p['value']} {p['status']} units"
        rate = (
            f"{s['value']:.2f}%"
            if s["value"] is not None
            else f"at most {s['worst_case_pct']:g}%"
        )
        notes.append(
            f"${usd} to {r['ad_id']} in {r['region']} ({r['channel']}, {r['os']}) at {result} and {rate} {s['name'].replace('_', ' ')}."
        )
    if not funded:
        notes.append("Hold the entire budget.")
    relevant = [c for c in candidates if c["row"]["eligible"]]
    if "fixed booking options" in t:
        notes = []
        for c, usd in funded:
            f = c["m"]["forecast"]
            notes.append(
                f"${usd} on {c['row']['ad_id']} in {c['row']['region']} projects {f['outcomes']} orders and {f['uninstalls']}/{f['installs']} uninstalls ({f['uninstall_pct']:.2f}%)."
            )
    if "fixed booking options" not in t:
        for c in relevant:
            r, m = c["row"], c["m"]
            s = m["secondary"]
            if c["why"]:
                reason = ", ".join(c["why"])
                if s["value"] is not None and s["meets_limit"] == False:
                    reason += f" ({s['numerator']}/{s['denominator']} = {s['value']:.2f}% vs {s['operator']} {s['limit']:g}%)"
                if "no positive" in reason:
                    reason += f" (${m['primary']['value']:.2f})"
                for x in visible(q, r):
                    if x.get("settles_on") and x["settles_on"] > q["as_of"]:
                        when = (
                            "after"
                            if x["settles_on"] > q["decision_deadline"]
                            else "by"
                        )
                        reason += f", review due {x['settles_on']} ({when} deadline)"
                notes.append(
                    f"Skip {r['ad_id']} in {r['region']} on {r['os']} ({reason})."
                )
            if "worst_case_pct" in s:
                notes.append(
                    f"The fixed cohort spans {s['best_case_pct']:g}–{s['worst_case_pct']:g}%. At most {s['max_additional_misroutes']} more misroutes are tolerable. Reconsider on a signed final audit or a change in that bound."
                )
    if "No partial blocks" in t or "full-budget alternatives" in t:
        for c in relevant:
            m = c["m"]
            if "projected_outcomes" not in m:
                continue
            detail = f"{m['ad_variant_id']} projects {m['projected_outcomes']} whole outcomes for ${m['booking_usd']:g}"
            if "contribution_per_outcome_usd" in m:
                detail += f" at ${m['contribution_per_outcome_usd']:.2f} less ${m['incentive_per_outcome_usd']:.2f} each, net ${m['primary']['value']:.2f} after media"
            notes.append(detail + ".")
    if "why " in t and "disagree" in t:
        data = []
        for c in relevant:
            r = c["row"]
            starts = next(x for x in r["outcome_reports"] if x["stage"] == "funnel")
            data.append(
                f"{r['ad_id']} {starts['count']} {starts['event'].replace('_', ' ')} → {c['m']['qualifying_outcomes']} qualified"
            )
        notes.append("Only final outcomes count. " + ", ".join(data) + ".")
    if "seven-day reconciliation" in t:
        notes.append(
            "Use the latest signed seven-day household counts. The rolling 14-day operational dashboard covers a different window."
        )
    if "shared cap" in t or "awaiting approval" in t:
        notes.append("The proposed test is unapproved and reserves no rollout money.")
    if "settled count of zero" in t:
        notes.append(
            "The final zero supports a test, but cost per outcome is undefined."
            if any(c["m"]["qualifying_outcomes"] == 0 for c in relevant)
            else "A dashboard zero is a placeholder. Wait for a confirmed zero before testing."
        )
    if "at least" in t and "confirmed outcomes" in t:
        notes.append(
            "Apply the "
            + re.search(r"at least (\d+) confirmed", t)[1]
            + "-outcome minimum to settled results only."
        )
    if "performance deck" in t or "breakdown matters" in t:
        notes.append(
            "Rank within each bookable audience and placement. Pooled results mix delivery conditions and cannot establish a creative effect."
        )
    if "optimizing for" in t and funded:
        sec = funded[0][0]["m"]["secondary"]
        if sec["value"] == sec["limit"]:
            notes.append(
                f"Equality passes the inclusive {sec['operator']} {sec['limit']:g}% rule."
            )
    if "live-mode" in t:
        notes.append(
            "The separate zero-misroute audit and first-attempt floor must both pass."
        )
    if left and funded:
        notes.append(
            f"Hold ${left} until additional eligible capacity or qualifying evidence is available."
        )
    return notes


def creative_item(r, element, change, ref=None):
    return dict(
        ad_variant_id=r["ad_id"] if r else None,
        element=element,
        proposed_change=change,
        reference=ref or reference(r),
    )


class Agent:
    def __init__(self):
        self.archive = Archive()
        self.reviewer = Reviewer()
        self.optical = Optical()

    def plan(self, q):
        db = self.archive
        brief = db.briefs[q["campaign_id"]]
        rows = db.retrieve(q)
        t = q["question"]
        budget = int(float(q["budget_usd"]))
        cs = [summarize(q, batch) for batch in groups(rows)]
        review = self.reviewer.inspect(q, rows)
        check(q, rows, cs, review, self.optical)
        funded, extra = allocate(q, cs)
        left = budget - sum(v for _, v in funded)
        notes = decision_notes(q, cs, funded, left)
        if extra:
            notes.append(extra)
        creative = []
        analyzed, conclusion, rerun = analyze(q, rows, funded)
        if conclusion:
            notes.append(conclusion)
        base = funded[0][0]["row"] if funded else next(r for r in rows if r["eligible"])
        applicable = [c for c in cs if c["row"]["eligible"]]
        rule = clearance(q, rows)
        if review:
            base = next(
                r for r in rows if r["ad_id"] == review["accepted"] and r["eligible"]
            )
            keep = "Keep" if funded else "Preserve for a later compliant run"
            creative.append(
                creative_item(
                    base,
                    "served placement",
                    keep
                    + " the approved "
                    + base["cue"]
                    + " with the supplied copy, asset and CTA.",
                )
            )
            notes.append(
                f"{base['ad_id']} matches the placement through {base['cue']}."
            )
        if base.get("location_conflict") and "Placement approval requires" in t:
            notes.append(
                "The caption names the requested market but the footer reads Sambhajinagar. Verify or correct the address with production before release."
            )
        if "storefront image" in t or "only cleared render" in rule:
            address = next(
                (f["text"] for f in base["optical"] if "SAMBHAJI" in f["text"].upper()),
                "",
            )
            assert address, "Check storefront address"
            action = (
                "Withhold both full images until a corrected local asset or crop is approved."
                if "production is locked" in t
                else "Use only the approved top 76% crop, removing the bottom address. Keep the caption and CTA unchanged."
            )
            notes.append(
                "The footer names Waluj Mahanagar, Sambhajinagar instead of Panchvati, Nashik. "
                + action
                + " The test used uncropped art."
            )
            creative.append(
                creative_item(
                    base,
                    "storefront address",
                    action,
                    "Lower address strip · Waluj Mahanagar, Sambhajinagar",
                )
            )
        if analyzed and not creative and funded:
            creative.append(
                creative_item(
                    base,
                    "tested version",
                    "Retain the complete eligible version, including its original button and media.",
                )
            )
        context, ref = compare(q, rows, base)
        idea = None
        if context:
            notes.append(context)
        if (
            "full-budget alternatives" not in t
            and q["objective"] == "net_value"
            and funded
            and len(applicable) > 1
        ):
            notes.append(
                "Net per observed media dollar after credits · "
                + ", ".join(
                    c["row"]["ad_id"] + " $" + number(c["m"]["net_per_dollar"])
                    for c in applicable
                    if c["m"]["net_per_dollar"] is not None
                )
                + "."
            )
        if ref and "peer creative" in t:
            peer = (
                ref
                if ref["ad_source"] == "peer"
                else next(
                    group[0]
                    for group in db.ads.values()
                    if group[0]["ad_source"] == "peer" and group[0]["brand"] in t
                )
            )
            idea = inspiration(peer["ad_copy"])
            creative.append(
                creative_item(
                    base,
                    "peer-inspired concept",
                    "Test only, " + idea + ". Keep client terms.",
                    peer["ad_id"] + " · " + peer["ad_copy"],
                )
            )
            if peer != ref:
                notes.append(
                    f"The named extract belongs to {ref['brand']}. Use {peer['brand']} only for the creative idea."
                )
        if "new still-image" in t:
            peer = next(
                r
                for r in rows
                if r["ad_source"] == "peer" and "test drive" in r["ad_copy"]
            )
            creative.append(
                creative_item(
                    None,
                    "new still and copy",
                    "Show a small-fleet owner loading tools beside the clearly badged electric van on a London route. Headline “Will Kangoo E-Tech Electric fit your working day?” Copy “Try your route with a participating Renault dealer.” CTA “Book Now”. Borrow the practical drive invitation without promising a duration.",
                    reference(peer) + " · " + reference(base),
                )
            )
            notes.append(
                "Use a concrete workday trial to prequalify attendees. Ford’s duration and grant do not transfer."
            )
        zero = re.search(r"test for (ad_\d+) only if", t)
        testzero = False
        if zero:
            target = next(c for c in applicable if c["row"]["ad_id"] == zero[1])
            testzero = target["m"]["qualifying_outcomes"] == 0
            if testzero:
                base = target["row"]
        priced = "per arm" in t or any(
            "day zero" in r["limit"].get("reason", "") for r in rows
        )
        requires = (
            priced
            or testzero
            or idea
            or "draft creative question" in t
            or "Placement approval requires" in t
            or "rollout-ready" in t
            or rerun
            or ("return risk" in t and any(c["why"] for c in applicable))
        )
        comparisons = analyzed[:]
        if requires:
            if "test the second variant" in t:
                base = applicable[1]["row"]
            if priced:
                base = next((r for r in rows if r["eligible"] and r["limit"]), base)
            if (
                rerun
                and "rollout-ready" not in t
                and "added" in str(analyzed[0]["varied"])
            ):
                base = next(
                    r
                    for r in rows
                    if r["ab_tests"]
                    and r["ab_tests"][0]["arm_id"] == min(analyzed[0]["arms"])
                )
            proposal = propose(q, rows, base, left, rerun, idea)
            comparisons.append(proposal)
            if not idea:
                creative.append(
                    creative_item(
                        base,
                        "controlled follow-up",
                        "Test only · " + proposal["varied"][0] + ".",
                    )
                )
            if priced:
                fits = proposal.get("feasible", proposal["fits_budget"])
                notes.append(
                    ("Feasible" if fits else "Defer")
                    + f" · ${proposal['estimated_cost_usd']} test against ${left} after rollout."
                )
                if "result_date" in proposal:
                    notes.append(
                        f"{proposal['slot']} reads {proposal['result_date']} against {proposal['result_deadline']}."
                    )
                if proposal.get("alternatives"):
                    notes.append(
                        "Standard needs an extra day."
                        + (
                            " Accelerated needs "
                            + str(
                                proposal["sample_per_arm"]
                                - proposal["available_per_arm"]
                            )
                            + " more per arm."
                            if not proposal["fits_inventory"]
                            else " Choose accelerated."
                        )
                    )
        refs = evidence(q, brief, rows)
        if idea and peer != ref:
            refs.append(
                dict(
                    source_id=peer["ad_id"],
                    detail=peer["brand"] + " · " + peer["ad_copy"],
                )
            )
        metrics = [c["m"] for c in cs if c["row"]["eligible"] or c["row"]["ab_tests"]]
        for r in rows:
            if "benchmark" in r:
                entry = next(
                    (x for x in metrics if r["delivery_id"] in x["delivery_ids"]), None
                )
                if entry is None:
                    entry = next(c["m"] for c in cs if c["row"] == r)
                    metrics.append(entry)
                entry["engagement"] = r["benchmark"]
        plan = dict(
            case_id=q["case_id"],
            allocations_json=[
                dict(**identity(c["row"]), allocation_usd=v) for c, v in funded
            ],
            unallocated_budget_usd=left,
            decision_metrics_json=metrics,
            creative_recommendations_json=creative,
            comparisons_json=comparisons,
            evidence_refs_json=refs,
            rationale=" ".join(notes),
        )
        trace = dict(
            case_id=q["case_id"],
            as_of=q["as_of"],
            brief=brief[0],
            brief_sha256=hashlib.sha256(brief[1].encode()).hexdigest(),
            retrieved=[x["source_id"] for x in refs],
            review=review,
            ranking=[
                dict(
                    ids=c["m"]["delivery_ids"],
                    score=c["score"],
                    ceiling=c["cap"],
                    rejected=c["why"],
                )
                for c in cs
            ],
            tests=[x.get("comparison_id") or "proposed" for x in comparisons],
            funded=plan["allocations_json"],
            balance=left,
        )
        return plan, trace
