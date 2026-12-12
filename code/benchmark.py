"""Comparability checks for historical client and peer reports."""

import re
from datetime import date


def engagement(r):
    events = {o["event"]: o for o in r["outcome_reports"]}
    row = next(
        events[x]
        for x in ("outbound_click", "engagement_interaction", "landing_engaged_session")
        if x in events
    )
    definition = row["measurement_definition"]
    start, end = map(date.fromisoformat, re.findall(r"\d{4}-\d\d-\d\d", definition))
    denom = (
        events["landing_page_session"]["count"]
        if "landing_page_session" in events
        else r["impressions"]
    )
    unit = "sessions" if "landing_page_session" in events else "impressions"
    return dict(
        metric=row["event"],
        numerator=row["count"],
        denominator=denom,
        unit=unit,
        percent=round(100 * row["count"] / denom, 4),
        window_days=(end - start).days + 1,
        start=str(start),
        end=str(end),
        status="partial_window" if "partial" in definition else "confirmed",
    )


def compare(q, rows, chosen):
    ref = next((x for x in rows if x["delivery_id"] + " " in q["question"]), None)
    if not ref or "reference extract" not in q["question"]:
        return "", None
    local, remote = engagement(chosen), engagement(ref)
    chosen["benchmark"] = local
    ref["benchmark"] = remote
    problems = [
        k for k in ["metric", "window_days", "unit", "status"] if local[k] != remote[k]
    ]
    problems.extend(
        k
        for k in ["audience", "region", "channel", "os", "language", "age_band"]
        if ref[k] != chosen[k]
    )

    def explain(r, v):
        label = v["metric"].replace("_", " ")
        return f"{r['delivery_id']} {v['window_days']}-day {label} rate {v['numerator']}/{v['denominator']} {v['unit']} ({v['percent']:.2f}%, {v['start']} to {v['end']})"

    intro = explain(ref, remote) + " vs " + explain(chosen, local) + ". "
    if problems:
        intro += (
            "Reject the target because "
            + ", ".join(x.replace("_", " ") for x in problems)
            + " differ."
        )
        if remote["status"] == "partial_window":
            intro += " The last day is incomplete."
    else:
        intro += "Use this only as a directional click benchmark for the matched audience, channel and seven-day definition."
    if ref["ad_source"] == "peer":
        actual = next(
            (o["event"] for o in ref["outcome_reports"] if o["stage"] == "outcome"),
            "unverified",
        )
        intro += (
            " Peer "
            + actual.replace("_", " ")
            + " results lack a matched client quality audit."
        )
    else:
        intro += " No qualifying-outcome or secondary basis for moving budget."
    return intro, ref


def inspiration(copy):
    cues = [
        ("free delivery", "bring the delivery terms into the first line"),
        ("in participating stores", "lead with where the featured item is available"),
        ("electrified workhorse", "open with a working van on a local delivery route"),
        ("breakfast deal", "show one complete breakfast pickup in the opening shot"),
        ("calls", "lead with a call in progress while the open-ear clip is visible"),
        ("inner circle", "open on the group conversation that carries over"),
        ("wrapped", "show the wrapped gift before the claim instructions"),
        (
            "payments",
            "open with one practice payment step explicitly labeled test mode",
        ),
        (
            "invoices",
            "lead with the time saved by a payment link in the assigned test exercise",
        ),
        ("when you give", "open with the featured product as a holiday gift"),
        ("mint", "show the available tiramisu variants side by side"),
    ]
    return next(
        (idea for cue, idea in cues if cue in copy.lower()),
        "lead with the product benefit before the offer",
    )
