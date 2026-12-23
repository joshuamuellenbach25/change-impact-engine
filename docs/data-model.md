# Data model

## Names

- A record's canonical name is `source:native id`, such as `engineering:BRACKET-001`. The native id is
  kept as the source writes it. The same native id in two sources is two records.
- A revision is named by its record and its revision name. Its properties never change.
- A link goes from a dependent record to a `target_ref`, which is a canonical name or a foreign code.
  A foreign code resolves only through an identity mapping.

## Events

All facts arrive as events in transactions, listed in `docs/rules.md`. Nothing edits them. Triggers
in the database refuse updates and deletes. A correction is a new event.

Every event has two dates:

| Date | Question it answers |
| --- | --- |
| effective | From when is this true? |
| known | Since when do we know it? |

`impact explain ASSEMBLY-A --as-of 2026-01-20 --known 2026-01-20` leaves out everything learned later.
Access is the exception: the label in force today always applies, also to questions about the past.

## Links

| Field | Meaning |
| --- | --- |
| policy | FOLLOW uses the latest approved revision, PINNED uses exactly one |
| basis revision | The upstream revision this record was last checked against |
| fields | The properties this record relies on. Empty means unknown, which can only lead to a review |
| strength | STRICT can prove a record outdated, REVIEW asks a person, INFO never matters |
| requires authority | The target must be the controlling document |

## Identity

A mapping is CONFIRMED, CANDIDATE, REJECTED, CONFLICTING or UNRESOLVED. Only CONFIRMED leads to a record.
Similar names give suggestions for a person. A decision needs a reason, becomes an event and starts a
recomputation like any other change. `identity_decisions` keeps every past decision.

## Tables

| Table | Content |
| --- | --- |
| `transactions`, `events` | The full history, append-only |
| `identity_decisions` | Each mapping decision in order |
| `decisions` | The saved answers for one viewer. They can always be rebuilt from the events |
| `meta` | Rule version, viewer and the last event the saved answers include |

On opening, the engine rebuilds the answers and compares. Stale or foreign saved answers are replaced.

## Adapters

| Source | Revision history | Authority | Access labels |
| --- | --- | --- | --- |
| engineering | yes | no | no |
| manufacturing | yes | no | no |
| registry | no, only the newest version | yes | yes |

`get_revisions` on a source without history raises `NotSupported` instead of guessing.
