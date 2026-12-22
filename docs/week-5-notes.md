# Week 5 notes: why search dropped passages it had found

2026-12-22, commit `7ec3eb5`, 72 documents, 4,103 chunks, role `manager`, `vector+rewrite`.

## Cause

Search runs twice, with the staff member's words and with a rewrite in policy words, and fuses
the two lists. With the usual constant (60), a passage middling in both lists beat one near the
top of a single list. For s01 and g06 the staff wording does not place the answering passage in
its top 50 at all, so only the rewrite could find it.

- **g06** was hidden by the eval: its section has six passages and the label counted any of them.
  The one with the answer was usually not sent. Labels can now carry `contains`, a phrase from the
  answering passage. "Found" below means that passage, so these numbers are stricter than the
  hit@8 numbers in earlier notes and cannot be compared with them.
- **f11** is mainly a chunking problem (ECS tech debt 321): a sentence was taken for a heading. In
  a simulation, repairing it moved the passage from rank 130 to 24 for the staff wording.

## Change

Fusion constant 10 instead of 60 when a rewrite is used, and 12 passages sent instead of 8.

## Result, retrieval only

Questions whose answering passage is among those sent, first rewrite of each:

| Set | Before | After | Note |
| --- | --- | --- | --- |
| `fresh`, `seen`, `grown` | 31 of 38 | 34 of 38 | f08, f13, g06 gained; used to choose the setting |
| `holdout` | 10 of 10 | 10 of 10 | rejected the first setting, then used to choose this one |
| `confirm` | 9 of 10 | 9 of 10 | written after the choice; the only unseen set |

Nothing that was found is lost. The unseen set shows no harm and no gain. Still missed: s01 (all
four rewrites), f04, f11 (three of four), g08, k10.

**Rejected: double weight on the rewrite, 10 passages.** It fixed s01 (three of four rewrites) but
lost h09 on all three, where the staff wording ranks the passage 9th and the rewrite 20th to 31st.
It had been fitted to the failing questions.

## Result, graded answers

One run of the 48 `fresh`, `seen` and `grown` questions, in two sittings (39, then 9 after the
account's monthly API limit was raised). "Before" is the three runs at commit `845300f`.

| Measure | Before (3 runs) | After (1 run) |
| --- | --- | --- |
| Answerable correct | 34, 34, 33 of 38 | 35 of 38 |
| Wrong | 0, 0, 0 | 0 |
| Partial | 1, 1, 2 | 0 |
| Answerable refused | 3, 3, 3 | 3 (s01, f11, g06) |
| Unanswerable refused | 10, 10, 10 of 10 | 10 of 10 |
| Judged answers fully supported | 35, 33, 34 of 35 | 32 of 35 (not f12, f16, g03) |
| Answer-call cost per question | 3.1 cents | 3.9 cents |

Level with before, not a measured gain. Support is one answer below the lowest earlier run; one run
cannot show whether that is real. `holdout` and `confirm` answers were not graded.

**g06 is better but not reliable.** It was refused in this run (partial in all three before) because
the passage was not sent. Only the rewrite finds it, and each rewrite differs. Over 12 rewrites (4
saved, 8 new) the passage is sent for 10, against 2 before the change; it misses when the rewrite
ranks it 5th. The retrieval table above uses one rewrite per question, so it hides this.

# Heading repair and exact search

2026-12-22, branch `fix-heading-detection`. No API calls; the saved rewrites were reused.

## Cause and change

PDF lines break anywhere, so a wrapped sentence can start with a number: "42 CFR §§ 422.504(i)(2)(i)
stipulates...", "411.404. Under these regulations...". These were read as headings, which cut the
passage in two and filed everything after it under a sentence. Now text:

- a line that starts with a legal citation (CFR, FR, U.S.C.);
- a dotted section number followed by a full stop, when the line is over 60 characters;
- a numbered line with one sentence ending and another starting inside it.

That exposed a second fault in `cms-som-app-v`: its contents list was kept, so 100 passages would
have been filed under the last entry, "Recipient Hospital Responsibilities". A run of five or more
section lines at the front is now dropped as contents, and "§489.20(l)" and "§489.24(a) - Title" are
read as headings. 13 of 72 documents changed; 4,103 passages became 4,100. Labels for f11, f16, g01,
g05 and g09 were moved to the new section names; the labelled text is the same.

## The approximate index lost results after the reload

After reloading, search through the hnsw index differed from an exact search on 57 of 68 questions
and lost f05's best match. Rebuilding the index did not fix it: the best match was still lost for 6
of 68 (role `manager`, 50 results). Before the reload the labelled passages had the same ranks either
way. Why it changed is not established. Exact search takes about 9 ms on 4,100 passages, so
migration `004` drops the index (ECS tech debt 322).

## Result, retrieval only

Exact search on both sides, passage among the 12 sent:

| Set | Before | After |
| --- | --- | --- |
| `fresh`, `seen`, `grown`, first rewrite | 34 of 38 | 35 of 38 |
| `holdout`, first rewrite | 10 of 10 | 10 of 10 |
| `confirm`, first rewrite | 9 of 10 | 9 of 10 |
| All saved rewrites | 94 of 107 | 97 of 107 |

f11 is the only question that changed: rank 1 on all four rewrites, from 42, missing, 12 and 34. The
rules were written with f11 in view, so this shows no harm, not a general gain. Still missed: s01,
f04, g08, k10.

The five questions with moved labels were then graded once (2026-12-22, commit `4015440`, $0.30):
f16, g01, g05 and g09 are correct and supported, and f11 is still refused. Before the fix the same
four were correct, with f16 judged unsupported; one run cannot say whether that is a gain. The
other 43 questions were not graded again.

f11 is now refused with its labelled passage in front of the model, and the refusal looks right. The
question asks about "a Medicare Advantage plan's fraud investigator"; the passage covers only the
I-MEDIC, a CMS contractor, and says nothing on the plan's own investigators. The question should be
reworded or dropped. It is left as it was here, so the scores before and after compare.

Not fixed: page headers in `cdc-opioid-pdf` ("50 MMWR / November 4, 2022") and table rows in
`cms-cpm-ch26` still read as headings. Ingest compares document text only, so a change that affects
heading levels but not text would not reload a document.

# The remaining misses

2026-12-22, branch `eval-misses`, 4,100 chunks, exact search. Saved rewrites reused; one paid check
($0.07). No change to the app.

| Question | Finding |
| --- | --- |
| f04 | Label too narrow. The first passage sent, from CDC's injection safety page, states the rule. The answer was already graded correct. Two labels added. |
| g08 | Label too narrow. UCSF's policy covers the point, and the answer that cited it was graded correct. Label added. |
| f11 | Faulty question, see above. Reworded to ask about the contractor; graded once, correct and supported. |
| s01 | Real miss. The section is split in two; the first half is sent, the second holds the 60 days. |
| k10 | Real miss, same cause: the passage just before the answer is sent first. |

With the new labels the passage is sent for 56 of 58 questions on the first rewrite (99 of 107 over
all saved rewrites). The rise from 54 is a correction to the labels, not better search. The two labels
were added after seeing what was sent, so they lean towards what search already finds.

**Possible fix, not built:** also send the next passage of the same section. Simulated on all saved
rewrites, before the label changes:

| Sent | First rewrite | All rewrites | Characters sent |
| --- | --- | --- | --- |
| 12 passages (now) | 54 of 58 | 97 of 107 | 13,208 |
| 18 passages | 55 of 58 | 101 of 107 | 19,840 |
| 12, plus the next of each | 56 of 58 | 103 of 107 | 18,788 |
| 8, plus the next of each | 54 of 58 | 97 of 107 | 13,065 |

It gains s01 (three of four rewrites) and k10 (all three) and loses none, for about 42% more text per
question. Ten variants were tried and the gain rests on two questions, so it needs new questions and
a graded run before it ships.

# Sending the next passage of the section

2026-12-22, branch `send-following-passage`. Retrieval only; no answers graded yet.

For each of the 12 passages sent, the next passage of the same section is now sent too
(`FOLLOW_PASSAGES`, on by default). Extras go after the 12, skip any already there, stay inside the
document and section, and pass the same role check. `eval-retrieval` has a new `sent` column;
`hit@12` still counts the ranked passages only.

| Saved rewrites, corrected labels | Off | On |
| --- | --- | --- |
| First rewrite of each question | 56 of 58 | 58 of 58 |
| All rewrites | 99 of 107 | 105 of 107 (s01 and h10 once each) |
| Characters sent per question | 13,210 | 18,779 |
| Passages sent per question | 12 | 17.1 |

Nothing found before is lost. The step was built because of s01 and k10, so those two are no
surprise. `evals/follow.yaml` has ten questions written before any search was run on them, all of
the kind this step can help. With the staff wording alone, 7 are found without the step and 8 with
it (n01). They have not been run with a rewrite, which is how the app searches.

To settle before merging: whether answers stay as accurate and as well supported with 42% more text.

## Graded answers

One run at commit `3b2cadf`: the usual 48 questions and the ten in `follow.yaml`, $4.19. "Before" is the
one run at `7ec3eb5`; since then headings, exact search and the f11 wording changed too, so the
difference is not from this step alone.

| Measure | Before | With the step | `follow.yaml` |
| --- | --- | --- | --- |
| Answerable correct | 35 of 38 | 37 of 38 | 10 of 10 |
| Refused though answerable | 3 | 0 | 0 |
| Wrong | 0 | 1 (f19) | 0 |
| Unanswerable refused | 10 of 10 | 10 of 10 | none in the set |
| Fully supported | 32 of 35 | 37 of 38 (not g03) | 10 of 10 |
| Input tokens per answer | 7,628 | 10,597 | 11,556 |
| Answer-call cost per question | 3.9 cents | 5.3 cents | 5.7 cents |

s01 is answered for the first time; f11 (reworded) and g06 are answered too.

**f19** asks whether free care on the hospital bill also covers the physician's bill. The UC Davis
policy contradicts itself: section III.D excludes "separately billed physician services (other than
emergency room physician services)", and section VI.I says the policy applies to "UC Davis Health
Physicians". The reference uses only VI.I, the answer only III.D ("usually not"), so the judge
marked it wrong. Both are incomplete; a good answer reports the conflict. The new step did not
send III.D: it is the first passage of its section, and the step only adds later ones. The rule set
before the run was to merge only with no wrong answer; the owner decided on 2026-12-22 to merge and to
correct the reference, which now expects both statements. The table keeps the grade as given. Open:
the app can report one side of a contradiction inside a single policy.
