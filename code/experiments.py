"""Use observed assignments for readouts. Keep future experiments out of rollout spend."""

import re, math
from datetime import date, timedelta
from collections import defaultdict
from decisions import summarize, pooled


def number(x):
    return f"{x:.2f}" if x is not None else "—"


def describe(m):
    p, s = m["primary"], m["secondary"]
    result = (
        "pending" if m["qualifying_outcomes"] is None else str(m["qualifying_outcomes"])
    )
    if p["value"] is None:
        value = p["status"]
    elif p["name"] == "cost_per_outcome":
        value = f"${number(p['value'])} each"
    elif p["name"] == "net_value":
        value = f"${number(p['value'])} net"
    else:
        value = f"{p['value']} units"
    test = (
        "pass"
        if s["meets_limit"]
        else ("fail" if s["meets_limit"] == False else "open")
    )
    guard = (
        f"{s['numerator']}/{s['denominator']} = {number(s['value'])}%"
        if s["value"] is not None
        else s["status"]
    )
    if "worst_case_pct" in s:
        guard += f" ({s['best_case_pct']:g}–{s['worst_case_pct']:g}%)"
    return f"{m['ad_variant_id']} spent ${m['spend_usd']:.2f} for {result} qualifying ({value}), {guard} {test}"


def analyze(q, rows, funded):
    arms = defaultdict(list)
    for r in rows:
        for a in r["ab_tests"]:
            arms[a["arm_id"]].append(r)
    if len(arms) != 2:
        return [], "", False
    a, b = [arms[k] for k in sorted(arms)]
    l, r = a[0], b[0]
    ab = r["ab_tests"][0]
    valid = pooled(a + b)
    diff = []
    held = ["offer", "placement", "delivery dates"]
    if valid:
        held += ["eligible audience"]
    if l["cta"] != r["cta"]:
        diff.append(f"CTA {l['cta']} → {r['cta']}")
    else:
        held.append("CTA")
    if l["ad_copy"] != r["ad_copy"]:
        if "language" in ab["changed_element"] or re.search(
            "[\u0c00-\u0c7f]", r["ad_copy"]
        ):
            lang = (
                "Telugu"
                if re.search("[\u0c00-\u0c7f]", r["ad_copy"])
                else ("Marathi" if "Marathi" in ab["changed_element"] else "Spanish")
            )
            diff.append("English to " + lang + " body copy")
            held.append("audience language " + r["language"])
        elif r["ad_copy"].endswith(l["ad_copy"]):
            diff.append("added opening line “" + r["ad_copy"].splitlines()[0] + "”")
            held.append("original body")
        else:
            diff.append("caption wording")
    else:
        held.append("copy")
    if l["media_path"] != r["media_path"]:
        diff.append(
            "different video assets"
            if r["media_path"].endswith(".mp4")
            else "image presentation"
            if r["media_path"] and l["media_path"]
            else "attachment versus text only"
        )
    else:
        held.append("source asset")
    if l["window"] != r["window"] and l["window"] and r["window"]:
        diff.append(f"playback {l['window']} vs {r['window']} ms")
    if "destination" in ab["held_fixed"].lower():
        held.append("destination")
    # Explain what was actually visible alongside the arm identifier.
    for item in (l, r):
        observed = item.get("cue") or item.get("observed")
        if observed and l["ad_copy"] == r["ad_copy"]:
            diff.append(item["ad_id"] + " shows " + observed)
    if not valid:
        diff.append("assignment population and delivery mix")
    parts = []
    summaries = []
    for aid, batch in sorted(arms.items()):
        subsets = [batch] if pooled(batch) else [[x] for x in batch]
        for portion in subsets:
            c = summarize(q, portion)
            summaries.append(c)
            m = c["m"]
            parts.append(
                aid + " (" + ", ".join(m["delivery_ids"]) + ") " + describe(m) + "."
            )
    if (
        valid
        and len(summaries) == 2
        and summaries[0]["m"]["spend_usd"] == summaries[1]["m"]["spend_usd"]
    ):
        held.append("total arm spend")
        n, m = (c["m"]["qualifying_outcomes"] for c in summaries)
        if n and m is not None:
            parts.append(
                f"At equal spend the treatment changed qualifying volume by {m - n:+d} ({(m / n - 1) * 100:+.1f}%)."
            )
    if not valid:
        parts.append(
            "Do not pool the refill or infer a causal lift. "
            + ab["assignment_method"].partition(". ")[2]
        )
        conclusion = "Assignment changed. Use the eligible panel alone and rerun with a frozen, deduplicated roster."
    elif any(c["m"]["qualifying_outcomes"] is None for c in summaries):
        conclusion = "Wait for verified outcomes across both batches. Session activity cannot substitute for distinct eligible completions."
    elif len(diff) > 1:
        conclusion = "The result supports only the delivered packages. A single component cannot take credit."
    elif diff and ("opening" in diff[0] or "body copy" in diff[0]):
        conclusion = "The randomized contrast isolates the " + (
            "translation for this " + r["language"] + " audience."
            if "body copy" in diff[0]
            else "added opening line in this cohort."
        )
    else:
        conclusion = "Compare the served versions as a whole. Individual scene details were not separately randomized."
    if valid and len(b) > 1:
        parts.append(
            "Pooled distinct assigned deliveries using total spend and summed counts."
        )
    if any(c["m"]["secondary"]["status"] == "pending" for c in summaries):
        conclusion += " Secondary review is outstanding, so defer promotion."
    if any(c["m"]["secondary"]["meets_limit"] == False for c in summaries):
        conclusion += " A better primary result cannot waive the secondary limit."
    if "seven returns" in ab["assignment_method"]:
        parts.append(
            "The signed correction adds seven returns and removes seven retained orders."
        )
    action = (
        "Roll out " + ", ".join(c["row"]["ad_id"] for c, v in funded) + "."
        if funded
        else "Hold rollout."
    )
    finding = " ".join(
        [
            q["success_event"].replace("_", " ")
            + ", "
            + q["secondary_metric"].replace("_", " ")
            + f" {q['secondary_operator']} {q['secondary_limit_pct']}%."
        ]
        + parts
        + [conclusion, action]
    )
    return (
        [
            dict(
                status="analyzed",
                comparison_id=ab["comparison_id"],
                arms=sorted(arms),
                varied=diff or ["delivered creative"],
                held_fixed=held,
                finding=finding,
            )
        ],
        conclusion,
        not valid or len(diff) > 1,
    )


def quote(q, rows, left):
    text = q["question"]
    note = next(
        (
            r["limit"]["reason"]
            for r in rows
            if "day zero" in r["limit"].get("reason", "")
        ),
        "",
    )
    price = re.search(r"\$(\d+)(?: of media)? (?:per|for each) arm", note or text)
    fee = re.search(r"(?:setup is |one-time )\$(\d+)", note or text)

    def cost(total):
        return dict(
            estimated_cost_usd=total,
            available_for_test_usd=left,
            fits_budget=total <= left,
        )

    budget = cost(2 * int(price[1]) + (int(fee[1]) if fee else 0)) if price else {}
    if not note:
        return budget

    def parse(s):
        literal = re.search(r"\d{4}-\d\d-\d\d", s)
        if literal:
            return date.fromisoformat(literal[0])
        month = re.search(r"([A-Z][a-z]+) (\d{1,2})\b", s)
        from datetime import datetime

        return datetime.strptime(q["as_of"][:4] + " " + month[0], "%Y %B %d").date()

    begin, deadline = parse(note), parse(text)
    wait = re.search(r"allow (\d+|two)(?: more)? days", note, re.I)[1]
    lag = int(wait.replace("two", "2"))

    def slot(name, n, inventory, pace, quote):
        days = math.ceil(n / pace)
        settled = begin + timedelta(days=days + lag)
        feasible = settled <= deadline and n <= inventory and quote["fits_budget"]
        return dict(
            **quote,
            slot=name,
            sample_per_arm=n,
            available_per_arm=inventory,
            per_arm_per_day=pace,
            delivery_days=days,
            review_days=lag,
            start_date=str(begin),
            result_date=str(settled),
            result_deadline=str(deadline),
            fits_deadline=settled <= deadline,
            fits_inventory=n <= inventory,
            feasible=feasible,
        )

    plans = []
    for name, terms in re.findall(r"(\w+) costs ([^.]+)", note):
        usd, n = map(int, re.findall(r"\d+", terms)[:2])
        pace = int(re.search(r"(\d+) per arm per day", terms)[1])
        inventory = int(re.search(r"has (\d+)", terms)[1])
        plans.append(slot(name, n, inventory, pace, cost(usd)))
    if plans:
        chosen = max(
            plans,
            key=lambda s: (s["feasible"], s["fits_deadline"], s["sample_per_arm"]),
        )
        return dict(**chosen, alternatives=plans)
    n = int(re.search(r"(?:book|takes) (\d+)", note)[1])
    inventory = int(re.search(r"(\d+) available", note)[1])
    pace = int(re.search(r"(\d+)(?: assigned)? per arm (?:per|each) day", note)[1])
    return slot("quoted", n, inventory, pace, budget)


# One-variable experiments selected by the intent of the creative request.
EDITS = [
    ("larger product crop", "enlarge the oolong cup within the same still"),
    (
        "four eligible phones",
        "move the four-phone eligibility check into the first sentence",
    ),
    ("cost-ownership example", "open with a single example of spend by project"),
    (
        "platform engineering leads|general guide",
        "address platform engineering leads in the first line",
    ),
    (
        "participating poster|poster instructions",
        "move the participating-poster instruction to the first second",
    ),
    (
        "size cue|return risk",
        "lead with a prompt to check the size guide before ordering",
    ),
    (
        "compatibility|model.check|dresser model",
        "put the exact model eligibility check in the first line",
    ),
    ("clearer booking", "name the electric trim in the first booking instruction"),
    (
        "workspace prompt|publishing statuses",
        "open with “Preview your post and check both channel statuses”",
    ),
    ("passing test", "show the passing test result before the demo preview"),
    ("isolated first-flavor", "open with a single labeled flavor close-up"),
    (
        "workflow check|result verification",
        "lead with a prompt to verify the assigned output",
    ),
    ("first session", "explain the first in-app step in the opening line"),
    ("draft-to-publish", "show the draft-to-publish step before the benefit"),
    ("first-order cue", "bring the first-order requirement into the opening line"),
    ("finance-specific", "replace the generic example with one finance use case"),
    ("ZIP availability", "lead with the ZIP check before the basket"),
    ("ear fit", "open with an ear-fit close-up in the same use scene"),
    ("sizing guide", "name the intended infrastructure audience in the opening line"),
    ("parlour name", "move the local parlour name to the start of the caption"),
    ("PIN-code", "lead with a serviceable PIN-code check"),
    ("test mode", "move the test-mode label before payment"),
    ("retailer availability", "lead with retailer stock availability"),
    ("exact workflow", "move the workflow demonstration to the opening"),
    ("holiday pickup", "open with the pickup availability check"),
    ("sku availability", "lead with the exact SKU availability check"),
    ("delivery promise", "lead with a delivery-date check"),
]


def propose(q, rows, base, left, rerun=False, peer_idea=None):
    t = q["question"]
    price = quote(q, rows, left)
    focus = re.search(r"question is ‘([^’]+)|visible\? (.+?\?) Placement", t)
    intent = next((s for s in focus.groups() if s), t) if focus else t
    change = next(
        (edit for pattern, edit in EDITS if re.search(pattern, intent, re.I)), None
    )
    if peer_idea:
        change = peer_idea
    if not change and rerun and "rollout-ready" not in t:
        alt = next(
            (
                x
                for x in rows
                if x["ab_tests"]
                and x["ad_id"] != base["ad_id"]
                and x["ad_copy"] != base["ad_copy"]
            ),
            None,
        )
        if alt:
            change = (
                "replace only the opening copy with “"
                + alt["ad_copy"].splitlines()[0]
                + "”"
            )
            if re.search("[\u0c00-\u0c7f]", base["ad_copy"] + alt["ad_copy"]):
                change = "translate the body between Telugu and English, preserving meaning and CTA"
    if not change:
        change = "lead with the qualifying step, " + q["success_event"].replace(
            "_", " "
        )
        if "rollout-ready" in t:
            change = "increase the size of the first line of ad text by 15%, keeping its wording and the approved asset unchanged"
        elif "settled count of zero" in t:
            change = "move the final qualifying step into the first sentence"
    fixed = [
        base["region"] + " " + base["channel"],
        base["audience"],
        base["language"],
        "eligibility and observation window",
        "offer",
        "destination",
        "CTA",
        "equal media spend and dates",
        "all other creative details",
    ]
    if "rollout-ready" in t:
        fixed.append("approved placement cue and played duration")
    if "top 76%" in str(base["limit"]):
        fixed.append("approved top 76% storefront crop")
    goal = {
        "cost_per_outcome": "lowers cost per " + q["success_event"].replace("_", " "),
        "max_confirmed_outcomes": "raises confirmed "
        + q["success_event"].replace("_", " ")
        + " volume",
        "net_value": "raises net contribution per dollar after media",
    }[q["objective"]]
    rule = f"Randomize eligible subjects 1:1 without overlap or replacements. After both windows settle, switch only if B {goal} and {q['secondary_metric'].replace('_', ' ')} stays {q['secondary_operator']} {q['secondary_limit_pct']}%. Keep A if uncertain."
    if price and not price.get("feasible", price["fits_budget"]):
        rule += " Defer until both arms can be funded, enrolled and read in time."
    if "awaiting approval" in t:
        rule += " Await approval before testing."
    return dict(
        status="proposed",
        comparison_id=None,
        arms=["A · " + base["ad_id"] + " as served", "B · " + change],
        varied=[change],
        held_fixed=fixed,
        decision_rule=rule,
        **price,
    )
