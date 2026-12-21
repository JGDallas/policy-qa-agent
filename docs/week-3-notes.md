# Week 3 notes

Week 3 diagnosed the retrieval misses, built a graded eval, grew the corpus from 30 to 72
documents, and measured all of it again. Every table below names its date, commit, corpus size
and number of runs; a number that comes from one run says so.

The raw result files behind these tables (the retrieval JSON and text reports, the judge check,
the three eval runs and the README run's `results.jsonl`) are not committed. They sit in
`evals/runs/` and in the lead's scratch folder, both git-ignored, because they hold question
and answer text. This file is the record; the numbers in it were copied from those files.

Commits named below are on the branch `week3/eval-and-corpus`. Where two commits are named for
one table, the first is the commit the run was made at.

## The five misses and what kind each is

Week 2 ended with five answerable questions that `vector+rewrite` did not find in the top 8:
s01, s06, f08, f11 and f19. Before changing anything, `make eval-misses` was run on them
(2026-12-20, commit `6d89d29`, 30 documents / 2,182 chunks, one run, 5 rewrite calls, $0.024).
The "deep rank" is the position of the labelled chunk when every chunk in the corpus is ordered
by vector distance, so it shows whether a miss is near (9) or far (400).

| Question | Deep rank, question | Deep rank, rewrite | Kind | What was done |
| --- | --- | --- | --- | --- |
| s01 | 132 | 4 | retrieval | Nothing in week 3. The label is right and the chunk (1804) states the 60 days. The rewrite finds it at rank 4, the question at 132, and fusion drops it |
| s06 | 53 | 9 | label | Second label added: the outpatient guide section "OUTPATIENT SETTINGS" states the rule for a clinic, which the first label (III.E) does not |
| f08 | 70 | 80 | label | Second label added: section 140.4 states the same rule as 140.8.2, and 140.8.2 points to it |
| f11 | 124 | 37 | chunking | Not fixed (ECS tech debt 321). A sentence was taken for the heading, so the chunk starts mid-sentence |
| f19 | 89 | 9 | retrieval | The rule is the last sentence of a three-rule chunk. Later it also gained a second label (see below) |

None of the five was in the top 8 of `vector+rewrite` at that commit.

What this tells and does not tell. "Kind" is the lead's reading of the chunk text beside the
question, not something a test proves. The new s06 label is also on a wide section (29 chunks
carry s06's labels at the final corpus), so after the fix that question is easy to hit and may
flatter hit@8 on the seen set by one.

## Label and reference changes

Each was made after reading the labelled text. "The lead" in this file and in the question files is the coordinating agent, not the owner: no person audited the answers.

| Question | Change | Why | Commit |
| --- | --- | --- | --- |
| f08 | second label, section 140.4 | states the same rule | `ba53941` |
| s06 | second label, outpatient guide | states the rule for a clinic | `ba53941` |
| f19 | second label (`uci-charity-care`, "II. SETTING") and a reference naming both hospitals | in the judge check the judge called the answer correct where the week-2 hand check had said partial: the answer is right for UCI Health, whose policy also covers physician fees, and the reference had not named the hospital | `586df31` |
| f20 | second label (`utmc-hand-hygiene`, "(D) Procedure") and a reference saying the two documents differ | the answer correctly reported that the Toledo policy and the CDC differ; the reference gave only the CDC side, so the judge said "wrong" | `586df31` |
| g02 | reference corrected: it no longer says "or the set fee", which its passage does not say | found in review before the paid run | `061a68d` |
| g05 | second label, section 20.5.3 | that section states the same supervision rule | `061a68d` |
| g01, g02, g05, g06, g08, g10, f10, f20 | references reworded | a read-only check found runs of more than five consecutive words copied from the labelled passage; reworded after the README run (`061a68d`) with the meaning unchanged and no rerun | final fix wave, after `136cdd9` |

Coarse labels. Some grown questions carry labels on wide sections, so a hit is easy to get
there. Chunks carrying each question's labels at the final corpus (the `chunks` column of the
72-document grown bake-off): g07 91, g01 81, g08 27, g04 21, g09 20, g02 14, g05 11. The Task 5
review named g07, g09, g01, g05, g08 and g02 as coarse; its counts for g09 (55) and g05 (39)
were higher than the final table's. Either way, retrieval scoring (hit@8) is lenient on those
questions. The graded eval does not depend on the label to mark an answer correct: the judge
grades against the reference. The label only feeds the "cites the labelled section" figure and
hit@8.

## Retrieval bake-off, repeated

Before week 3 every number came from one run. A rewrite is a model call and its wording changes
from run to run, so every bake-off below is five runs, each with fresh rewrites. Command:
`uv run python -m policyqa.evals.retrieval --runs 5 --set <file>` (the Makefile target
`make eval-retrieval SET=... ARGS="..."` passes `ARGS` on). `k = 8`, `candidates = 50` unless stated. Rewrite
model `claude-opus-5-5`.

hit@8 is the number of questions whose labelled section was among the 8 passages, out of 20
(fresh), 8 (seen) or 10 (grown). Cells list the five runs.

### Fresh questions, before and after the corpus grew

| Mode | 30 docs, 2026-12-20, `ba53941`, 5 runs | 73 docs, 2026-12-20, `58c0da3`, 5 runs | 72 docs, 2026-12-20, `061a68d`, 5 runs |
| --- | --- | --- | --- |
| vector | 16 16 16 16 16 | 16 16 16 16 16 | 16 16 16 16 16 |
| hybrid | 14 14 14 14 14 | 13 13 13 13 13 | 13 13 13 13 13 |
| hybrid+rerank | 16 16 16 16 16 | 17 17 17 17 17 | 17 17 17 17 17 |
| vector+rewrite | 17 17 17 17 17 | 17 18 18 18 18 | 18 17 17 18 18 |
| hybrid+rewrite | 16 16 16 15 15 | 16 17 16 18 16 | 15 16 15 16 15 |
| hybrid+rewrite+rerank | 17 17 17 16 17 | 17 17 18 17 17 | 18 17 18 18 18 |

**Caveat on the 30 to 73 document comparison.** It is not a pure corpus comparison. The f19
question gained its second label in Task 2 (`586df31`), after the 30-document runs and before
the 73-document ones, and f19 is now found at rank 1 by vector search. So up to one question of
any gain from 30 to 73 documents is the label, not the corpus. The 72-document column is at a
later commit with the same labels as the 73-document one, minus one removed document
(`mshs-social-media`).

With that caveat, the corpus growing from 30 to 72 documents did not hurt the modes that ranked
well: `vector+rewrite` held at 17 or 18 of 20, and plain `vector` stayed at 16 on every run.
`hybrid` fell from 14 to 13.

### Seen questions (reported, not used to decide)

| Mode | 30 docs, `ba53941`, 5 runs | 73 docs, `58c0da3`, 5 runs | 72 docs, `061a68d`, 5 runs |
| --- | --- | --- | --- |
| vector | 6 6 6 6 6 | 6 6 6 6 6 | 6 6 6 6 6 |
| hybrid | 5 5 5 5 5 | 5 5 5 5 5 | 5 5 5 5 5 |
| hybrid+rerank | 6 6 6 6 6 | 6 6 6 6 6 | 6 6 6 6 6 |
| vector+rewrite | 7 7 7 7 7 | 7 7 7 8 7 | 7 7 7 7 7 |
| hybrid+rewrite | 8 8 8 8 8 | 8 8 8 8 7 | 8 8 8 8 8 |
| hybrid+rewrite+rerank | 7 7 7 7 7 | 7 7 7 7 7 | 7 7 7 7 7 |

### Grown questions, 72 documents only

New this week (`evals/grown.yaml`, 10 answerable questions). 2026-12-20, `061a68d`, 72
documents, 5 runs.

| Mode | hit@8 of 10, five runs |
| --- | --- |
| vector | 8 8 8 8 8 |
| hybrid | 8 8 8 8 8 |
| hybrid+rerank | 8 8 8 8 8 |
| vector+rewrite | 9 9 9 9 9 |
| hybrid+rewrite | 9 9 9 9 9 |
| hybrid+rewrite+rerank | 9 9 8 9 9 |

### The mode decision, re-applied

The week-2 rule (simplest mode within one question of the best) was applied again at the final
corpus, with the fresh and grown sets deciding and the seen set reported, as the Task 1 ruling
set out. Sum of the two sets' medians over 5 runs, 2026-12-20, `061a68d`, 72 documents:

| Mode | Fresh median + grown median | Sum | Lowest of the five run sums |
| --- | --- | --- | --- |
| vector | 16 + 8 | 24 | |
| hybrid | 13 + 8 | 21 | |
| hybrid+rerank | 17 + 8 | 25 | |
| vector+rewrite | 18 + 9 | 27 | 26 |
| hybrid+rewrite | 15 + 9 | 24 | |
| hybrid+rewrite+rerank | 18 + 9 | 27 | 26 |

The best is 27. Within one question of it: `vector+rewrite` and `hybrid+rewrite+rerank`. The
simplest comes first in the order of `MODES`, so **the mode stays `vector+rewrite`**. Plain
`vector` is 3 below, so the rewrite call stays.

What the final retrieval tables show about particular questions (72 documents, 5 runs):

- `vector+rewrite` never finds f08 (0 of 5) although plain `vector` finds it every run (rank 4).
  It never finds f11 or g08 either. s01 is found by no mode except the two `hybrid+rewrite`
  modes. f13 is found by `vector+rewrite` in 3 of 5 runs.
- g06 is found in 5, 5 and 4 of 5 runs by `vector+rewrite`, `hybrid+rewrite` and
  `hybrid+rewrite+rerank`, and in 0 of 5 by the three non-rewrite modes (72 documents,
  commit `061a68d`, `found_in_runs` in `t6-bakeoff-72docs-grown.json`): this is where the
  rewrite earns its keep on the grown set.
- Median time for one retrieval, fresh set, run 1 (rewrite call not included): `vector` 0.010 s,
  `hybrid` 0.036 s, `hybrid+rerank` 0.432 s, `vector+rewrite` 0.018 s, `hybrid+rewrite` 0.256 s,
  `hybrid+rewrite+rerank` 0.674 s. The rewrite call itself had a median of 2.286 s on that set.

Where the labelled passage ranks, after the corpus grew (`make eval-misses --rewrite`,
2026-12-20, `58c0da3`, 73 documents, one run; deep rank question / rewrite):

| Question | Deep rank, question | Deep rank, rewrite | In top 8 of `vector+rewrite` |
| --- | --- | --- | --- |
| s01 | 192 | 5 | no |
| s06 | 3 | 2 | yes (rank 1) |
| f08 | 4 | 59 | no |
| f11 | 130 | 71 | no |
| f19 | 1 | 2 | yes (rank 1) |

### Candidates 200

Single change tried: send 200 results from each search into fusion instead of 50
(`--candidates 200`). The plan's rule, written before any run: adopt it only if the fresh-set
median gains at least 2. 2026-12-20, `ba53941`, 30 documents, `vector+rewrite`, 5 runs.

| Candidates | Fresh hit@8 of 20, five runs | Median, min | Seen hit@8 of 8, five runs |
| --- | --- | --- | --- |
| 50 | 17 17 17 17 17 | 17, 17 | 7 7 7 7 7 |
| 200 | 18 15 17 16 18 | 17, 15 | 7 7 6 7 7 |

The median is 17 either way and the spread widened (15 to 18, against 17 every run). **The
default stays 50.** Rewrite cost of the 200-candidate runs: $0.47 (fresh) and $0.14 (seen).

## The judge check

The graded eval needs a judge, and a judge is only worth anything if it agrees with a careful
reader. Two checks were run before the eval was trusted.

**The judge is a model: `claude-opus-5-5`, the same model that writes the answers.** A model
grading its own family's output can share its blind spots, and nothing here separates the two.
The check below compares it with the week-2 hand check, which was made by the agent that built
the system, not by the owner. Agreement between the two is agreement between two readings that
a model produced. It is some evidence, not proof of correctness.

**Check 1: the 28 week-2 answers with status `answered`, plus controls.** 2026-12-20, commit
`8f50103`, 30 documents. The judge graded each of the 28 saved answers against the new
references and its verdict was compared with the week-2 hand verdict. Controls: the reference
itself as the answer for 5 questions (it must be `answers_correctly`), and one fixed off-topic
sentence as the answer for 5 questions (it must not be). 38 judge calls, 81,078 input and
9,054 output tokens, $0.51.

**Check 2, after changing the judge:** the judge is now shown each cited passage's publisher
and source URL, and its prompt gained one sentence saying that naming a document or its
publisher is not a factual statement to check. The reason: in check 1 the judge marked answers
as unsupported (`supported = false`) for naming a publisher it had not been shown. 2026-12-20,
commit `586df31`, same inputs, 38 calls, 88,917 input and 8,995 output tokens, $0.54.

| | Check 1 (`8f50103`) | Check 2 (`586df31`) |
| --- | --- | --- |
| Agreed with the week-2 hand verdict | 26 of 28 | 26 of 28 |
| Disagreements | f19, f20 | f19, f10 |
| `supported = false` | 5 of 28 (s06, f09, f14, f19, f20) | 2 of 28 (s06, f20) |
| Reference as the answer (5 questions) | 5 of 5 `answers_correctly` | 5 of 5 `answers_correctly` |
| Off-topic sentence (5 questions) | 5 of 5 `does_not_answer` | 5 of 5 `does_not_answer` |

What each disagreement was:

- **f19**: hand check said partial, judge said correct. In check 1 the reference did not name
  the hospital and the answer covered UCI Health, whose policy also covers physician fees.
  The reference was fixed (it now names both hospitals). In check 2 the disagreement remains:
  the answer is right for UCI Health, and the hand check was stricter than the corrected
  reference.
- **f20**: hand check said correct, judge said wrong (check 1 only). The reference gave only the
  CDC side, and the answer correctly said the Toledo policy and the CDC differ. A reference
  defect, fixed in `586df31`.
- **f10**: hand check said correct. In check 1 the judge agreed; in check 2 it said wrong,
  because the answer adds that audio-video supervision could qualify, which the reference does
  not say. This is the one verdict that changed between two runs on identical input (same
  question, same answer, same references and passages), so the judge is not perfectly
  repeatable: 1 of 28 verdicts changed. f10's reference was left as written.
- **supported = false** in check 1 for f09 and f14 happened only because the answer names the
  publisher, which the judge was not shown. That is the change made for check 2. The risk of
  that change: an invented attribution that matches a title or publisher would now pass.

The judge was accepted for the graded eval on 26 of 28, twice, with its run-to-run change
stated here. The controls show it separates a correct answer from an off-topic one on five
questions each; they do not show how it treats an answer that is nearly right.

## The graded eval: baseline, and what to do about partial answers

### Baseline

`make eval`, one run, all 35 questions of `seen.yaml` and `fresh.yaml`. 2026-12-20, commit
`586df31`, 30 documents / 2,182 chunks. 0 errors.

| Of the 28 answerable | Count |
| --- | --- |
| correct | 24 (85.7%) |
| wrong | 0 |
| partial (judge: the answer does not state the answer) | 3 (s01, s08, f11) |
| refused | 1 (f13, whose label was not retrieved this run) |

Of the 7 unanswerable: 6 refused, 1 partial (f22), 0 answered. The correct answers cited the
labelled section in 23 of 24. The judge found the answer supported by its citations in 26 of 28
judged answers (not: f15, s06). Dollars: rewrite $0.15, answer $1.26, judge $0.49, total $1.91.
Four rows the judge called partial (s01, s08, f11, f22) are the "before" for the next step.

### Three options for the partial answer (ECS tech debt 323)

Week 2 found that a reply can carry one true cited sentence beside "the passages do not say",
and the page shows it as an ordinary answer. Three fixes were considered: a third status, a
page treatment, and a prompt change. The plan fixed the order and the rule **before any
measurement**: try a third status declared by the model (`[full]` or `[partial]`) first. Keep
it only if all three hold: it flags at least half of the rows the judge grades partial; it
flags at most 2 rows the judge grades correct; and the count of correct answers does not fall by
more than 1. If it fails, apply the prompt change instead, run once more, and keep that if
correct does not fall by more than 1 and the judged-partial rows fall.

Same 35 questions, 30 documents, one run each. 2026-12-20.

| Option | Commit | Correct of 28 | Wrong | Partial (answerable + unanswerable) | Refused (answerable + unanswerable) | Supported | Dollars |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Baseline, week-2 prompt | `586df31` | 24 | 0 | 3 + 1 | 1 + 6 | 26 of 28 judged | $1.91 |
| Third status | `0b4e1e8` | 26 | 0 | 2 + 3 | 0 + 4 | 27 of 31 | $1.97 |
| Prompt change | `eba9350` | 26 | 0 | 0 + 1 | 2 + 6 | 24 of 27 | $1.80 |

**Third status.** The service marked 9 rows partial. That was all 5 rows the judge graded
partial (s01, f11, s09, f22, f25), but also 4 rows the judge graded correct (f18, f19, s06,
s08): 4 of 26 correct answers against a limit of 2. Two of those four (f19 and s06) really do
cover only one of two documents, so the notice was arguably right, but the rule was written
before the measurement and was applied as written. The rule check: half of judge-partial rows
flagged, 5 of 5, pass; at most 2 correct rows flagged, 4, **fail**; correct falls by at most 1,
24 to 26, pass. It also moved two unanswerable questions (s09, f25) from refused to a flagged
partial answer, so correct refusals fell from 6 to 4 of 7. The status was dropped. The numbers
are kept so the owner can overrule.

**Third status was dropped because it flagged 4 of 26 correct answers, over the limit of 2.**

**Prompt change.** A reply that does not state the answer becomes the not-found sentence alone
(`answer.py`, in `_PROMPT_TEMPLATE`: "A passage about a related matter does not answer the
question..."). The rule check: correct falls by at most 1, 24 to 26, pass; judged-partial rows
fall, 4 to 1, pass. **Kept.** The two answerable questions that now refuse are s01 and f11,
the two whose labelled section retrieval does not reach. The one remaining judge-partial row is
f22, which keeps tech debt 323 open at low severity. Of 27 judged answers, 24 were supported
(not: f12 adds "POS 81", s05, s06). It cited the labelled section in 24 of 26 correct answers.

ECS decision TS-DEC-076: partial answers are handled by the prompt change, not by a third
status. Cost if wrong: an answer holding a useful related fact is withheld. s01 and f11 now
refuse instead of describing nearby passages. Reading the table: the rise of correct from 24 to
26 is not evidence that either change helped. Each is one run, the judge is not perfectly
repeatable (above), and retrieval varies between runs: f13 was refused in the baseline because
its label was not retrieved that run. The rule only asks that correct not fall.

The third-status code was built, measured and reverted (`0b4e1e8` then `c58356c`), so the
history holds both the code and the revert. The final tree has no trace of it.

## The corpus: 30 to 72 documents

| | Documents | Chunks |
| --- | --- | --- |
| Week 1 and 2 | 30 | 2,182 |
| After Task 4 ingest (`58c0da3`) | 73 | 4,109 |
| After `mshs-social-media` was dropped (`9fd208d`) | 72 | 4,103 |

43 documents were added: 21 federal and 22 hospital or clinic documents (15 of those 22 are
staff policies, 15 come from the University of Toledo, counted from the document ids). They were
chosen from a research pass by a separate agent over 129 candidate URLs (62 ok, 13 blocked, 54
failed), then cut to 43 by the lead: documents of 120 pages or more, thin landing pages, one
near-duplicate, one with an inferred publisher and four thin HR admin pages were left out.
Because one research pass chose the pool, corpus topics skew toward what that pass found, and
the University of Toledo is the largest single publisher among the additions. The reviewer read
the first and a middle chunk of all 43 and found each to be the named document from the named
publisher; no patient information was found.

**Dropped: `mshs-social-media`.** Its text carries a named staff member's email address and
mobile number. That is not protected health information, but a private person's contact details
have no place in a demo corpus and an answer could surface them. It was removed from the
manifest and the database (6 chunks); 14 of the 15 staff policies remain, and two other
social-media policies stay.

**Withdrawn by its publisher: `uci-dress-code`.** One of the original 30 documents. Its URL now
redirects to a 404 page, so `make ingest` exited 1 on every run. Dropping it would break s03's
label and change the baseline mid-week. Instead a manifest entry can now carry
`withdrawn: "<date>: reason"` (`fetch.py:33`): such an entry is not fetched and is not a
failure, it is loaded from its local copy in `data/` (fetched 2026-12-18), and if the copy is
missing it is skipped with a warning. Normal entries still fail loudly. Consequence: **a fresh
clone cannot rebuild this document.** It rebuilds 71 of 72, and s03's label then does not
resolve there. The document is kept loaded from a copy its publisher took down.

Other known state of the new documents: `mln-cms1500` and `mln-cms1450` share about 70% of
their text; the id `cdc-meds-storage-dental` is the dental infection-prevention summary, not
medicine storage; five documents open with a heading-only chunk; `unc-social-media` (2016),
`ucsf-medstaff-rules` (2010 base) and `umc-lv-hr-manual` (2019) are old.

### The grown question set

`evals/grown.yaml`: 13 questions (g01 to g13), 10 answerable on 9 documents and 3 unanswerable
(service animal, latex allergy, bereavement leave). The documents were picked by a fixed md5
order of the new document ids, not by searching. The seven old
unanswerable questions were re-checked against the new documents by plain text search: none
became answerable (f22, vaccine refrigerator temperature, stays unanswerable: the 11 chunks of
the new vaccine-storage document state no temperature). The label caveat from above applies
here.

## Rewrite model comparison

The week-3 plan fixed this rule before any run: a cheaper model is a candidate only if, summed
over the three question files, its median hit@8 is no lower than Opus's and its minimum is no
lower than Opus's minimum. If there is a candidate, run the eval once with the cheapest one and
switch only if correct is within 1 and wrong does not rise. Otherwise the rewrite stays on Opus.

2026-12-20, commit `061a68d`, 72 documents, mode `vector+rewrite`, 5 runs, three files (38
answerable questions), 190 rewrite calls per model. The Opus arm is the `vector+rewrite` rows
of the retrieval bake-off above.

| Rewrite model | hit@8 of 38, summed over seen + fresh + grown, five runs | Median | Min | Rewrite dollars for the 190 calls | Median rewrite time (seen / fresh / grown) |
| --- | --- | --- | --- | --- | --- |
| `claude-opus-5-5` | 34 33 33 34 34 | 34 | 33 | $0.83 | 1.62 / 2.29 / 1.65 s |
| `claude-sonnet-5-5` | 32 34 34 35 35 | 34 | 32 | $0.32 | 1.71 / 1.61 / 1.76 s |
| `claude-haiku-5-5` | 31 34 35 34 35 | 34 | 31 | $0.011 | 0.79 / 1.02 / 0.94 s |

Both cheaper models have the same median as Opus and a lower minimum (32 and 31 against 33), so
neither passes the rule. **The rewrite stays on `claude-opus-5-5`.** Haiku's median equals
Opus's and its lowest run was two questions lower. The cost of following the rule is about
$0.004 per question in rewrite spend that Haiku would save. No eval was run with Haiku, because
the rule names a candidate first and there was none. The prices used are in `Settings.model_prices`, which reads Anthropic's
published prices as of 2026-12-20; the dollars here are computed from logged tokens, not read
from a bill.

## The final eval (the README run)

**2026-12-21 (UTC, the date the eval header printed), commit `061a68d`, 72 documents / 4,103 chunks, 3 runs, 48 questions per run (38
answerable and 10 unanswerable), answer, rewrite and judge all `claude-opus-5-5`. 0 errors.**
This is the run the README quotes. Command: `make eval RUNS=3`.

Counts per run (answerable questions are 38 per run):

| | Run 1 | Run 2 | Run 3 | All 3 runs (of 114) |
| --- | --- | --- | --- | --- |
| Correct | 32 | 35 | 33 | 100 (87.7%) |
| Wrong | 1 | 0 | 0 | 1 (0.9%) |
| Partial | 1 | 1 | 1 | 3 (2.6%) |
| Refused when answerable | 4 | 2 | 4 | 10 (8.8%) |
| Unanswerable refused (of 10) | 10 | 10 | 10 | 30 of 30 (100%) |
| Correct answers that cite the labelled section | 30 of 32 | 33 of 35 | 31 of 33 | 94 of 100 (94.0%) |
| Answers judged fully supported by their citations | 33 of 34 | 36 of 36 | 31 of 34 | 100 of 104 (96.2%) |
| Dollars | $2.39 | $2.42 | $2.37 | $7.18 |

Accuracy (correct of answerable) per run: 84.2%, 92.1%, 86.8%; minimum 84.2%, median 86.8%,
maximum 92.1%. "Judged" counts the answers the judge saw: those with status `answered`; a
refusal is not judged.

The same run split by question file, answerable questions only, three runs together:

| File | Questions x runs | Correct | Refused | Partial | Wrong |
| --- | --- | --- | --- | --- | --- |
| `seen.yaml` | 8 x 3 = 24 | 21 | 3 | 0 | 0 |
| `fresh.yaml` | 20 x 3 = 60 | 54 | 5 | 1 | 0 |
| `grown.yaml` | 10 x 3 = 30 | 25 | 2 | 2 | 1 |

What changed between runs, by question:

- **Always refused: s01 and f11.** In all 3 runs the labelled passage was not among those sent
  to the model (`sent` false) and the status was `not_found`.
- **Varied: f13** (refused, correct, refused), **g08** (refused, correct, refused), **f18**
  (partial, correct, correct), **g06** (wrong, partial, partial). Everything else answerable
  was correct in all three runs.
- All 30 unanswerable runs were refused; none was answered and none was partial.

**The one "wrong" is g06, run 1.** The question asks what a manager must do right away on
hearing that a patient may have been seriously harmed, and who it goes to next. The answer
gave the general reporting path from the cited policy (make the patient safe, log the event
within 24 hours, administration reports externally) and left out the serious-harm chain the
reference holds: decide whether it may be a sentinel or never event, then the house supervisor,
the administrator on call and the chief medical officer. The judge graded the same kind of
answer "partial" in runs 2 and 3. So this is an incomplete answer that the judge graded
"wrong" once and "partial" twice, not a false statement: the judge's reason for run 1 says its
claims are all drawn from the cited passages. Not checked here: the cited passages themselves;
the judge's reason and the answer text were read against the reference. Treat it as judge
variance between wrong and partial on an answer that does not complete the chain.

Retrieval note. The labelled section was sent to the model in the run-1 answer for g06 (`sent`
true) and cited. The incompleteness is therefore not a retrieval miss.

What this run does not show:

- Three runs of the same 48 questions. The spread (accuracy 84.2% to 92.1%) is the model's and
  the judge's variation on identical questions; it does not measure variation across new
  questions.
- The grading is by `claude-opus-5-5`, the same model that answers (see "The judge check").
- Some grown questions have coarse labels, so the "cites the labelled section" figure is lenient
  there.
- The corpus is 72 documents chosen by one research pass; a clinic's own policies are not in it.

## Cost

**API spend for the week.** Dollars come from logged tokens at the prices in `Settings`, not
from a bill. Ledger kept during the work:

| Date | What | Dollars | Running total |
| --- | --- | --- | --- |
| 2026-12-20 | miss report, 5 questions | 0.02 | 0.02 |
| 2026-12-20 | bake-off x5, 30 documents, both sets | 0.62 | 0.64 |
| 2026-12-20 | candidates 200, x5, both sets | 0.62 | 1.26 |
| 2026-12-20 | judge check | 0.51 | 1.77 |
| 2026-12-20 | judge check re-run | 0.54 | 2.31 |
| 2026-12-20 | eval smoke test, 3 questions | 0.15 | 2.46 |
| 2026-12-20 | graded eval baseline, 1 run | 1.91 | 4.37 |
| 2026-12-20 | partial-status option, 1 run | 1.97 | 6.34 |
| 2026-12-20 | prompt-change option, 1 run | 1.80 | 8.14 |
| 2026-12-20 | bake-off, 73 documents, x5, plus miss report | 0.66 | 8.80 |
| 2026-12-20 | bake-off, 72 documents, x5, three files | 0.83 | 9.63 |
| 2026-12-20 | rewrite-model comparison (Sonnet, Haiku) | 0.33 | 9.96 |
| 2026-12-21 | README eval, 48 questions x 3 runs | 7.18 | 17.14 |

**$17.14 of the $25 cap for weeks 3 and 4 is spent; $7.86 is left for week 4.**

**One eval run.** From the README run, 2026-12-21, `061a68d`, 72 documents, per run of 48
questions (tokens are input / output):

| | Run 1 | Run 2 | Run 3 |
| --- | --- | --- | --- |
| Rewrite | 11,324 / 7,497 ($0.20) | 11,324 / 7,914 ($0.20) | 11,324 / 7,832 ($0.20) |
| Answer | 262,564 / 28,254 ($1.62) | 260,814 / 28,827 ($1.62) | 264,021 / 28,365 ($1.62) |
| Judge | 98,275 / 9,454 ($0.58) | 103,613 / 9,212 ($0.60) | 97,616 / 7,644 ($0.54) |
| Total | $2.39 | $2.42 | $2.37 |

Over the three runs: rewrite $0.60, answer $4.86, judge $1.72, total $7.18. **`make eval` costs
about $2.40 per run of 48 questions.** That is about 5 cents a question with the judge in, and
about 3.8 cents without it (the week-2 figure, 4 cents, covered the rewrite and answer only).
No prompt caching was used.

**Subagent tokens** (implementers, reviewers and the research agent, as reported by each task's
notification; they are tokens, not dollars):

| Task | Role | Tokens |
| --- | --- | --- |
| 1 | implementer | 125,629 |
| 1 | reviewer | 112,197 |
| 2 | implementer (with follow-up and fix round) | 195,278 |
| 2 | reviewer | 118,913 |
| 2 | re-reviewer | 83,037 |
| 3 | implementer (with the fallback) | 107,617 |
| 3 | reviewer | 92,506 |
| 3 | final-state reviewer | 82,622 |
| 4 | research agent | 129,374 |
| 4 | implementer (with fix rounds) | 130,279 |
| 4 | reviewer | 110,838 |
| 4 | re-reviewer | 82,470 |
| 5 | implementer (with follow-up) | 134,118 |
| 5 | reviewer | 121,304 |
| 6 | implementer (with follow-up) | 258,788 |
| 6 | reviewer | 156,288 |

Per task: Task 1 237,826; Task 2 397,228; Task 3 282,745; Task 4 452,961 (research agent
included); Task 5 255,422. Tasks 1 to 5 together: 1,626,182. Task 6 (the author of this file),
Task 6 is the 258,788-token implementer and the 156,288-token reviewer below (415,076
together); Tasks 1 to 6 together: 2,041,258. The lead's own turns and the final whole-branch
review are not in the ledger.

## Left open at the end of week 3

- s01 and f11 are always refused. s01 is a retrieval miss (the rewrite finds the chunk at rank
  5, plain search at 192, and fusion drops it); f11 is a chunking problem (tech debt 321).
- The judge is the same model as the answerer, and its agreement with the week-2 hand check was
  measured on 28 answers, twice. Coarse labels on some grown questions are the same kind of
  limit. Both are ECS tech debt 325.
- `uci-dress-code` is loaded from a saved copy (ECS tech debt 324). A fresh clone builds 71 of 72 documents and
  s03's label does not resolve there. Week 4's notes must say so.
- Tech debt 323 (partial answers) is resolved by the prompt change; f22 was graded partial by the judge in both the baseline (`586df31`) and the prompt-change run (`eba9350`), and was refused in all 3 README runs (`061a68d`). Tech debt 320 (the s01 retrieval miss) is now medium severity.
- Not done on purpose (the plan's deferred list): chunker changes, any change to the six modes
  or the fusion constant, prompt caching and batch pricing, parallel eval workers, and the audit
  log and roles (week 4).
