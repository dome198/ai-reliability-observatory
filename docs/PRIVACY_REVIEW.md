# Privacy review of the release package (prepared and author-approved 2026-12-14)

## Scope
Every file in this package (code, tables, documents) was scanned for 27 pattern classes: names of the author's accounts, machines and internal systems; names of collaborators, correspondents and organisations met in the working environment; e-mail addresses; home-directory and local-folder paths; session and UUID identifiers; credential-like strings (API keys, bearer tokens, cloud keys); names of the operator's own tools and rule files.

## Result
Automated scan: **0 hits** after the remediations below. Reviewed and allowed: the generic macOS home-directory prefix in one script and in synthetic test data; synthetic all-same-digit UUIDs in the tests.

## Remediations made
1. Environment-specific path and tool patterns (which name internal tools, files and a third party's rule set) were moved out of the code into a private pattern file; the package carries a generic example and the SHA-256 of the private file.
2. Rule-file names in one script were generalised.
3. Local folder names and file paths were removed from all tables; inventory rows carry pseudonymous file IDs, class, size, line count and creation/modification month only.
4. Session identifiers, timestamps below day level in chain data, prompts, outputs, free-text incident descriptions and the review samples are not included; sampling is described by counts only.
5. A reference to a local folder in one table note was replaced.
6. Six rows of an earlier rule audit that quoted a second user's rule files are excluded from every released table; the second user's environment is not analysed.

## Residual risks - decisions for the author
| # | Risk | Note |
|---|---|---|
| R1 | The inventory table (class, size, lines, month per file) is a fingerprint of the author's setup for someone who knows it. | Could be coarsened to size bands. |
| R2 | The chain summary reveals control types; the manuscript additionally reports triggering events, dates and, for C4, minute-level times. | These details can identify events in the author's work and may constitute personal data in context. Author approval must cover both the aggregate table and manuscript. |
| R3 | Code comments and report strings are partly Hungarian. | No personal data; reveals language and some workflow vocabulary. |
| R4 | Provider and model identifiers appear in data tables. | Deployment facts of the author's own accounts. |
| R5 | The scan cannot detect re-identification from context. | Needs a human read of the final package. |
| R6 | The manuscript includes the author's name, detailed workflow and dated incident descriptions, including C4 minute-level times. | A separate manuscript scan is not consent or anonymisation; the author must explicitly approve these disclosures. |

## Third-party data
No log, file or message of another person is used. A second user's rule files, read in an earlier audit, are excluded. No correspondent is named. Human reviewers (a later phase) will need a confidentiality agreement; excerpts are not part of this package.

## Status
Prepared by an AI assistant; **not a legal opinion and not approved**. Release requires the author's explicit decision on R1-R6.

## Author decision (supersedes the preceding approval-pending status)
On 2026-12-14 the author explicitly approved R1–R6: the detailed pseudonymised data, controls, timestamps, Hungarian comments, provider/model identifiers and the author's name may be disclosed, subject to protection of third-party confidential data. MIT and CC BY 4.0 licences were approved. This consent authorises preparation, unpublished Zenodo drafts and DOI reservation, not public release. Public release requires one consolidated final author approval.
