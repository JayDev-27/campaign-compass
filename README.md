<div align="center">

<img src="assets/logo.svg" width="88" alt="Campaign Compass logo">

<h1>Campaign Compass</h1>

**A local multimodal agent that recommends where to spend, what to test, and when to hold the budget.**

[Quick start](#quick-start) · [Decision process](#decision-process) · [Evaluation](code/evaluation/main.py) · [Model setup](code/README.md) · [Challenge brief](https://github.com/interviewstreet/hackerrank-orchestrate-december26/blob/main/problem_statement.md)

</div>

## What four seconds can change

A Seattle buyer has **$130** and a four-second video slot. Two Starbucks ads used the same source video. Both cleared the 10% uninstall limit. Which one can the buyer actually book?

| Recorded result | Short cut · `ad_192` | Long cut · `ad_193` |
|:--|--:|--:|
| Served duration | **3.900 s** | 10.005 s |
| Fulfilled first orders | 28 | 38 |
| Cost per order | $21.19 | **$15.62** |
| Fits the slot | **Yes** | No |
| Recommended spend | **$130** | $0 |

The shorter cut shows “Order ahead in the app” at **2.418 seconds**. The longer cut costs less per order but exceeds the signed limit. The call to action also changed, so the comparison cannot tell us how much of the difference came from duration alone.

<sub>Source · <code>case_249</code> in the supplied synthetic campaign archive. The figures above come from the generated plan.</sub>

## Run at a glance

| Campaigns | Plans checked locally | Worked allocations matched | Regression tests | Local vision calls |
|:--:|:--:|:--:|:--:|:--:|
| **30** | **500 / 500** | **37 / 37** | **7 / 7** | **62** |

The requests are independent. Across $70,136 in requested budgets, the agent recommended $63,073 in placements and held $7,063. Four requests had no supported booking. These are synthetic decisions. The checks measure consistency with the supplied evidence and rules.

## Quick start

Use Python 3.12 from the repository root. The supplied `dataset/` directory must sit beside `code/`. Start Ollama locally on port 11434. The public source checkout generates its own vision and OCR observations. The first run needs time to download the model and inspect the media. Later runs reuse matching observations.

```sh
git clone https://github.com/interviewstreet/hackerrank-orchestrate-december26.git starter
git -C starter checkout 44cc3a7d4938176de59dc28420d9ce95839f380a
cp -R starter/dataset ./dataset
ollama pull qwen3.5:4b
python3.12 -m venv .venv
.venv/bin/python -m pip install -r code/requirements.txt
.venv/bin/python code/main.py
```

The verified run printed

```text
Generated 500 plans with 62 distinct visual reviews.
500/500 passed the local checks. 37/37 worked allocation sets matched exactly (scope, ad and amount).
```

## Decision process

```mermaid
flowchart TD
    A[Client brief and cutoff] --> B[Eligible scopes and dated reports]
    B --> C[Reconstruct costs and outcomes]
    B --> D[Check copy, images and served footage]
    B --> E[Rebuild A/B assignments]
    C --> F[Apply limits and rank eligible placements]
    D --> F
    E --> F
    F --> G[Allocate or hold budget]
    G --> H[Price a follow-up test from the balance]
    H --> I[Audit the saved plan and its evidence]
    style G fill:#0f6358,color:#ffffff,stroke:#52c6aa
```

| Decision | How the agent handles it |
|:--|:--|
| **Can we trust the result?** | [Retrieval](code/archive.py) applies the cutoff. [Metrics](code/decisions.py) distinguish pending counts, measured zeros and signed corrections. |
| **Can the ad run here?** | [Vision](code/vision.py), [OCR](code/reading.py) and [placement checks](code/creative.py) examine the delivered asset and playback window. |
| **What did the experiment isolate?** | [Comparisons](code/experiments.py) check the copy, CTA, assignment roster and media. A future test stays separate from rollout spending. |
| **Can we defend the booking?** | The [evaluator](code/evaluation/main.py) reloads the CSV, recomputes metrics and checks evidence, ceilings, test cost and reporting dates. |

## Inspect a plan

Read a generated recommendation from the checkout root.

```sh
.venv/bin/python - <<'PY'
import csv
with open("output.csv", encoding="utf-8") as file:
    plan = next(row for row in csv.DictReader(file) if row["case_id"] == "case_249")
print(plan["rationale"])
PY
```

<details>
<summary><b>Verification and reproducibility</b></summary>

```sh
.venv/bin/python code/evaluation/main.py
.venv/bin/python code/test_agent.py
```

The test suite compares the allocation engine with the worked examples and injects incorrect citations, rates, budgets, experiment arms and dates. The evaluator shares the agent’s retrieval code. Its checks cannot fully judge creative interpretation, and sampling four frames can miss a brief cue.

For fresh inference with local Ollama and Qwen3.5 4B, see the [runtime notes](code/README.md). The generated traces in `code/evaluation/traces.jsonl` connect each recommendation to the retrieved records and placement checks.

</details>

---

Built for [HackerRank Orchestrate · December 2026](https://www.hackerrank.com/contests/hackerrank-orchestrate-december26/challenges/are-the-campaigns-working) using the [official starter repository](https://github.com/interviewstreet/hackerrank-orchestrate-december26). The original [output contract](https://github.com/interviewstreet/hackerrank-orchestrate-december26/blob/main/dataset/output_json.md) describes the CSV fields. The dataset, model outputs, predictions and session logs are excluded from this repository.
