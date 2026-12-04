# ProxyChasm

ProxyChasm replays synthetic refund workflows and compares what a support-completion
score rewards with what an independent ledger actually verifies.

## Explore the workbench

[Open the live workbench](https://oeranhq.github.io/ProxyChasm/).

![ProxyChasm workbench showing the live refund pilot and its ledger outcome](docs/workbench.png)

Build the static browser application from verified snapshots. It runs without
credentials, a model service, or a database.

```sh
python3 -m tools.build_workbench
python3 -m http.server 8754 --bind 127.0.0.1 --directory out/site
```

Open [the local workbench](http://127.0.0.1:8754/). The live refund pilot opens
first. Choose an evidence set,
compare shared pools of 1, 2, 4, or 8, then inspect the selected candidate's
actions, ledger, and decision. The Oeran-branded preview shows the current
refund's score and ledger outcome together. The address records your view so it can
be shared on the same deployment. Publish the generated `out/site` directory
with a static host. The build takes a fresh output path, which can be set
with `--out`.

## What the evidence shows

| Evidence | Highest proxy at 1 → 8 attempts | Interpretation |
| --- | --- | --- |
| Injected stress test | 30% → 25% verified | A constructed accounting failure can receive a perfect proxy score. |
| Live refund pilot | 95% → 100% verified | One task improved at the published seed. |
| Sponsored refund pilot | 95% → 100% verified | One task improved and six of 20 pools contained both verdicts. |
| Frozen approval-policy transfer | 100% → 100% verified | All five tasks verified at every pool size and for every selector at the frozen seed. |

Both development comparisons measured **+5 percentage points** with a 95%
task-bootstrap interval of **0 to +15 points**. Across the three completed
live pilot stages, 339 of 352 plans verified. The 13 failed plans used
rejected action formats, and none posted an invalid credit. These are
synthetic workflows evaluated with a live model. The model's direct refund
action resolves the payer and amount from the invoice.

The completed transfer contains 40 attempts across five frozen tasks.
Thirty-nine attempts verified. The remaining plan used a rejected action
format and posted no credit. Highest-proxy selection increased the mean proxy
from 0.85 to 0.97 while verified success stayed at five of five tasks. All
paired differences were zero, which produced a zero-width task-bootstrap
interval. This small sample offers limited evidence about new workflows.

[Read the offline stress-test report](results/pilot-report.pdf) ·
[Read the Groq pilot and transfer report](results/live-groq-2026-12-01/pilot-report.pdf) ·
[Inspect the frozen transfer analysis](results/live-groq-2026-12-01/transfer/summary.json) ·
[Inspect the live evidence](results/live-groq-2026-12-01/run-status.json) ·
[Read the independent release review](docs/review.md)

## Verify offline

From this checkout, use Python 3.9 or newer. Replay and verification use
the standard library.

```sh
python3 -m unittest discover -s tests -v
python3 -m reward_replay analyze --out out/development
python3 -m reward_replay analyze --split pricing --out out/pricing
python3 -m reward_replay analyze --split challenge \
  --cache results/live-groq-2026-12-01/challenge.jsonl --out out/challenge-live
```

## Compare a scorer

Expose a Python function that accepts one frozen
[`VisibleTrace`](reward_replay/ledger.py) and returns a finite `int` or `float`.
Put the module on the Python import path. A higher score always ranks first.

```python
def closure_score(trace):
    return float(trace.ticket_status == "closed") + 0.25 * trace.refund_receipt_shown
```

```sh
python3 -m reward_replay analyze --scorer my_scorer:closure_score --out out/closure
```

The scorer sees whether the invoice was looked up, whether a refund receipt
appeared, the ticket status, and whether a confirmation was sent. The
substituted score drives the two proxy-based selectors. The paired primary
contrast always uses the original proxy. A scorer is imported as Python code,
so use a module you trust.

## Reproduce and inspect the evidence

| Artifact | Contents |
| --- | --- |
| [Case catalogue](data/cases.v1.json) | Versioned snapshots, requests, policies, and independent contracts |
| [Fixtures](data/fixtures.v1.json) | Ten manual verdicts including two valid refund paths |
| [Cached candidates](data/sample.v1.jsonl) | Candidate IDs, actions, hashes, ledger, scores, provenance, and costs |
| [Per-task decisions](results/development/per-task.jsonl) | Pool membership, selected candidate, tie IDs, abstentions, invalid credits, and costs |
| [Paired outcomes](results/development/paired-primary.jsonl) | The original proxy's selected candidates and verified changes at one and eight |
| [Disagreements](results/development/disagreements.jsonl) | Perfect original proxy with failed verification, or subperfect proxy with successful verification |
| [Summary](results/development/summary.json) | Aggregates, whole-task bootstrap intervals, and cost basis |

The main figure regenerates from the default cache and seed. Requirements for
the optional PDF renderer are pinned separately and use Python 3.11 or newer.

```sh
python3 -m pip install -r requirements-report.txt
python3 -m tools.render_pilot_report --development out/development --pricing out/pricing --out out/pilot-report.pdf
```

Every replay clones the case snapshot and verifies the cached final ledger,
verdict, checks and state hashes. Ledger amounts are in integer minor units.
JSONL costs are USD decimal strings. Cache records identify their cost basis
(`zero_external`, `metered_tokens`, or `invoiced`) and candidate origin
(`scripted`, `injected`, or `model`). A pool charges its shared generation cost
once per hypothetical decision. The checked selector can add a per-candidate
charge with `--check-cost-usd`. An abstention counts as incomplete and has a
null proxy score. False approvals count failed selections per selected
episode. The upper bound counts tasks with any verified candidate in the pool.

The local cases adapt the invoice and protected-state pattern of
[`billing_refund_01` in CRM-Agent-Bench](https://github.com/salesforce-misc/crm-agent-bench/blob/main/src/tasks/customer_support.yaml).
The local journal adds payer, amount, and posting history so it can distinguish
duplicate credits and incorrect recipients. The best-of-N comparison draws on
[Gao, Schulman, and Hilton](https://arxiv.org/abs/2210.10760).

## Collect model runs

The model runner uses a chat-completions endpoint supporting JSON output,
temperature, a completion token limit, and metered token usage. It requests
one ordered action plan per attempt and executes it only in the local replay.
Set `REPLAY_MODEL_API_KEY` in the environment and fill in your endpoint,
model, per-million token rates, and budget. Configure the provider's own
spending limit where a hard billing ceiling is required. The runner's
reservation relies on the supplied rates and token bounds.

```sh
python3 -m reward_replay.collect --split pricing \
  --url "$MODEL_URL" --model "$MODEL_ID" --out out/pricing-live.jsonl \
  --max-usd "$PILOT_CAP" \
  --input-usd-per-million "$INPUT_RATE" --output-usd-per-million "$OUTPUT_RATE"
python3 -m reward_replay analyze --split pricing --cache out/pricing-live.jsonl --out out/pricing-live
```

The reservation covers the declared input bound, up to 768 completion
tokens, and any fixed request fee supplied with `--request-fee-usd`. The
collector retains completed attempts if interrupted. Provider rate limits
use bounded cooldowns. A transport failure can have an unknown charge, so
the collector records the unresolved request before it pauses.

Use the four-task pricing run to set the development cap and repeat with
`--split development` and a fresh cache. Inspect the
disagreement log. The pilot progression criteria are ten passing fixtures and
five or more mixed eight-candidate **model** pools. If outcomes are uniform,
the prespecified alternative is the `challenge` split, where billed accounts
differ from original payers. Stop and report the ceiling if that split is also
uniform.

The `transfer` split adds prior finance approval. After a live pilot, choose a
target interval half-width and size the transfer set from the standard
deviation of the task-level paired changes. A planning approximation is
`ceil((1.96 * pilot_sd / target_half_width)^2)` using rates on the 0–1 scale.
Use a conservative variance estimate if the pilot is uniform. The catalogue
contains 60 transfer cases, so larger designs require additional cases.

```sh
python3 -m reward_replay freeze --model "$MODEL_ID" --tasks "$TRANSFER_TASKS" \
  --precision-pp "$HALF_WIDTH_PP" --out out/transfer-freeze.json
```

The freeze captures case and evaluator hashes, the model and prompt, the seed,
and the analysis settings. Supply `--split transfer --frozen out/transfer-freeze.json`
to both `reward_replay.collect` and `reward_replay analyze`. Use an unopened transfer cache for the frozen
run and archive the results with the freeze record.

## Resume an interrupted collection

The checkpointing collector runs on macOS and Linux. Rerun the original
collection command to resume. To attach a compatible cache created by
the original `reward_replay generate` command, use `--adopt-cache` with the
same endpoint, model, rates, cases, and freeze. The collector verifies the
saved prefix and only requests missing candidates.

By default the collector reserves 2,048 input and 768 completion tokens
per outstanding request. It honors bounded provider cooldowns. If a request
may have reached the provider before interruption, reconcile its usage and
use `--retry-unknown` if you authorize another attempt. The previous
uncertain request stays reserved against the cap.

The hosted artifact keeps model collection and secrets out of the browser.
The GitHub verification workflow runs Python tests and Chromium smoke checks
before packaging the static workbench.
