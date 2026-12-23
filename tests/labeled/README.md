# Labeled cases

These are the fixed expected answers for the change impact engine.

## How the labels were made

Every expected answer was worked out from `docs/rules.md` alone and checked a second time,
without reading or running the engine or the oracle. The only script used expanded shorthand
into JSON and checked shape, names and references. If a case disagrees with the engine,
settle it from the rules text, not from the engine output.
All names and values are synthetic.

## Files

- `cases_dev.json`: 80 cases for use during development.
- `cases_holdout.json`: 30 cases with different structures, for the final check.

## Format

| key | meaning |
| --- | --- |
| `id`, `title`, `category`, `why` | name of the case and the reasoning behind the label |
| `viewer` | access labels the viewer holds |
| `base`, `change` | transactions applied first, then the one transaction under test |
| `view` | null for the current view, or `effective` and `known` dates |
| `expected` | every eligible record after base and change: `status`, `revision`, `reasons` |
| `expected_absent` | records that must not get a decision |
| `evidence_path` | one valid path from the changed record to an impacted record, or empty |

Each reason is `[rule, link, field, upstream]`. The list is a set, so order does not matter.
Events leave out fields that hold their default value.

An empty `evidence_path` means the case makes no claim about a path. It is empty when nothing
is impacted, and for most changes to links, mappings and cycles. Some cases have other valid
paths as well.

## Readings of the rules

- `NO_APPROVED_REVISION` has reason field `*`. See CORRECTIONS.md.
- `CYCLE_UNSUPPORTED` puts `*` in the affected map, so it also flows between cycle members.
- A link can carry a `basis_revision` for a target that does not exist yet.

## Counts

| category | dev | holdout |
| --- | --- | --- |
| field_change | 4 | 1 |
| field_filter | 2 | 1 |
| unknown_fields | 2 | 1 |
| strength | 4 | 1 |
| pinned | 7 | 2 |
| missing_evidence | 5 | 1 |
| approval_state | 5 | 2 |
| dependent_reissue | 3 | 1 |
| link_change | 3 | 1 |
| diamond | 3 | 2 |
| deep_chain | 3 | 2 |
| cycle | 6 | 3 |
| identity | 6 | 2 |
| late_record | 2 | 1 |
| authority | 3 | 1 |
| access | 3 | 2 |
| time | 5 | 2 |
| historical_view | 4 | 1 |
| no_op | 3 | 1 |
| multi_edit | 3 | 1 |
| unknown_star_flow | 4 | 1 |
| total | 80 | 30 |
