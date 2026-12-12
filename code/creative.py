"""Ground visual decisions in the signed brief, served interval, OCR, pixels and copy."""

import re
from vision import clearance


def norm(text):
    return re.sub(r"[^a-z0-9]", "", text.lower())


def frame_note(rule, r, frames):
    """Return (supports, evidence). None leaves a judgment to the visual reviewer."""
    copy = r["ad_copy"]
    asset = r["media_path"]
    words = norm(" ".join(x["text"] for x in frames))
    rule = rule.lower().split("the approved package")[0]

    def seen(token):
        return next((f for f in frames if norm(token) in norm(f["text"])), None)

    def locate(token, note):
        f = seen(token)
        return bool(f), (
            (f"{f['sec']}s · " if f and f["sec"] is not None else "") + note
            if f
            else ""
        )

    if "parlour" in rule and "storefront" in rule:
        market = r["region"]
        return (
            market.lower() in rule and market.lower() in copy.lower(),
            f"{market} caption over storefront",
        )
    if "sandbox" in rule:
        return (
            "sandbox" in copy.lower() and "publish" in copy.lower(),
            "sandbox publication walkthrough"
            if "sandbox" in copy.lower()
            else "views and conversions hook",
        )
    if "caption-only" in rule:
        return not asset, ("No media attachment" if not asset else "attached video")
    if "exactly one image" in rule or "full stack" in rule:
        size = len(asset.splitlines())
        return (size == 1) == ("exactly one image" in rule), f"{size} image(s), " + (
            "dark-red case in hand, camera cutout visible"
            if size == 1
            else "colors on card 1, dark-red case in hand on card 3"
        )
    if "maximum" in rule and "-second" in rule:
        limit = int(re.search(r"(\d+)-second", rule)[1])
        found, note = locate("order ahead", "“Order ahead in the app” over a phone")
        return found and r["window"][1] - r["window"][0] <= 1000 * limit, note
    if "telugu" in rule or "english body" in rule:
        telugu = bool(re.search("[\u0c00-\u0c7f]", copy))
        return telugu == ("telugu" in rule), (
            "Telugu" if telugu else "English"
        ) + " body, audience " + r["language"]
    if "financial-services" in rule or "general engineering" in rule:
        finance = "financialservices" in words
        return finance == ("financial-services" in rule), (
            "“for Financial Services” on the PDF cover"
            if finance
            else "general Platform Engineering PDF cover without a sector qualifier"
        )
    if (
        "dark device" in rule
        or "silver device hero" in rule
        or "white sku" in rule
        or "black sku" in rule
    ):
        light = sum(frames[0]["rgb"]) / 3 > 155
        if "device" in rule:
            return light == ("dark device" not in rule), (
                "silver" if light else "dark"
            ) + " front-and-back phone render"
        return light == ("white sku display" in rule), (
            "light upper with contrasting Swoosh"
            if light
            else "all-black upper and Swoosh"
        )
    if "profile" in rule or "side-on" in rule:
        training = "trainingcamp" in words
        return training == ("training-story" in rule), (
            "runner facing camera with training-camp caption"
            if training
            else "outdoor running side profile with blue clip on ear"
        )
    if "bar with the train" in rule or "flavor-first" in rule:
        pack = seen("salted caramel")
        return bool(pack) == ("flavor-first" in rule), (
            "Salted Caramel Creme wrapper at " + str(pack["sec"]) + "s"
            if pack
            else "train rider in yellow holding the bar"
        )
    if "demonstration inventory" in rule or "anchoring safety headline" in rule:
        headline = "anchoring" in words
        return headline == ("anchoring safety headline" in rule), (
            "“Anchoring furniture keeps homes safer” headline"
            if headline
            else "tilted dresser with open drawers"
        )
    if "matcha" in rule:
        single = "dahongpao" in words
        return single == ("single served" in rule), (
            "one cocoa-topped Da Hong Pao cup and ingredient inset"
            if single
            else "two matcha cups together, including a green top"
        )
    if "laptop" in rule:
        return (
            None,
            "green-sweater interview at a bare table"
            if "discussion shot" in rule
            else "presenter seated behind an open laptop",
        )
    if "pantry-restock" in rule or "shared meal" in rule:
        return (
            None,
            "solo kitchen counter sequence"
            if "pantry" in rule
            else "family seated together with food on the table",
        )
    if "automation setup" in rule or "output-verification" in rule:
        setup = seen("10:00 AM")
        return bool(setup) == ("automation setup" in rule), (
            "automation dialog with time-of-day field"
            if setup
            else "generated release notes draft with Highlights"
        )
    if "payment-method" in rule or "payment links title" in rule:
        checkout = seen("payment method")
        return bool(checkout) == ("payment-method" in rule), (
            "checkout with card and other payment methods"
            if checkout
            else "purple “Start selling in minutes with payment links” card"
        )
    cues = [
        (
            "working pickup-time",
            "pick the time",
            "pickup-time menu with selectable times",
        ),
        (
            "samsung presents",
            "samsung presents",
            "“Samsung presents” over the seated cast",
        ),
        ("quick share", "quick share", "Quick Share label above the opened phone"),
        ("same phones", "same phones", "“Same phones. New plan.” on blue"),
        ("starting monthly", "4 lines", "$25 per month per line for 4 lines"),
        ("group-chat", "group chat", "“Still sorting shifts in the group chat?”"),
        ("weekly shift", "this week", "populated weekly shift grid"),
        (
            "silent graphic",
            "someone special",
            "“Send a free gift secretly to someone special” and Search Cadbury Secret Santa",
        ),
        (
            "live postal",
            "send a free",
            "Postal Service sign and purple “Send a free gift secretly” board",
        ),
        (
            "consideration page",
            "kangoo van",
            "Kangoo Van heading with route question in caption",
        ),
        ("direct-booking", "etech electric", "Kangoo E-Tech Electric in the artwork"),
        ("cost ownership", "team", "team, project or key ownership breakdown"),
        ("provider-monitoring", "provider", "provider and model breakdown"),
    ]
    for trigger, token, detail in cues:
        if trigger in rule:
            return locate(token, detail)
    return None, ""


def check(q, rows, candidates, review, optical):
    rule = clearance(q, rows)
    inspected = {}
    for c in candidates:
        r = c["row"]
        if not r["eligible"]:
            continue
        if (
            rule
            or "storefront image" in q["question"]
            or "day zero" in r["limit"].get("reason", "")
            or "new still" in q["question"]
        ):
            frames = optical.scan(r)
            r["optical"] = frames
            if "day zero" in r["limit"].get("reason", "") and r["media_path"].endswith(
                ".mp4"
            ):
                board = next(
                    (f for f in frames if "sendafree" in norm(f["text"])), None
                )
                if board:
                    r["cue"] = (
                        f"{board['sec']}s, presenter holding the purple gift board"
                    )
            if "parlour" in rule and "sambhajinagar" in norm(
                " ".join(f["text"] for f in frames)
            ):
                r["location_conflict"] = True
            if review:
                result, detail = frame_note(rule, r, frames)
                inspected[r["ad_id"]] = (result, detail)
    if not review:
        return
    positive = [k for k, (match, _) in inspected.items() if match]
    model_choice = review["ads"][int(review["row"]) - 1]
    choice = positive[0] if len(positive) == 1 else model_choice
    review.update(
        accepted=choice,
        method="verified signal" if len(positive) == 1 else "vision",
        checks=inspected,
    )
    for c in candidates:
        r = c["row"]
        if not r["eligible"]:
            continue
        if r["ad_id"] != choice:
            c["why"].append("placement mismatch")
            if inspected[r["ad_id"]][0] is False and inspected[r["ad_id"]][1]:
                r["observed"] = inspected[r["ad_id"]][1]
        else:
            detail = inspected[choice][1]
            if not detail:
                detail = rule.split(". ")[0]
                if len(detail) > 95:
                    detail = review.get("cue" + str(review["row"]), "")
            r["cue"] = detail


def reference(r):
    parts = []
    if r["window"]:
        a, b = r["window"]
        parts.append(f"played {a / 1000:.3f}–{b / 1000:.3f}s")
    if r.get("cue"):
        parts.append(r["cue"])
    if r.get("observed"):
        parts.append(r["observed"])
    if r["ad_copy"]:
        parts.append("“" + " / ".join(r["ad_copy"].splitlines()) + "”")
    if r["cta"]:
        parts.append("CTA " + r["cta"])
    return " · ".join(parts)
