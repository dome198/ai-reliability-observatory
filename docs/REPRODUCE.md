# Reproduction

1. **Anyone:** run the unit tests (`code/tests/test_dedup.py`) and the pipeline on your own Claude Code / OpenCode logs. Numbers will differ from the manuscript.
2. **Author (original logs):** the manuscript numbers were computed from a frozen, read-only snapshot (77 JSONL files + SQLite backup, SHA-256 list kept locally) with an environment-specific pattern file. The pattern file is kept private because it names tools, files and projects of the author's environment; its SHA-256 is recorded in `docs/PATTERNS_HASH.txt`. `data/reproduction_check.csv` lists the 84 manuscript values re-computed on 2026-12-14 (83 match, 1 explained difference).
3. **Others holding the original logs:** not applicable; the raw logs are not released.

Known limits: the inventory measures the live file system at measurement time (one research-tooling file was added afterwards and is excluded); Claude Code deletes logs after 30 days; OpenCode does not log its system prompt.

**Not independently reproducible from this release alone.** The public aggregates, synthetic tests and generic configuration do not reconstruct the original corpus or its numerical results. The 83 matches and one explained difference document an author-side rerun, not independent replication. Hashes establish file identity, not correctness or access to the private inputs. Some inventory audit-linkage fields depend on an unreleased rule-book file; they remain empty when that input is absent. See `RELEASE_FIDELITY.md`.
