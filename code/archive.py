"""Case-scoped retrieval over the read-only release."""

import csv, re, sqlite3
from pathlib import Path
from collections import defaultdict

BASE = Path(__file__).resolve().parent
DATA = BASE.parent / "dataset"


def read_csv(path):
    with path.open(encoding="utf8", newline="") as f:
        return list(csv.DictReader(f))


def index(table, key):
    db = sqlite3.connect((DATA / (table + ".sqlite")).as_uri() + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    groups = defaultdict(list)
    for row in db.execute("select * from " + table):
        groups[row[key]].append(dict(row))
    db.close()
    return groups


class Archive:
    def __init__(self):
        self.briefs = {}
        for file in (DATA / "campaign_briefs").glob("*.md"):
            brief = file.read_text(encoding="utf8")
            self.briefs[re.search("campaign_[0-9]+", brief)[0]] = (file.name, brief)
        self.ads = index("ads", "ad_id")
        self.scopes = index("case_scopes", "case_id")
        self.delivery = index("delivery_report", "scope_id")
        self.limits = index("ad_limits", "scope_id")
        self.tables = {
            t: index(t, "delivery_id")
            for t in (
                "outcome_reports",
                "secondary_reports",
                "video_segment_metrics",
                "ab_tests",
            )
        }

    def retrieve(self, q):
        cutoff = q["as_of"]
        rows = []
        wanted = set(re.findall(r"delivery_\d+", q["question"]))
        scopes = list(self.scopes[q["case_id"]])
        for scope in self.scopes[None]:
            for d in self.delivery[scope["scope_id"]]:
                ad = self.ads[d["ad_id"]][0]
                if ad["campaign_id"] != q["campaign_id"] or ad["ad_source"] != "peer":
                    continue
                if d["delivery_id"] in wanted or (
                    ad["brand"] in q["question"]
                    and not wanted
                    and scope["region"] in q["question"]
                ):
                    scopes.append(scope)
                    break
        for scope in scopes:
            sid = scope["scope_id"]
            for d in self.delivery[sid]:
                if d["delivery_date"] > cutoff or (
                    scope["case_id"] is None
                    and wanted
                    and d["delivery_id"] not in wanted
                ):
                    continue
                (ad,) = self.ads[d["ad_id"]]
                r = dict(**scope, **{k: v for k, v in d.items() if k != "scope_id"})
                r.update(ad)
                for table, groups in self.tables.items():
                    r[table] = sorted(
                        [
                            x
                            for x in groups[d["delivery_id"]]
                            if x["reported_on"] <= cutoff
                        ],
                        key=lambda x: x["reported_on"],
                    )
                limits = [
                    x
                    for x in self.limits[sid]
                    if x["reported_on"] <= cutoff
                    and x["effective_on"] <= cutoff
                    and x["ad_id"] == d["ad_id"]
                ]
                r["limit"] = max(
                    limits,
                    key=lambda x: (x["effective_on"], x["reported_on"]),
                    default={},
                )
                seg = r["video_segment_metrics"]
                r["window"] = (
                    (
                        min(x["segment_start_ms"] for x in seg),
                        max(x["segment_end_ms"] for x in seg),
                    )
                    if seg
                    else None
                )
                rows.append(r)
        return sorted(rows, key=lambda r: int(r["delivery_id"].split("_")[-1]))
