# Methodology summary (see the manuscript for full text)

**Unit.** Activity measures use the *interaction round* (one user message to the next). Incidents are the counting unit for failures but are not counted in this release: no candidate has been reviewed.

**Counting rules (corrected pipeline).**
- D1: Claude Code writes one API response over several JSONL lines with identical `usage`; usage is counted once per `message.id`.
- D2: OpenCode's `claude-agent` provider also leaves a Claude Code JSONL; sessions referenced by `native.sessionID` are excluded from the Claude Code side.
- D3: tool names are normalised (`shell`→`bash`, `mcp__opencode__*`); a shell command counts as a write to a defensive path only if a write operation and the path occur in the same command segment, path after the operator.
- D4: OpenCode "declined"/"rejected permission" tool errors are permission denials, not interruptions or tool errors.

**Metrics.**
- *Defensive-write round (DWR)*: a round with at least one write to an inventory file. Whole rounds are counted, so shares are upper bounds *within* those rounds; they are not the cost of failures.
- *Reasoning-inclusive output tokens (ROT)*: Claude Code `output_tokens`; OpenCode output + reasoning. Not a billed quantity.
- *Operator inter-message time (OIT)*: time between consecutive user messages, ≤30 min per round; elapsed time, not effort; includes machine run time and is therefore not additive with it.
- *Candidate signals* (user interruption, permission denied, user correction, preventive prohibition, loop suspected, abandoned run): automatic matches. **A signal is not an incident and does not show that a failure occurred.**

**Economic categories** (never summed): machine compute; machine run time; human time (minutes, from a time log); opportunity cost of human time (an imputed valuation with a stated basis); documented revenue loss; out-of-pocket charges. Separate from PRC: failure investigation, documentation and reporting effort; research overhead.

**PRC.** Recurring computational, operational and human expenditure of maintaining reliability controls introduced in response to documented failures; one record per rule or control, period, component and unit; creation cost and incident recovery cost excluded. No PRC value is computed.
