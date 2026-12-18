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
of those documents. Worth checking in Task 2 whether the extracted text actually differs.
