# Week 1 notes

## Fetch

Trial run of all 46 candidates in `corpus/candidates.yaml` (2026-12-18, User-Agent
`policyqa-ingest/0.1`, one request at a time):

- Fetched: 42 of 46.
- Refused: 4 of 46, all with `403 Forbidden`. We did not retry with other headers.

| Document id | URL | Status |
| --- | --- | --- |
| hhs-access | https://www.hhs.gov/hipaa/for-professionals/privacy/guidance/access/index.html | 403 |
| osha-1910-1030 | https://www.osha.gov/laws-regs/regulations/standardnumber/1910/1910.1030 | 403 |
| osha-bbp-general | https://www.osha.gov/bloodborne-pathogens/general | 403 |
| osha-bbp-quickref | https://www.osha.gov/bloodborne-pathogens/quick-reference | 403 |

By host: osha.gov refused 3 of 3; hhs.gov refused 1 of 12 (the other 11 fetched).
cms.gov, cdc.gov and all hospital hosts answered.

Consequence: the manifest has no OSHA document, so the "spread of CMS, CDC, OSHA and HHS"
rule is met for CMS, CDC and HHS only.

`corpus/manifest.yaml` holds 30 documents: 18 federal (7 CMS, 7 HHS OCR, 4 CDC) and 12 hospital
from 7 organisations (University of Toledo 5, UC Irvine Health 2, and one each from LA County
DHS, Natividad, UC Davis Health, SF DPH, UNC Health). `make fetch` against it exits 0.

Observation: the 7 HHS HTML pages report `changed` on a second fetch minutes after the first,
so their bytes are not stable (probably page chrome). A changed sha256 will cause a re-ingest
of those documents. Checked in Task 2, see below.

Stability check (Task 2): fetching hhs-breach, hhs-tpo and hhs-ba again with our fetcher gave
files of identical length but different bytes, and the extracted blocks were identical for all
three. A byte-level `changed` on these pages therefore causes a re-ingest that produces the same
chunks; hashing the extracted text instead of the raw bytes would avoid it (not done this week).

## Chunking

Run on all 30 files in `data/` (2026-12-18): 2,182 chunks, and no document has zero chunks.
Chunks are at most 1,500 characters, with no overlap. "Title-only share" is the share of a
document's chunks whose section path is just the document title (no heading found above them).

| Document id | Format | Pages or bytes | Chunks | Section paths | Title-only share |
| --- | --- | --- | --- | --- | --- |
| cms-bpm-ch13 | pdf | 72 pages | 156 | 87 | 1% |
| cms-cpm-ch09 | pdf | 47 pages | 89 | 39 | 1% |
| cms-cpm-ch26 | pdf | 78 pages | 168 | 87 | 1% |
| cms-cpm-ch30 | pdf | 195 pages | 474 | 314 | 0% |
| cms-pim-ch03 | pdf | 108 pages | 227 | 89 | 0% |
| cms-pim-ch04 | pdf | 158 pages | 360 | 159 | 0% |
| cms-som-app-g | pdf | 90 pages | 174 | 33 | 1% |
| hhs-privacy-summary | html | 281672 bytes | 64 | 19 | 2% |
| hhs-security-summary | html | 277445 bytes | 23 | 13 | 4% |
| hhs-min-necessary | html | 206296 bytes | 6 | 4 | 17% |
| hhs-tpo | html | 214315 bytes | 12 | 3 | 8% |
| hhs-breach | html | 210246 bytes | 13 | 11 | 8% |
| hhs-ba | html | 225358 bytes | 12 | 7 | 0% |
| hhs-telehealth | html | 203951 bytes | 4 | 4 | 0% |
| cdc-hand-hygiene | html | 89391 bytes | 31 | 26 | 0% |
| cdc-outpatient-guide | pdf | 44 pages | 85 | 26 | 0% |
| cdc-isolation-precautions | html | 81849 bytes | 25 | 15 | 0% |
| cdc-standard-precautions-table | html | 55370 bytes | 3 | 2 | 0% |
| utmc-hand-hygiene | pdf | 5 pages | 12 | 10 | 8% |
| utmc-patient-rights | pdf | 6 pages | 26 | 24 | 4% |
| utmc-visitation | pdf | 5 pages | 11 | 6 | 9% |
| utmc-consent | pdf | 11 pages | 26 | 9 | 4% |
| utoledo-release-info | pdf | 14 pages | 25 | 5 | 4% |
| lacdhs-language-services | pdf | 9 pages | 17 | 10 | 6% |
| natividad-communication | pdf | 11 pages | 37 | 28 | 3% |
| ucd-charity-care | pdf | 11 pages | 27 | 15 | 0% |
| uci-charity-care | pdf | 13 pages | 34 | 19 | 3% |
| uci-dress-code | pdf | 5 pages | 13 | 7 | 8% |
| sfdph-authorization | pdf | 8 pages | 18 | 12 | 6% |
| unc-phi-authorization | pdf | 4 pages | 10 | 7 | 10% |

Known limits of the heading rules (seen in the real files, not fixed):

- Long numbered headings wrap onto a second line in CMS manuals. The first line becomes the
  heading and the second line starts the section body.
- A few table rows in CMS manuals still look like headings (a lone number followed by a label).
- Hospital policies with a header block (name, number, approvers) put that block in the first
  chunk under the document title.
- The CMS State Operations Manual contents list uses `§491.x` (no space) while the body uses
  `§ 491.x`, so the contents entries are not matched as duplicates; they become headings with no
  body and produce no chunks.
- Signature and approval blocks at the end of hospital policies are kept as text.

## Ingest

- Documents loaded: 30 of 30; failed: 0.
- Total chunks in the database: 2,182.
- First `make ingest` (`--skip-fetch`, includes the ~64 MB model download and CPU embedding): about 56 seconds wall clock.
- Second run, with fetch: all 30 documents logged `current`; row counts unchanged (30 documents, 2,182 chunks). Currency is keyed on extracted text, so HTML pages whose bytes change on each fetch are not re-embedded.
- Image `policy-qa-agent-app`: 687 MB, model baked in; `docker run --network none` printed 384.
