# Protected health information: design note

For a clinic's IT or compliance lead. The clinic's counsel and compliance lead decide what is allowed; this note only describes the system.

## What this proof of concept holds

It answers questions from public policy documents and, once a clinic adds them, the clinic's own policy files. It holds no protected health information (PHI) by design, and the chat page tells staff: "Ask about policies only. Do not type patient names, dates of birth, record numbers or other patient details." That warning is the only control against PHI entering; nothing checks what is typed.

## Where PHI could enter, and where it would go

Entry points: a staff member types patient details into a question, or somebody puts a file that names a patient into the clinic's documents folder. An answer can then repeat them. Nothing checks either.

A question, once typed, would be:

- sent to the model provider's API, together with the retrieved policy passages, from the clinic's own files too (and to the question-rewrite step);
- stored in the audit table with the answer text, kept until pruned;
- present in any database backup or copy of the database volume.

Service logs do not carry question or answer text (tests enforce this), so they are not a path today.

## Before staff use it with live questions

1. A signed business associate agreement (BAA) with every vendor that would receive PHI: the model provider, hosting, backups. Confirm each in writing.
2. Encryption at rest and in transit.
3. Access to the audit table limited, and that access itself logged.
4. A retention period set by the clinic's policy.
5. A PHI screen on questions before they leave the clinic's network. An option to evaluate; not built.
6. Sign-in through the clinic's identity provider, not shared tokens.
7. A breach-notification path: who is told, how fast, and who decides.

## Where this repository stands today

| Checklist item | Today |
|---|---|
| BAA with each vendor | This repository records no BAA and assumes none. Questions and retrieved passages go to the Anthropic API. |
| Encryption at rest and in transit | No encryption at rest is configured. The service and database ports are published on 127.0.0.1 only; this repository configures no TLS of its own. The database uses a fixed development password and is not hardened. |
| Audit table access | Anyone with database access can read question and answer text. This repository does not log reads. |
| Retention | `AUDIT_RETENTION_DAYS`, default 90, applied only when someone runs `make audit-prune`. Nothing prunes on its own. |
| PHI screen | None. The page warning is the only control. |
| Sign-in | Bearer tokens, one per user, three roles that limit which documents are used. Only sha256 hashes are stored. A missing or wrong token gets 401 before retrieval. Not tied to an identity provider. |
| Breach notification | None. This repository has no process or alerting for it. |

A question from a signed-in user that passes the length check and the question limits leaves an audit row (a 401, 413, 422 or 429 leaves none). The row is written before the question goes to the model provider: if that fails the question is not sent, and if the outcome cannot be added the answer is withheld.

## Questions to put to each vendor in writing

- Will you sign a BAA covering this use? Which products and endpoints does it cover?
- How long are inputs and outputs retained, and can retention be set to zero?
- Are inputs used for training or review by staff?
- What certifications and audit reports can you provide, and for which dates?
- What are your breach-notification terms and timelines?

Do not rely on a vendor's public pages or this note for these answers.
