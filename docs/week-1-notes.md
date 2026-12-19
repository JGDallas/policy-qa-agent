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

## Retrieval check

A 10-question hand check of search quality, not an evaluation: the questions are few and
were written by the same person who built the system (an AI agent that had read some of
the chunk text), and hits were judged by eye. The real eval set comes in week 3.

Method. The ten questions below, with the expected document and section for the eight
answerable ones, were written down before any search was run, and none was edited after
its result was seen. Each question is run as `make search q="..."` (k = 5, audience `all`).
A hit means the expected document is in the top 3 and the passage there is from the expected
section. The expected sections were taken from the section paths stored in the database.
The eight answerable questions come from eight different documents.

| # | Question (as staff would ask it) | Expected document | Expected section |
| --- | --- | --- | --- |
| 1 | A patient's lab results were emailed to the wrong person. How long do we have to tell the patient? | hhs-breach | Breach Notification Rule > Breach Notification Requirements > Individual Notice |
| 2 | Can a family member stay with a patient after visiting hours are over? | utmc-visitation | (D) Procedure |
| 3 | Are nurses allowed to have visible tattoos at work? | uci-dress-code | III. POLICY |
| 4 | Can a patient get financial assistance even if they never filled out the application? | uci-charity-care | IX. PRESUMPTIVE ELIGIBILITY |
| 5 | If a patient comes back to our rural clinic in the afternoon, do we bill that as a second visit? | cms-bpm-ch13 | 40 - RHC and FQHC Visits > 40.3 - Multiple Visits on Same Day |
| 6 | Does a patient with a contagious illness need to be isolated in an outpatient clinic? | cdc-isolation-precautions | III. Precautions to Prevent Transmission of Infectious Agents > III.E. Application of Transmission-Based Precautions in Ambulatory and Home Care Settings |
| 7 | A patient does not speak English. Can their relative interpret for the doctor? | lacdhs-language-services | PROCEDURES |
| 8 | Do we need a special agreement with our billing company before sharing patient information with them? | hhs-ba | Privacy Rule: Business Associates > Business Associate Agreements |
| 9 | How many paid sick days do staff get each year? | none (not in the corpus) | none |
| 10 | What are the steps to recalibrate the glucose meters in the clinic? | none (not in the corpus) | none |

Strictness notes written in advance: question 7 could also be answered by
`natividad-communication`, a second hospital language policy. Only `lacdhs-language-services`
counts as a hit for it. Question 6 may be answered in several places in the CDC guideline; only
the ambulatory care section counts.

### Results

Top 3 per question: score, document, section. A hit needs the expected document and section.

| # | Top 3 (score, document, section) | Hit in top 3 |
| --- | --- | --- |
| 1 | 0.719 cms-pim-ch04, 4.7.1 Conducting Investigations; 0.697 cms-pim-ch04, 4.5.1 UPIC and I-MEDIC Responsibilities; 0.692 utmc-consent, Review/Revision Date | no |
| 2 | 0.746 utmc-visitation, (D) Procedure; 0.739 utmc-visitation, (A) Policy statement; 0.734 utmc-visitation, (D) Procedure | yes (rank 1) |
| 3 | 0.782 uci-dress-code, III. POLICY; 0.689 uci-dress-code, III. POLICY; 0.669 uci-dress-code, III. POLICY | yes (rank 1) |
| 4 | 0.787 uci-charity-care, IX. PRESUMPTIVE ELIGIBILITY; 0.766 ucd-charity-care, VIII. REVIEW PROCESS; 0.736 ucd-charity-care, VI. ELIGIBILITY PROCEDURES | yes (rank 1) |
| 5 | 0.754 cms-bpm-ch13, 40.3 Multiple Visits on Same Day; 0.714 cms-bpm-ch13, 40.3 Multiple Visits on Same Day; 0.708 cms-bpm-ch13, 220.1 Preventive Health Services in RHCs | yes (rank 1) |
| 6 | 0.733 cdc-outpatient-guide, INTRODUCTION; 0.719 cdc-outpatient-guide, OUTPATIENT SETTINGS; 0.719 cdc-outpatient-guide, OUTPATIENT SETTINGS | no |
| 7 | 0.771 natividad-communication, A. DETERMINATION OF LEP STATUS; 0.768 natividad-communication, A. DETERMINATION OF LEP STATUS; 0.756 utmc-consent, IF PATIENT SPEAKS A LANGUAGE OTHER THAN ENGLISH... | no (see below) |
| 8 | 0.750 cms-pim-ch03, 3.2.3.3 Third-party ADR; 0.744 uci-charity-care, X. REVIEW PROCESS; 0.737 cms-pim-ch04, 4.9.1 Immediate Advisements to the OIG/OI | no |
| 9 (no answer) | 0.627 cms-bpm-ch13, 220.3 Preventive Health Services in FQHCs; 0.618 cms-cpm-ch09, 60.3 Payments for FQHC PPS Claims; 0.615 cms-som-app-g, 491.8(a) Staffing | n/a |
| 10 (no answer) | 0.737 cdc-outpatient-guide, OUTPATIENT SETTINGS; 0.673 cms-som-app-g, 491.11(d) Standard; 0.656 cms-som-app-g, 491.11(d) Standard | n/a |

After the results were in, for the four misses only, I asked how far down the expected
document was (k = 50). This did not change any result above.

- Q1: `hhs-breach` is not in the top 50 at all.
- Q6: `cdc-isolation-precautions` first appears at rank 37, in the measles section, not the
  ambulatory care section.
- Q7: `lacdhs-language-services` PROCEDURES is at rank 4, one place outside the top 3. Under the
  rule written in advance this is a miss.
- Q8: `hhs-ba` is not in the top 50 at all.

### Count

**4 of 8 answerable questions had the expected section in the top 3** (questions 2, 3, 4, 5;
all four at rank 1).

Top-1 scores of the eight answerable questions range from 0.719 to 0.787 (the hits: 0.746 to
0.787; the misses: 0.719 to 0.771). The two unanswerable questions scored 0.627 and 0.737.
The 0.737 for question 10 is inside the range of the answerable scores, so with this model a
single score cutoff would not cleanly separate answerable from unanswerable questions; question
9 scored lower than every answerable question. Two questions are too few to say more.

What the misses have in common (a pattern in four cases, not a proven cause): in questions 1
and 8 the expected passage names the topic with words the question does not use ("breach",
"business associate agreement"), while the question's own words ("emailed", "billing company",
"sharing") matched long CMS program-integrity chapters. In question 6 a broad CDC outpatient
guide outranked the narrower guideline section. All four misses are against HHS and CDC web
pages or very long CMS PDFs sitting beside many chunks on nearby topics; all four hits were
questions that reused the document's own vocabulary ("visiting hours", "tattoos",
"application", "visit"). Hybrid keyword plus vector search, or a re-ranker, are the
obvious things to try next; neither has been tried.
