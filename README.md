# ARO-2026-001 — measurement pipeline and aggregate data (RELEASE CANDIDATE, NOT RELEASED)

Status: **Release candidate v1.0. Research content, disclosures R1–R6 and MIT / CC BY 4.0 licences are author-approved. Final public release awaits explicit author approval. DOIs are reserved, not registered.**

Manuscript DOI: `10.5281/zenodo.25189138` (reserved).
Software/data DOI: `10.5281/zenodo.25189150` (reserved).
Author ORCID: `0009-0005-7242-6144`.
Research repository: https://github.com/dome198/ai-reliability-observatory (private pending approval).
Neither reserved DOI is registered until publication.

This package accompanies the preprint draft *The Hidden Cost of AI Reliability: A Single-User Case Study of User-Built Defensive Infrastructure and Its Operational Overhead in Agentic AI Systems*. It contains:

| Folder | Content |
|---|---|
| `code/` | log-analysis scripts (Python 3, standard library only) and unit tests |
| `tools/` | manuscript-support scripts (bibliography rendering, number cross-check) |
| `data/` | anonymised aggregate tables behind the numbers in the manuscript |
| `docs/` | methodology, reproduction instructions, privacy review |

**What is not here:** raw logs, prompts, model outputs, file paths, session identifiers, free-text incident descriptions, the review samples, and the author's environment-specific pattern file (see `docs/REPRODUCE.md`).

## Evidence classes used in all tables
`observed` (deterministic count), `estimated` (derived with a stated rule or assumption), `candidate` (automatic pattern match, **not a verified failure**), `verified` (human-reviewed; **no result has this status**), `hypothesis`.

## Quick start
```
cd code
python3 -I tests/test_dedup.py          # 29 synthetic tests; exit code 0 = pass
python3 -I ai_naplo_audit.py --cc-root <claude projects dir> --oc-db <opencode.db> --out out/audit
```
Edit `patterns_example.json` (or point `ARO_PATTERNS` at your own file) to describe *your* defensive files; the example is generic. Results for other environments will differ.

## Licences
Code: MIT. Data and documents: CC BY 4.0 (to take effect on release; see `DATA_LICENSE.md`).
