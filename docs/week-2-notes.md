# Week 2 notes

## Retrieval bake-off

Run 2026-12-19 at commit `1c2506f`, one run per question set, against the week-1 corpus
(30 documents, 2,182 chunks). Command: `make eval-retrieval`, then
`make eval-retrieval SET=evals/seen.yaml`. `k = 8`, `CANDIDATES = 50`.

Rewriting model: `claude-opus-5-5` (`REWRITE_MODEL`), effort `low`. One API call per
answerable question: 20 for the fresh set and 8 for the seen set, all answered `200 OK`.
Every mode searched with the same rewrite. Token usage and dollar cost of the rewrite calls
were not captured in this run.

How to read the tables: a number is the position of the first passage from the labelled
section, and `-` means none of the 8 passages came from it. `chunks` is how many stored chunks
carry the question's label; a label on a wide section (f04 has 28) is easier to hit than a
label on one chunk. `median s` is the time for one retrieval and leaves out the rewrite call,
which was made beforehand and timed on its own.

### Fresh questions (these decide)

```
set: evals/fresh.yaml   k: 8
mode                      hit@3  hit@8   of  median s
vector                       11     15   20     0.012
hybrid                       11     13   20     0.026
hybrid+rerank                12     15   20     0.413
vector+rewrite               15     17   20     0.021
hybrid+rewrite               13     15   20     0.161
hybrid+rewrite+rerank        12     16   20     0.561

question   chunks  vector                  hybrid                  hybrid+rerank           vector+rewrite          hybrid+rewrite          hybrid+rewrite+rerank
f01             2  3                       2                       2                       2                       2                       2
f02             1  7                       5                       4                       1                       1                       4
f03             8  1                       1                       1                       1                       1                       1
f04            28  4                       2                       1                       3                       2                       1
f05             2  1                       2                       1                       1                       1                       1
f06             6  5                       -                       6                       5                       -                       6
f07            21  1                       3                       1                       1                       1                       1
f08             1  -                       -                       -                       -                       -                       -
f09             1  1                       -                       4                       1                       -                       4
f10             1  1                       1                       1                       1                       1                       1
f11             1  -                       -                       -                       -                       -                       -
f12             5  1                       1                       1                       1                       1                       1
f13             7  -                       -                       -                       8                       4                       8
f14             9  1                       1                       2                       2                       1                       2
f15             1  2                       8                       2                       2                       1                       2
f16            16  5                       1                       1                       1                       1                       1
f17             2  1                       1                       1                       1                       1                       1
f18             2  -                       -                       -                       3                       8                       -
f19             3  -                       -                       -                       -                       -                       -
f20             1  3                       2                       2                       2                       2                       2

median rewrite time 2.097s (mode times above exclude it)
```

### Seen questions (reported, not used to decide)

```
set: evals/seen.yaml   k: 8
mode                      hit@3  hit@8   of  median s
vector                        4      5    8     0.013
hybrid                        5      5    8     0.017
hybrid+rerank                 5      5    8     0.384
vector+rewrite                5      6    8     0.021
hybrid+rewrite                6      7    8     0.124
hybrid+rewrite+rerank         6      6    8     0.461

question   chunks  vector                  hybrid                  hybrid+rerank           vector+rewrite          hybrid+rewrite          hybrid+rewrite+rerank
s01             2  -                       -                       -                       -                       4                       1
s02             6  1                       1                       1                       1                       1                       1
s03             7  1                       2                       1                       1                       1                       1
s04             1  1                       1                       1                       1                       1                       1
s05             2  1                       2                       1                       1                       1                       1
s06             1  -                       -                       -                       -                       -                       -
s07             8  4                       1                       1                       1                       1                       1
s08             2  -                       -                       -                       5                       1                       -

median rewrite time 2.226s (mode times above exclude it)
```

### The decision

The rule was fixed in the week-2 plan before any run. Applied to the fresh table:

1. Only the fresh set decides.
2. No mode with `rerank` is dropped: their median times are 0.413 s and 0.561 s, under the
   3 second limit.
3. The best hit@8 is 17 of 20 (`vector+rewrite`). Modes within one question of it are tied:
   `vector+rewrite` (17) and `hybrid+rewrite+rerank` (16). The other four score 15, 13, 15 and 15.
4. Of the tied modes, `vector+rewrite` comes first in the simplest-first order.
5. The target was hit@8 of at least 16 of 20. `vector+rewrite` scores 17, so it is met.

**Chosen mode: `vector+rewrite`.** It is now the `retrieval_mode` default in
`src/policyqa/config.py` and `.env.example`.

What the numbers do and do not show:

- Rewriting is what moved the score. Plain `vector` found 15 of 20 and `vector+rewrite` 17;
  the two gained questions are f13 (position 8) and f18 (position 3). hit@3 went from 11 to 15.
- Keyword search did not help on this corpus. `hybrid` scored 13, below plain `vector` (15),
  and lost f06 and f09, which vector search had found.
- Re-ranking did not beat `vector+rewrite` on either hit@3 or hit@8.
- On the seen set `vector+rewrite` found 6 of 8 and `hybrid+rewrite` 7 of 8. The seen set does
  not decide, and it has 8 questions.
- This is one run. The rewrite text can differ between runs, so a repeat may move a question
  or two. The margin over plain `vector` is two questions of 20.
- A user of `vector+rewrite` waits for the rewrite call before retrieval starts: the median
  was 2.097 s on the fresh set and 2.226 s on the seen set. That is one extra model call per
  question, on top of the answer call that Task 5 adds.

Questions no mode found (fresh): f08, f11 and f19. Seen: s06. `vector+rewrite` also missed
f08, f11, f19 on the fresh set and s01, s06 on the seen set. Each of f08 and f11 has a
one-chunk label. Whether these are retrieval misses, chunking problems or wrong labels has not
been looked at; no question or label was edited after the run, and any label that proves wrong
is fixed in week 3.

Not changed this week, by the rule: the six modes, `CANDIDATES`, the fusion constant and `k`.

### The rewrite produced for each question

Fresh set:

- `f01`: limited English proficiency LEP preferred language language access plan language assistance services qualified interpreter meaningful access Title VI Civil Rights Act Section 1557 Affordable Care Act nondiscrimination patient registration intake demographic data collection self-identified language needs notice of availability of language assistance taglines national origin discrimination CLAS standards culturally and linguistically appropriate services
- `f02`: Chronic Care Management CCM rural health clinic RHC Federally Qualified Health Center FQHC initiating visit face-to-face visit within one year established patient two or more chronic conditions comprehensive care plan beneficiary consent G0511 non-face-to-face care management services general supervision clinical staff incident to Medicare Benefit Policy Manual chapter 13 eligibility requirements billing
- `f03`: extraordinary collection actions ECA lien on principal residence wage garnishment civil action legal process Section 501(r) reasonable efforts financial assistance policy FAP eligibility determination 120-day notification period 240-day application period billing and collections policy charity care uninsured self-pay bad debt Medicare bad debt reasonable collection effort debt collection agency referral credit reporting presumptive eligibility amounts generally billed AGB
- `f04`: facemask surgical mask spinal injection procedures epidural intrathecal lumbar puncture myelogram neuraxial anesthesia safe injection practices standard precautions aseptic technique bacterial meningitis oropharyngeal flora droplet transmission catheter insertion CDC infection control guidance personal protective equipment
- `f05`: Rural Health Clinic RHC conditions for certification 42 CFR 491 agreements or arrangements with one or more providers inpatient hospital care written transfer agreement referral admission patient transfer State Operations Manual Appendix G provision of services continuity of care hospital affiliation documentation of arrangements
- `f06`: Medicare Part B influenza virus vaccine administration preventive vaccine coverage roster billing mass immunizer HCPCS G0008 vaccine product code coinsurance deductible waived no cost sharing Federally Qualified Health Center FQHC Rural Health Clinic RHC influenza pneumococcal vaccine cost report reimbursement not billable visit encounter stand-alone vaccine administration Medicare Claims Processing Manual Chapter 18 preventive services Medicare Benefit Policy Manual Chapter 13
- `f07`: 42 CFR Part 2 substance use disorder patient records confidentiality notice prohibition on redisclosure statement written consent disclosure to treating provider federally assisted program Part 2 program redisclosure notice requirement
- `f08`: Advance Beneficiary Notice of Noncoverage ABN CMS-R-131 Form limitation on liability financial liability protections beneficiary liability valid ABN delivery requirements GA modifier GZ modifier claim denial not reasonable and necessary refund requirements Medicare Claims Processing Manual Chapter 30 Section 1879 Social Security Act provider liability waiver of liability
- `f09`: hand hygiene indications opportunities moments for hand hygiene WHO five moments before patient contact after patient contact before aseptic task clean procedure after body fluid exposure risk after contact with patient surroundings environment alcohol-based hand rub handwashing soap and water hand antisepsis glove removal CDC guideline for hand hygiene in health-care settings standard precautions infection prevention and control
- `f10`: incident to billing direct supervision home health services auxiliary personnel physician services Medicare Benefit Policy Manual homebound patient injection administration supervision requirements place of service skilled nursing visit general supervision
- `f11`: HIPAA disclosure health plan payment health care operations fraud and abuse detection minimum necessary Medicare Advantage organization MAO program integrity audit request medical records request covered entity permitted disclosure 45 CFR 164.506 164.512(d) health oversight agency verification of identity authority provider participation agreement contractual obligation
- `f12`: place of service POS code clinical diagnostic laboratory test independent laboratory purchased diagnostic test purchased services reference laboratory referring laboratory billing physician supplier anti-markup CMS-1500 claim POS 81 independent laboratory POS 11 office Medicare Claims Processing Manual Chapter 26 Chapter 16 laboratory services Chapter 12 physician services where the service was furnished specimen collection
- `f13`: accounting of disclosures HIPAA 45 CFR 164.528 protected health information exceptions treatment payment health care operations TPO disclosures individual right to request accounting covered entity business associate
- `f14`: hand hygiene personal protective equipment PPE selection donning doffing training frequency annual competency validation healthcare personnel infection prevention education upon hire periodically CDC standard precautions OSHA bloodborne pathogens training requirements recordkeeping
- `f15`: informed refusal patient right to refuse treatment against medical advice AMA documentation refusal of treatment form termination of physician-patient relationship patient abandonment discharge from practice written notice continuity of care noncompliance patient rights decision-making capacity patient autonomy
- `f16`: Medicare overpayment report and return 60-day rule identified overpayment reasonable diligence credible information quantified 42 CFR 401.305 section 1128J(d) Affordable Care Act six-year lookback period voluntary refund claim adjustment Medicare Administrative Contractor extended repayment schedule False Claims Act reverse false claim deadline
- `f17`: standard precautions personal protective equipment PPE gloves gown fluid-resistant gown impervious gown face protection mask eye protection goggles face shield anticipated contact blood body fluids secretions excretions other potentially infectious materials OPIM splashes sprays non-intact skin mucous membranes occupational exposure OSHA Bloodborne Pathogens Standard 29 CFR 1910.1030 engineering and work practice controls donning doffing hand hygiene contaminated clothing healthcare personnel CDC isolation precautions guideline
- `f18`: business associate breach notification unsecured protected health information theft lost device covered entity notification to individuals HHS Secretary notification discovery of breach 60 days breach notification rule 45 CFR 164.410 business associate agreement encryption safe harbor risk assessment media notification
- `f19`: financial assistance policy FAP charity care eligibility 501(r) hospital facility provider list emergency medically necessary care covered not covered providers independent physician professional fees substantially-related entity uncompensated care discount amounts generally billed AGB plain language summary
- `f20`: Clostridioides difficile CDI hand hygiene handwashing soap and water alcohol-based hand rub ABHR spore-forming organisms bacterial spores contact precautions enteric precautions transmission-based precautions infection prevention and control CDC Guideline for Hand Hygiene in Health-Care Settings environmental cleaning sporicidal disinfectant gloves and gowns

Seen set:

- `s01`: breach notification individual notice protected health information impermissible disclosure unsecured PHI without unreasonable delay 60 calendar days discovery of breach HIPAA Breach Notification Rule 45 CFR 164.404 risk assessment low probability of compromise electronic transmission misdirected email
- `s02`: patient visitation rights visitation policy support person designated visitor overnight visitor after-hours visitation visiting hours restrictions clinically necessary or reasonable restriction Conditions of Participation 42 CFR 482.13(h) patient rights family presence policy caregiver accommodation infection control visitor screening isolation precautions visitor limitations patient representative notification of visitation rights non-discrimination visitation denial justification
- `s03`: dress code policy professional appearance standards personal appearance body art tattoos visible tattoos covered offensive tattoos uniform requirements employee grooming standards infection control attire nursing staff workplace attire human resources policy
- `s04`: presumptive eligibility financial assistance policy charity care FAP application 501(r) hospital uninsured patients income documentation eligibility determination without application third-party data screening extraordinary collection actions reasonable efforts notification
- `s05`: Rural Health Clinic RHC all-inclusive rate AIR multiple visits same day same-day encounters billable visit definition face-to-face encounter subsequent illness or injury exception modifier 59 Medicare Benefit Policy Manual Chapter 13 one visit per day per beneficiary mental health visit same day FQHC prospective payment system claims processing UB-04 type of bill 71X revenue code 052X
- `s06`: transmission-based precautions isolation precautions ambulatory care setting outpatient patient placement communicable disease infectious agent contact precautions droplet precautions airborne precautions airborne infection isolation room AIIR standard precautions respiratory hygiene cough etiquette source control triage screening separation of symptomatic patients waiting area spatial separation facemask CDC Guideline for Isolation Precautions infection prevention and control
- `s07`: limited English proficiency LEP language assistance services qualified interpreter qualified medical interpreter family member as interpreter minor child interpreter accompanying adult Section 1557 Title VI Civil Rights Act national origin discrimination meaningful access effective communication patient consent interpreter competency confidentiality
- `s08`: business associate agreement BAA HIPAA business associate contract requirements protected health information PHI disclosure covered entity satisfactory assurances 45 CFR 164.502(e) 164.504(e) permitted uses and disclosures billing services safeguards
