# Strategy G: evidence ledger

Added on 2026-12-22, after the six-strategy study was designed. It is separate from that study: A to F, their code
fingerprint and their published numbers are unchanged. Code: `src/impact/extension/ledger.py`.

## The idea

B evaluates a touched record from nothing. G patches the answer that is already saved.

1. **Reasons are the ledger.** Each saved reason names its link and field, and that says which affected fields it
   supports. G removes the lines of the touched links, writes their new lines and takes the maximum over the rest.
2. **Circles settle over ledgers.** Lines that arrived from inside the circle are dropped. Then only affected fields
   travel around it until nothing grows. The rules are not checked again for untouched links.
3. **Order repair uses net arrows.** Revising a record renews its links, and most point where the old ones did. Only
   pairs of records that appear or vanish cost a repair.

A record is judged in full when its own facts changed or its evidence is restricted.

## Why the answer stays the same

Outside circles, the affected fields are the maximum over the reasons, and an untouched link keeps its reasons. In a
circle, the affected fields only grow, from the same start as in B, so both reach the same least fixed point.
The tests compare G with A after every edit of 150 random series, and with the independent solver at the end of each.

## Measured on a real public history

Data: the Dart files of the open-source Flutter repository, from a local clone. A record is a file, a link is an
import, export or part line, and a change is one commit. At the start: 6,202 files, 24,175 links, 975 files in
circles, 279 in the largest circle.

G was developed on the newest 12 commits. The numbers come from the 600 commits that lie before the newest 100, fixed
before they were timed: 41ff0598fe to 94b22e4349. Measured code: `src/impact/extension/ledger.py` in this repository.

| Compared | Time ratio, geometric mean (95 percent interval) | Ratio of summed time | Commits |
| --- | ---: | ---: | ---: |
| G against B | 0.251 (0.213 to 0.294) | 0.090 | 600 |
| N against B | 0.427 (0.379 to 0.474) | 0.175 | 600 |
| G against N | 0.589 (0.554 to 0.623) | 0.517 | 600 |

N is B with only the third idea, so it is the strongest fair opponent here.

- Median time for one commit: B 5.95 ms, N 5.11 ms, G 3.94 ms. 95th percentile: B 816.3 ms, N 112.1 ms, G 51.6 ms.
- G was faster than B on 458 of 600 commits. On the other 142 it was not.
- Wrong answers: 0 of 600 commits. A agreed on the 24 commits where it also ran. The independent solver agreed with
  G's complete state at six points of the same history.
- On those 24 commits A was faster than B on 11 and faster than G on 1.

## Measured on the synthetic graphs of the main study

At 10,000 records G matches B: both intervals include 1.

| Workload | G against B | Edits |
| --- | ---: | ---: |
| Planned impact shares | 0.987 (0.948 to 1.025) | 126 |
| Mixed edits | 0.947 (0.888 to 1.012) | 168 |

The cause: the real history has large circles and renews links on most commits. The synthetic graphs
have small circles and never renew links.

## Scope

- Timed on one Windows laptop in daily use, not on the benchmark server. One repository, one language.
- The public surface of a file is a text rule, not a compiler. It decides which commits count as a change.
- Imports of outside packages and of the Dart SDK are left out.
- A file counts as checked again only when it is edited itself.
- The parts are known. Stored provenance as maintenance state appears in Green and others, "Update Exchange with
  Mappings and Provenance" (VLDB 2007), and keeping an order under edits is an old field. A short search did not find
  this combination for graded, explained impact decisions.

## Repeat it

```
python studies/ledger_study.py PATH_TO_FLUTTER_CLONE --commits 600 --skip 100 --output runs/flutter-eval.json
python studies/oracle_check.py PATH_TO_FLUTTER_CLONE
python studies/synthetic_study.py
```

The window counts back from the clone's checked-out commit, 924134a44c. The scripts only read the clone.
