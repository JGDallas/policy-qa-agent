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

# Policies that contradict themselves

2026-12-22, branch `finish-open-items`. 71 documents, 4,070 chunks, role `manager`.

## Cause and change

f19 was wrong because UC Davis says two things about physician bills and search ranked only one of them
high. Reading the library for more of the same gave 32 places where one policy states two different
things, in 18 documents. Each got a staff question and two rewrites: 64 searches. Three changes:

1. **Short policies are sent whole.** When at least two of the 12 passages come from the same policy of
   at most 35,000 characters, the rest of it is sent too, for up to two policies (`WHOLE_POLICIES`).
2. **One search result per policy.** Each passage used to be a search result of its own, with its
   title, address and markup, about 230 tokens each. Passages are now grouped by policy in reading order.
3. **The passage before each of the best three** is sent as well as the one after. g07 lost half a
   rule when a passage boundary moved: item a of a list ended one passage and item b began the next.

## Result, retrieval only

Chosen on half of the 32, confirmed on the other half. "Usual" is every saved rewrite of the older
questions.

| | Before | After |
| --- | --- | --- |
| Both statements sent, half used to choose | 9 of 30 | 23 of 30 |
| Both statements sent, other half | 21 of 34 | 30 of 34 |
| Usual questions, labelled passage sent | 105 of 107 | 106 of 107 |
| Characters sent per question | 18,707 | 32,054 |

In the four misses of the second half, the 12 passages held only one passage of the policy, or none.

Tried and dropped, on the half used to choose:

| Setting | Both sent | Why not |
| --- | --- | --- |
| One passage is enough, not two | 28 of 30 | 47,560 characters a question |
| At most one policy | 13 to 15 of 30 | misses too many |
| At most three policies | 23 of 30 | no gain, up to 84,573 characters |
| A budget of 40,000 to 60,000 characters | 17 to 21 of 30 | misses more for the same text |

What the grouping saves, in average input tokens per question (token counting endpoint, 29 usual and 11
conflict questions):

| | Usual | Conflicts |
| --- | --- | --- |
| Before these changes | 10,222 | 9,760 |
| Whole policies, one result per passage | 16,809 | 21,150 |
| Whole policies, one result per policy | 13,036 | 16,183 |

How often the passage just before a sent answer passage is sent too, where its section has one (the one
after always was, 113 of 113):

| Also send the passage before | Sent | Extra characters a question |
| --- | --- | --- |
| none | 70 of 93 | 0 |
| the best 1 | 76 of 93 | 221 |
| **the best 3** | 84 of 93 | 744 |
| the best 5 | 85 of 93 | 1,447 |
| all 12 | 93 of 94 | 4,287 |

## Graded answers

One run of 68 questions on the code of commit `0a7fe8c`, so with changes 1 and 2 but not 3. The model calls
went through Anthropic's batch service at half price: $2.85, or $5.62 at list price. "Before" is the run
at `3b2cadf` above. The corpus differs too: heading repair (below) and one document fewer.

| Measure | Before | After | `conflicts.yaml` |
| --- | --- | --- | --- |
| Answerable correct | 47 of 48 | 45 of 48 | 10 of 10 |
| Partial | 0 | 3 (f19, g07, g09) | 0 |
| Wrong | 1 (f19) | 0 | 0 |
| Unanswerable refused | 10 of 10 | 10 of 10 | none in the set |
| Fully supported | 47 of 48 | 45 of 48 (not f01, f07, f12) | 9 of 10 (not c08) |
| Input tokens per answer | 10,762 | 12,559 | 16,436 |
| Answer-call cost per question | 5.3 cents | 6.1 cents | 8.2 cents |

`conflicts.yaml` holds ten of the 32 and counts an answer as correct only when it reports both
statements. c01, c04 and c08 are from the half used to choose the setting, the other seven are not.
Without change 1, four of the ten were asked live before the run was stopped at its spending limit: two were
correct (c01, c05) and two partial (c02, c03).

The three partial answers:

- **f19** reports the exclusion and the Medical Group's coverage but leaves out one UC Davis sentence,
  that doctors giving emergency or medically necessary care in the hospital are covered.
- **g07** missed "report immediately". Change 3 fixes the cause. Asked again with it: correct and
  supported. The answer key now needs both halves of the rule.
- **g09** said yes, then reported that a second CMS manual words the rule more strictly. That is in the
  library ("before screening/stabilization", claims manual chapter 30, 40.4) and our reference did not
  mention it. The reference now does, and the same saved answer is then graded correct. The table keeps
  the first grade.

The four unsupported answers each state a detail that is in a passage the model was sent but did not
cite: two full names of departments (f01), a paragraph number (f07), a billing code (f12) and a phone
number (c08).

## Second reading

The judge grades against our reference, so what the reference leaves out can slip past it. Two other model
sessions (`claude-opus-5-6`) got each question, its answer and the 71 documents as text, but not the
references or the grades. All 68 were read once; each complaint below was then checked in the documents.

| | Judge | Second reading |
| --- | --- | --- |
| Right, 48 usual questions | 45 | 45 |
| Right, 10 on contradictions | 10 | 8 |
| Partly right | 3 (f19, g07, g09) | 4 (c02, f07, f12, n02) |
| Wrong | 0 | 1 (c07) |
| Refusals justified | 10 of 10 | 10 of 10 |

Same grade on 50 of the 58 answers. The five it marked down:

| | What is wrong | Was the passage sent? |
| --- | --- | --- |
| c07 | Says "the passage gives no phone number" for Toledo. The policy gives one. | No: 2 of that policy's 13 passages were |
| f12 | Says Item 22 may not be left blank (claims manual chapter 26, 10.6). 10.4 says to leave it blank. | No |
| n02 | Leaves out several messages CDC lists as essential for opioids, such as dose limits and the risk of addiction. | No |
| c02 | Covers charity care only. Both hospitals also offer discounts and payment plans without interest. | Yes |
| f07 | Turns "releases should be referred to" health information or legal into "if you are unsure". | Yes |

c07 is the one to fix next. The app cannot tell a policy it was sent whole from one it was sent in part, so
it reports what is missing from its passages as if that said something about the policy (ECS tech debt 332).

## Heading repair

Over 53 PDFs, the one dropped since included. Left and right pages of a journal carry different headers, so
neither was on half of all pages and both were read as headings; titles that wrap were cut at the first line;
lists of codes were read as empty sections; a second contents page hid the HR manual's real headings.

| | Before | Graded run | After the reviews below |
| --- | --- | --- | --- |
| Titles cut off at "of", "the" and the like | 61 | 2 | 2 |
| Headings whose words are in no passage | 191 | 75 | 0 |
| Source lines missing from the library, page headers and web pages included | 648 | 477 | 0 |
| Opioid guideline passages named after a page header | 425 of 433 | 0 | 0 |
| Sections found in the opioid guideline | page headers only | 1 | 20 |
| Sections found in the HR manual | 3 | 51 | 51 |

"Missing" means in no passage then and in one now. 1,729 of the 69,615 lines are still in none: 787
revision notes, 131 page numbers, 116 lines of contents pages, and 695 page headers that repeat with a new
number, menus, buttons and contents entries worded unlike their section.

Not fixed (ECS tech debt 321). The text is in the library in each case, but the section shown with it is
wrong or says little:

- In the billing manual, 35 of 158 passages stand under the row of a table that comes before them, such as
  "99 Other Place of Service".
- The HR manual's appendices share one title.
- About 260 passages have only a label for a section, such as "B. Definitions:". The document's title is
  always shown with it.
- For titles that are not found, see "Third review" to "Fifth review".

Some words also keep a stray space ("co- workers").

## Code review

Another model session read the changes since `main` and tried to break them, with the answering model
faked and no API calls. After the first fixes it did so again with files a small clinic might have. The third,
fourth and fifth review have sections of their own. The table holds the findings of the first two and those made
while fixing them. These are fixed, each with a test that failed first; what is not fixed is above and after the
table.

| Found | Now |
| --- | --- |
| The limits counted finished rows. When a row could not be written, 12 of 12 questions passed a limit of 2 and the model would have been paid for each. A question with a NUL character did this at will. | The row comes first, and the question is asked only if it was written. NUL gets a 422. |
| One silent database connection held up everyone, and `/healthz` with them. | Statements end after 10 seconds, connecting after 5, a stuck turn after 5. `/healthz` waits for nothing. |
| One person could use up everyone's day: 30 an hour reaches 200 in under seven hours. | 50 a day for each person instead. |
| Settings in `.env` never reached the container: first the limits, then `ANSWER_MODEL` and others. It ran on the defaults. | `compose.yaml` passes them all, and a test fails when one is missing. |
| When the model service hung, a question waited up to half an hour (three tries of ten minutes), and 40 of them stopped the page and the checks too. | A try ends after 60 seconds, and questions have threads of their own. |
| A schema update waited for every answer being written and held up all other searches meanwhile. | The search keeps no transaction open. |
| Questions asked without an API key used up people's limits. Failed ones were free without end, though a rewrite may have been paid for. With both limits reached, the shorter wait was given. | The first do not count, failed ones are free only as many times as the limit again, and the longer wait is given. |
| A rule taken for the rest of a title ("All clinic staff, volunteers and contractors") was in no passage. | A heading with nothing under it is text of the section around it. |
| Short rules after a numbered heading that comes back were dropped as contents entries: 12 of 24 in a made-up file with several policies. | Contents are only a run of three or more lines that all come again later. |
| A code list cut by a page break lost nine entries, and section 10.8.2 stood under "3 Consultation". | The entries are text, and a numbered section is never filed under a number that is not its parent. |
| `LOG_LEVEL=DEBUG` printed the question, through the SDK's own log lines. | The level applies to this project's code only. |
| A document was loaded again only when its words changed. `utmc-privacy-encounters` still had passages from before an earlier heading repair, without their sections (A) to (E), also in the graded run above. | The check covers the title, sections and pages too. |
| Steps that two procedures in a file share ("Tell the charge nurse") were taken for a contents list and dropped from the first. | Entries of a contents list come again with text in between, not side by side. |
| In a file with several policies, the title of the next one became the last words of the rule before it: "Keep reports for 30 years. VISITOR SIGN-IN". | A title in capitals right above section 1 names the sections below it. |
| In a file numbered as Word does, "3. Children" was text of section 2.2. | It is a section if some such title in the file is followed by its own "3.1". |
| An empty folder, which some systems leave where a drive was, counted as every policy deleted. | The run stops if none of the three folders is there. |
| A line on half of the pages was taken for a page header wherever it stood: the same step in two lists, table cells, a header block with the policy's number and date. `cms-rural-chart` lost 23% of its text this way. | Only lines at the edge of a page count, never a list step. Each is kept once. |
| Price lists, phone lists and opening hours with dotted lines were dropped as a table of contents. | A page is contents only if most of its dotted lines name a title that comes again and a page of the file. |
| On web pages only paragraphs, list items and table rows were read. Captions, small headings, warning boxes, questions that open on a click, plain `<div>` text and a second article were lost, and a page saved by an older Word lost signs such as ½ and °. | All text is read, in the encoding the file declares, except menus, scripts and buttons. |
| Scanned pages inside a PDF were skipped without a word. | The log names them. |
| PDFs that forbid copying or printing failed, with a message about a missing library. | They are read. One that needs a password to open is reported with what to do. |

Known and not fixed: if the database connection dies without a word at the moment an outcome is written, that
person gets no reply and the question counts (ECS tech debt 327).

Scans with recognised text, 2026-12-23: twelve policies of the library were turned into pictures at 200 dots an
inch and read back by Tesseract. 94 to 99.9% of the words are in the passages. Of 1,049 sentences 62% show the
same section as in the original, 33% another, mostly an earlier one, and 5% were read too differently to
compare. The page shown is the same for 93% of the rest. Tesseract misreads "II." as "Il." or writes the
letters in the margin apart from their titles. Real paper and other programs were not tried. Of the 52 PDFs in
the library, 38 were saved by Word.

The dotted contents pages turned out to be useful as well. They name sections that have no other mark, so
their titles are now headings, also in normal capitals. The opioid guideline has 20 sections instead of
one, and three Medicare billing booklets have 11 to 19 instead of one or two.

The library went from 4,070 to 4,126 passages, all five reviews included: about 3,380 unchanged, 380 with the
same text under another section or page, 360 new or cut differently. Seven answer keys (f12, g02, g03, g04,
g10, n02, n07) named an old section and now name the new one. n07 also accepts a second passage that says the
same. Saved searches, old library against new, same code:

| | 4,070 passages | 4,126 passages |
| --- | --- | --- |
| Usual questions, labelled passage sent | 116 of 117 | 116 of 117 |
| Both statements sent, all 64 conflict searches | 53 | 53 |
| Characters sent per question, usual | 30,888 | 30,857 |

For the 68 graded questions, the app as it is now (this library and change 3) sends the passages with the
answer for all 58 answerable ones, up from 57 in the graded run, in 32,018 characters a question instead of
30,983. For 14 questions more than 5% of the old text was gone after the first two reviews. Ten of them were
asked again with the same rewrites on 2026-12-23 (commit `7ccbcbf`, batch service, $0.40): c03, f05, f06, f07,
f12, f22, g02, n02, n07 and s05. All kept their grade, nine correct and one rightly refused. f07 is now fully
supported, f12 still is not. The other reviews came after that. They left the same text for 52 of
the 68 questions and changed more than a few lines for 14 (c03, c06, f02, f06, f10, f12, f21, f24, g02, g11,
g13, s05, s09, s10). These were not asked again, so no grade covers the app exactly as it is now.

Three of the ten had been marked down in the second reading. Held against those complaints, by the session
that built this: f07 now sends staff to health information or legal, as the policy does. n02 names the risk
of addiction but still not the dose limits. f12 still says to fill in Item 22 and not that 10.4 says to
leave it blank.

## Third review: files a small clinic might have

2026-12-23. Nearly every file in the library is one policy or one chapter of a manual, so it says little about
files with several short policies. The third review wrote a generator of such files: one to three policies in a
file, sections numbered "1", "1." or "1.0", with and without parts, dates, page headers and lists of steps.

| Of 24,000 random files, those with a rule | Before | Now |
| --- | --- | --- |
| in no passage | 0.4% | 0 |
| under another policy's name | 1.5% | 0 |
| under another section | 23.0% | 0 |
| any of these three | 24.1% | 0 |
| under a step of a list, "3. Sign the log" | 1.3% | 0.2% |

Half of the files were made after the last change. All are made up, and the rules were written with such files
in view, so this says that these forms are handled, not that a real file cannot go wrong.

| Found | Now |
| --- | --- |
| The last lines of pages were one footer if they differed only in numbers. "Kept for 30 years" and "Kept for 3 years" in two policies left only one of them. In a file with one medicine to a page, all but a few rows of the dose tables were in no passage. | Only lines within an inch of the edge of the printed page can be a header or footer, and a number in them may differ only if it counts the pages. |
| "2 Records" at the top of two of four pages was a page header, so its rules stood under the section before. | A line that looks like a numbered title must be on 80% of the pages. |
| The name of the clinic in a file of two or three pages was a title, and the rest of a procedure stood under it. | Two pages are enough to show a header. |
| In a file numbered as Word does, a second policy that starts with another section than the first was text of the first one's last section. | "1." under a title in capitals starts a policy, also with a date and an owner in between (then without its name, see below). |
| "3. Records" after a list of two steps was its third step. | What follows decides: text of its own, or the next step. |
| Steps that two procedures share were dropped from the first as a contents list if the second has remarks between them. | They stay if some come again side by side or a sentence stands next to them. |
| With sections "1.0" and "2.0" no rule showed the name of its policy, and "2.1" stood beside "2.0". | They count as 1 and 2. |
| A scanned page with a typed header counted as read. | It is reported, and a file of nothing else has failed. |
| When Claude could not be reached at all, a question waited six minutes. | It gives up after 33 seconds. |
| Phone numbers after dots on a contents page and contact links at the foot of a web page were dropped. | They are kept. |

Not fixed, for files with several policies only. The policy's name is missing above a rule if the title is not in
capitals ("Visitor sign-in"), has a number in it ("POLICY 101 - SPILLS"), or if the sections have no Arabic
numbers ("I. PURPOSE", "Purpose:"). The log names the file if two of its sections come again
(`several_policies_in_one_file`). A policy without numbered sections stands under the name of the one before. In
the library the HR manual is the only file the log names.

## Fourth review: printed PDFs

2026-12-23. The reviewer printed about 1,850 made-up files with Chrome, so for every rule it is known where it
belongs. Words alone do not tell "2. Procedure", a title, from "2. Put on gloves", a step. So a page is now read
with the place, the size and the font of its lines (`ingest/pdf_page.py`).

| Files in which every rule stands in its place | Before the third review (`8681780`) | Before the fourth (`99fa015`) | After it (`4664e3f`) |
| --- | --- | --- | --- |
| 800 random policies, one to a file | 375 | 400 | 795 |
| 1,252 files built to go wrong: several policies, scans, slides, tables, narrow margins | 755 | 843 | 1,101 |

The 800 were printed later, with the reviewer's program, and not used to write the rules. Their titles are bold
and have nine forms, such as "2. Scope", "2 SCOPE", "SCOPE" and "Scope:". If the reader is not told what is bold
or large, 94.0% of their 43,776 rules are in the right place instead of all but nine. That is about what to expect
of a file whose titles look like its text. Again all files are made up. On 24,000 text files as in the third
review, a quarter of them new, the result is the same as there.

Of the second row, 28 files have a rule that is lost or in a wrong place. In five nobody can read the letters. In
17 the word that tells the rule apart was misread by a scanner, cut in two by the printer or never printed. In the
other 123 files with a mistake, a rule is shown without its section or without the name of its policy.

Every file with a web page as its source, 1,830 of the 2,052, was printed again by the PDF writer of macOS, the
one behind "Save as PDF" in the print dialog of a Mac. All 800 random files have every rule in its place, up from
407 before this review, and 877 of the 1,030 special ones, up from 684. 37 of these do worse than when Chrome
prints them. In all 37 the page itself is different, for example with a watermark or a footer on one page only, or
with the name of a policy alone at the end of a page.

| Found | Now |
| --- | --- |
| Rows of a table ("1 Stethoscope", "1.0 First version") and steps with a note below were sections. After a list "a.", "b." the titles "3.", "4." were steps. | If three titles or more are bold or larger than the text, a numbered line that is not is a step or a row. The columns show what is the head and what a row of a table. |
| A sign in letters over an inch high with a picture was refused as a scan. A scan with a typed line in the middle was not reported. | A page is a scan if pictures cover 30% of it and it has fewer than 20 words, or if none of its letters can be read. The log names it. |
| An introduction between a policy's name and its section 1 stood under the policy before. With three lines of it or more, so did the whole policy if its titles were numbered "1.", "2.". A table head in capitals became a policy. | A date, an owner and an introduction may stand below the name. A title in capitals that comes twice, such as "PROCEDURE", is no name. |
| Header lines deeper than an inch, and watermarks, became text or sections. | A header goes on for two inches if its lines follow each other closely. Letters of 30 points or more on most pages are a watermark. |
| A long table without full stops was cut in the middle of a word or a dose. | It is cut between two words. |
| If the model service took a call and never answered, the rewrite gave up after 46 seconds. | It is tried twice, not three times, and gives up after 31. |

If the service cannot be reached at all, a question now gives up after 27 seconds. If it takes the call and stays
silent, that is still three and a half minutes: 31 seconds, then three tries of 60.

In the library 13 of the 71 documents changed, and it went from 4,163 to 4,126 passages, mainly because rows of
tables and steps are no longer sections. No line was lost.

Not fixed (ECS tech debt 321), most common first:

- (Titles such as "Purpose" are found since then by their look, in 288 of 300 files with no other kind of title.)
  These titles are not sections, bold or not: "Purpose", "Section 3 - Records", "Policy 3: Records", "3) Records"
  and those of slides ("When to wash"). Their text stands under the title before, or under the file's name. That is
  75 of the 123 files. In the others the policy's name is missing, see "Third review".
- In a file whose titles look like its text, the first row of the table above still holds.
- With margins under an inch, a line at the top or bottom of most pages is a header, even if it is a section title
  in capitals or the last row of a table. It is kept once.
- Some programs write a PDF whose letters nobody can read. Of five such files, four are refused. Of the last one the
  log names 10 of 16 pages, and the others are loaded as signs without meaning.

## Fifth review: other ways to write a policy

2026-12-24. The fourth review's files all look much alike. The fifth reviewer wrote a program for others: titles
"1.", "1", "1.0", "I.", capitals or "Scope:", in bold, large or underlined letters, with parts "1.", "2.1" or "A.",
bold labels, tables, contents lists, appendices, and titles somebody forgot to make bold. It found eight mistakes,
some of them new since the fourth review. All are fixed. The figures are for 1,398 such files, written after
the fixes and not used for them.

| | Before the fourth review's changes | After them (`4664e3f`) | Now |
| --- | --- | --- | --- |
| Rules shown with the right section and part | 48% | 66% | 72% |
| Files with a rule lost or under a wrong section | 781 | 438 | 264 |

Now 4% of the 44,461 rules are under a wrong section and none is lost. Most of the other 24% are shown with the
main section but not its part, or without a section. Eleven files are read worse than at `4664e3f`, one
of them because its bold parts "1.", "2." look just like the bold titles "1.", "2." above them.

What helps is the numbering. Over 2,798 files, with titles "1." that are bold or large and parts numbered "1.1",
95 to 97% of the rules have the right section and 1% a wrong one. With parts "1." or "A." only 30 to 55% are
shown with their part. README "Your own documents" says so.

| Found | Now |
| --- | --- |
| A clinic's name that ends in a full stop ("Associates, P.A."), or an introduction with a bold line after it, made steps of the bold titles "1.", "2.". | They are titles. |
| "Supplies:" or "NOTE:" ended the section it stands in. | It does not, and "2.2" after it belongs to section 2. |
| One title left plain was tolerated, two in a row were not, nor a file in which all are plain. | Both are. |
| "RECORDS" after "5. Gloves" was text of section 5. | It is a title if the numbers end there. |
| In a file with several policies whose names are plain capitals, only the first had its sections. | All have. |
| A title right below a table was a row of it. | It is a title if it is bolder than the row or goes on from the number above the table. |
| A bold list of the sections without dotted lines was taken for the sections. | It is a list. |
| A page with only a small picture was missing from the log. One damaged picture made the whole file fail. | The log names the page. The text is read. |

The fixes had mistakes of their own, found by the library, by a second reading and by new files, and fixed too.
Of 12,000 PDFs damaged at random, none is refused that was read before. All printed files of the fourth review
that were right still are, 13 more with them: 1,900 of 2,052 from Chrome and 1,686 of 1,830 from a Mac. No passage
of the library changed.

Another session then checked only these fixes, with handbooks, contracts, minutes, job descriptions, lists of
questions and other forms. It found two likely mistakes, both fixed: a bold row ended its table, and three
numbered parts inside one section were taken for the sections of the file. It counts strictly: 2,533 of its 8,000
files have a rule that is not under its own title or the one above, down from 2,777 before the fixes. In 31 the
older version was better.

Not fixed (ECS tech debt 321):

- Labels in files whose titles are capitals or "I.", bold parts "1." below bold titles "1.", a first title above
  numbered parts, and titles whose number stands in a column of its own.
- A plain title in capitals, such as "COMPLAINTS", after three or four bold numbered ones is text of the last one.
- "WARNING:" in bold in the last section takes the rules after it. The citation then names that line.
- If only some steps of two lists are bold, the numbered titles after them can become text.
- A numbered title with a bar in it, "1.0 PURPOSE | OBJETIVO", is taken for a row of a table.

## Smaller changes

- **An organisation's own documents** can be loaded from a folder: README "Your own documents".
- **Question limits**, 50 a day for one person and 200 for everyone: README "Cost and limits".
- **`uci-dress-code` is dropped** (tech debt 324). Its publisher took it down, so nobody could check an
  answer at its source.
- **Commands log to stderr** (tech debt 326), so `make ask ARGS=--json` can be parsed.
- **Request bodies are capped at 16 KB** and an unknown error is logged by its class and place only, since
  an error's own text can quote the question (tech debt 327).

## Titles known by their look, and policies sent in part: measured

2026-12-24. Two changes were waiting for a graded run: a policy of which only some passages are sent is marked
"(excerpts)" for the model, and titles such as "Purpose" are found by their look. The 68 questions were asked again with
both ($2.90, the same rewrites). The earlier run is that of 2026-12-22, before the library was repaired, so the
difference does not come from these two changes alone. It is one run of each.

| | 2026-12-22 | with both |
| --- | --- | --- |
| 48 questions with an answer | 45 correct, 3 partly | 48 correct |
| 10 questions without one | 10 refused | 10 refused |
| 10 questions about contradictions | 10 correct | 9 correct, 1 partly |
| every claim stands in the cited passages | 54 of 58 | 50 of 58 |

The answer that said a policy gives no phone number (c07) now names the policy to open. It leaves out a second contact
and is the one graded partly. The price: five more answers have a detail that the passages they cite do not give. All five
details stand in the library. Answers are 10% longer, and about 14 of them name a policy to open; before, it was one.

An independent review of the title change then found files that it read worse than before. All of these are fixed, each
with a test: a header on every page counted as a title, "1. Purpose" was missed below a bold header or after a bold
"Contents", and three bold warnings replaced plain titles such as "PURPOSE". The library reads the same after these
fixes as in the graded run. Of 2,000 random files, 578 have a rule that is lost or under a wrong title. Before the title
change there were 649.

Known limits: in a file with no other kind of title, a bold key word or name ("Do not freeze", "Dana Lee, RN") becomes a
section. The same title in two sizes on one page is taken for text. In a file with larger names above plain titles such as
"1 Purpose", only the names are sections.
