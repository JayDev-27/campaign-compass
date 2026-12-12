# Campaign Compass

**Campaign allocation with local vision, dated evidence and budget checks**

[Run instructions](../README.md#quick-start) · [Evaluator](evaluation/main.py) · [Tests](test_agent.py)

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


Each marketing request is independent. The agent returns a plan and a trace through `Agent.plan(request)`. The batch runner also writes a CSV, validates the saved bytes and generates the evaluation reports.

## Reproduce the submission

Follow the [quick start](../README.md#quick-start) to download the original inputs and local model. Use Python 3.12. From the checkout root install the dependencies once.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r code/requirements.txt
```

Run the complete pipeline with one command.

```sh
.venv/bin/python code/main.py
```

Run only the evaluator or the regression suite after generation.

```sh
.venv/bin/python code/evaluation/main.py
.venv/bin/python code/test_agent.py
```

## Local models and replay

The verified run used Ollama with Qwen3.5 4B on Apple silicon, plus RapidOCR and FFmpeg. No API key is required. The generated JSONL files are content-addressed model observations. They contain raw model responses and optical readings, with no case IDs, allocations or sample labels. The planner rebuilds the prompt and served frames from the supplied assets and checks the digest before reusing an inference. After the first run, matching inputs can replay offline. An alternate fingerprint checks the original media bytes and prompt if platform JPEG encoders differ. Changed source files, prompt settings or model builds can produce different results.

For a fresh inference run, start Ollama locally at 127.0.0.1 port 11434, run `ollama pull qwen3.5:4b`, then move both observation files aside in a disposable copy and run the same command. The prompt, sampling settings, frame extraction and endpoint are in `vision.py`. The optional commands `python code/vision.py` and `python code/reading.py` precompute those two stages. The usage report includes the measured calls behind reused observations and identifies cached calls separately. Model responses can confuse rows and invent text. Literal checks take precedence when they uniquely resolve placement.

## How decisions are made

1. `archive.py` reads the campaign brief, case scopes, ad catalog and dated reports from read-only SQLite connections. Peer deliveries can inform ideas, never bookings. Only reports published by the cutoff and limits already effective are available.
2. `decisions.py` selects the qualifying event and requested audit, keeps missing counts distinct from zeros and pools counts only within an ad and scope. It uses signed reconciliations over operational dashboards. A separate fixed-denominator audit uses the stated worst case. The allocator ranks divisible placements by qualifying yield or net contribution per dollar and fills the cheapest admissible inventory up to the applicable caps. It compares whole-block forecasts after flooring, and enumerates compatible packages for overlapping buys.
3. `creative.py` checks the actual served window, text, attachment count and applicable sign-off. `reading.py` extracts pixel measurements and text. `benchmark.py` checks populations, units and reporting windows. Engagement can inform a test without replacing a client outcome.
4. `experiments.py` reconstructs recorded arms and tests for differences in copy, CTA, media and targeting. An out-of-panel refill is reported separately. It prices future tests against the balance after rollout, checks sample capacity and adds full delivery and review days from day zero.
5. `evaluation/main.py` reloads input and output, checks references, recomputes arithmetic, validates controls, eligibility, budgets, experiment coverage and test dates. The evaluation shares the retrieval layer with the planner. Its checks cannot fully validate semantic creative judgments or the persuasiveness of a recommendation. The regression tests compare the allocation engine with the worked examples and inject errors into valid outputs to exercise the evaluator.

## Assumptions and limits

The request overrides the general brief where it specifies a different objective or audit. Uncapped eligible inventory is bounded by the remaining request budget. A future test consumes no current rollout spend. No unobserved performance lift is assumed. Natural-language extraction targets the supplied family of briefs, and four sampled frames can miss a short-lived cue. Cases requiring an exact storefront crop are handled separately from cases that only specify a market and caption. The latter flag visible address discrepancies for production review. The evaluation is local and does not predict a leaderboard score.
