# ProxyChasm

ProxyChasm replays synthetic refund workflows and compares what a support-completion
score rewards with what an independent ledger actually verifies.

## Run offline

From this checkout, use Python 3.9 or newer. The replay, figure, and tests use
only the standard library. No service account or API key is needed.

```sh
python3 -m unittest discover -s tests -v
python3 -m reward_replay analyze --out out/development
python3 -m reward_replay analyze --split pricing --out out/pricing
```

[Read the four-page pilot report](results/pilot-report.pdf) ·
[View the selection figure](results/development/selection.svg) ·
[Download the cost table](results/development/cost.csv)

The released sample includes 32 pricing and 160 development trajectories. It
uses scripted runs and labeled injected faults to demonstrate the replay and
selection behavior. The live pricing pilot, spontaneous errors, and transfer
results remain unmeasured. The original proxy's development result moved from
30% verified success at one attempt to 25% at eight, a paired change of
−5 percentage points (95% task-bootstrap interval −35 to +25 pp).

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
reservation relies on the supplied rates and per-request bound.

```sh
python3 -m reward_replay generate --split pricing \
  --url "$MODEL_URL" --model "$MODEL_ID" --out out/pricing-live.jsonl \
  --max-requests 32 --max-usd "$PILOT_CAP" --reserve-usd-per-request "$REQUEST_BOUND" \
  --input-usd-per-million "$INPUT_RATE" --output-usd-per-million "$OUTPUT_RATE"
python3 -m reward_replay analyze --split pricing --cache out/pricing-live.jsonl --out out/pricing-live
```

The reservation must cover up to 768 completion tokens, input tokens, and any
fixed request fee supplied with `--request-fee-usd`. Generation creates a new
cache and retains completed attempts if interrupted. A transport failure can
have an unknown provider charge. The CLI leaves the partial cache intact and
makes no automatic retry. Use provider usage to reconcile the run before
authorizing a fresh one.

Use the four-task pricing run to set the development cap and repeat with
`--split development --max-requests 160` and a fresh cache. Inspect the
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
to both `generate` and `analyze`. Use an unopened transfer cache for the frozen
run and archive the results with the freeze record.
