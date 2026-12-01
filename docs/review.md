# Release review

Two independent reviewers inspected the implementation and experiment. The
production review focused on workflow, recovery, and evidence integrity. The
skeptical review tested whether the observations support the proposed claims.

| Finding | What changed | Remaining limitation |
| --- | --- | --- |
| A CLI and PDFs put the burden of explaining the experiment on the visitor. | The browser workbench links a selected policy to its shared pool, trace, journal events, cost, and verdict. It has stable shareable views and downloadable evidence. | The public workbench is a static read-only deployment artifact. |
| A timeout stranded partial runs and the reservation omitted input costs. | The recoverable collector validates the exact cache prefix, locks it against competing writers, reserves both token components, honors bounded provider cooldowns, and records requests with unknown usage. | Reservations depend on provider accounting. The provider can charge for a request whose response was lost. |
| A partial run could be mistaken for a completed result. | The workbench withholds transfer inference until the entire frozen cache verifies. The freeze, catalogue and run state are available for independent reproduction. | The freeze records source hashes and a model identifier. A provider identifier may be a mutable alias. |
| The synthetic example could lead readers to expect a live regression. | The evidence sets have explicit provenance and report both directions. The workbench shows the fixed-seed estimate and a separate exact sensitivity calculation over all cached subsets and uniformly broken ties. | The subset calculation conditions on the same candidates. It does not predict a new model run or add independent tasks. |
| The mixed-pool gate admitted formatting errors and the benchmark makes correct refunds easy. | The original gate is preserved. The workbench assigns separate diagnostics for malformed responses, invalid action shapes, rejected execution, invalid ledger postings, and incomplete workflows. These diagnostics leave frozen verdicts intact. | The live pilot measures one model with a direct refund action that derives the correct recipient and amount. |
| A five-task transfer set can produce an overconfident interpretation. | The app labels the frozen sample size and displays its actual paired outcomes and interval once complete. | The pilot-derived sample size and percentile bootstrap do not establish equivalence or reliably characterize a ceiling. |

## Next benchmark protocol

Design multiple genuinely different refund workflows, including several ways
to resolve a payer identity and approval requirement. Use typed action schemas
to separate format compliance from accounting decisions. Specify independent
format and accounting gates, freeze the task design and weighting before
generation, and size the held-out sample for a precision target that
accounts for both task diversity and near-ceiling variance. Keep this
protocol version separate from the original Groq evidence.
