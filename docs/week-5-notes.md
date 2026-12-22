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

## Result, graded answers: incomplete

One run, stopped by a $2.70 spending stop; the account's monthly API limit was reached in the same
run. 39 of 48 questions graded: 30 of 32 answerable correct, 0 wrong, s01 and f11 refused; 7 of 7
unanswerable refused; 28 of 30 judged answers fully supported (f12 and f16 were not).
Not graded: g01, g03, g05, **g06**, g08, g09, g11, g12, g13. So it is not yet shown that the g06
answer improved, only that the right passage now reaches the model. Answer-call cost on the graded
questions averaged 4.0 cents.
