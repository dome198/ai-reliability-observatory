# Release fidelity check (2026-12-14)

**Question:** does the generalised release copy of the code compute the same measured values as the original scripts?

**Method.** The release copy was run on the frozen input snapshot with the author's private environment-pattern file (the only environment-specific input) and its outputs compared with those of the original scripts.

| Output | Result |
|---|---|
| session/tool-call audit table (all columns) | identical |
| defensive-write-round report | identical except one explanatory footnote (generalised wording) |
| token and elapsed-time report, sections 1-3 | identical except one explanatory sentence (generalised wording) |
| file inventory (139 rows, all measured columns) | identical; the audit-linkage columns are empty in the release because they depend on a private rule-book file that is not released |
| rule-carrying figures (instruction attachment size, API calls) | identical |

**Unit tests.** 29 of 29 synthetic tests pass in the release copy with the generic example patterns.

**Limit.** With the generic example patterns the scripts run on any Claude Code / OpenCode logs but give different numbers; manuscript numbers can be reproduced only with the private pattern file and the original logs (see REPRODUCE.md).
