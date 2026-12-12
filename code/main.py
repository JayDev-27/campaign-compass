"""Generate plans, traces and run the independent checks from the project root."""

import csv, json, hashlib
from archive import DATA, BASE, read_csv
from agent import Agent
from evaluation.main import evaluate, REPORT
from vision import MODEL


def packed(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def run():
    agent = Agent()
    requests = read_csv(DATA / "marketing_requests.csv")
    original = set(agent.reviewer.cache)
    with (DATA / "output.csv").open(encoding="utf8") as template:
        header = next(csv.reader(template))
    plans = []
    traces = []
    for q in requests:
        p, trace = agent.plan(q)
        plans.append({k: packed(v) if k.endswith("_json") else v for k, v in p.items()})
        traces.append(trace)
    out = BASE.parent / "output.csv"
    with out.open("w", encoding="utf8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=header, lineterminator="\n")
        writer.writeheader()
        writer.writerows(plans)
    (REPORT / "traces.jsonl").write_text(
        "".join(packed(tr) + "\n" for tr in traces), encoding="utf8"
    )
    used = agent.reviewer.used
    n = len(plans)
    inp = sum(v["input"] for v in used.values())
    gen = sum(v["output"] for v in used.values())
    count = len(used)
    cached = len(set(used) & original)
    report = f"""# Usage and cost

The scored pipeline covers {n} requests. Input and generated tokens below include the exact local vision inferences used by this run, including precomputed calls, counted once per distinct request payload. Ollama reports prompt counts including vision inputs.

| Provider and model | Calls | Input | Output | Total | Tokens per request | API fees |
|---|---:|---:|---:|---:|---:|---:|
| Local Ollama {MODEL} | {count} | {inp} | {gen} | {inp + gen} | {(inp + gen) / n:.2f} | $0 |
| Overall | {count} | {inp} | {gen} | {inp + gen} | {(inp + gen) / n:.2f} | $0 |

Of these, {cached} were prepared in the vision stage and reused from the included cache. The CSV generation stage made {count - cached} new model calls. A fully cached replay uses zero additional generation tokens. Each reviewed trace points to the payload digest in observations.jsonl. RapidOCR runs locally on image pixels without a generative token meter. Local hardware and electricity are excluded. Estimated API cost per request is $0. Development and evaluation outside the prediction pipeline are excluded.

CSV SHA-256 `{hashlib.sha256(out.read_bytes()).hexdigest()}`
"""
    (REPORT / "usage_report.md").write_text(report, encoding="utf8")
    print(f"Generated {len(plans)} plans with {count} distinct visual reviews.")
    evaluate()


if __name__ == "__main__":
    run()
