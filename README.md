# Cross-Ontology Change Impact Engine

A part changes from revision A to revision B. Which drawings, work instructions, inspections and
release approvals no longer hold, and why? This project answers that across three separate
sources, and compares six ways to keep the answer up to date after every change.

Everything here runs offline. The demo and the main study use synthetic data. A later study reads one
public code history.

![The bracket example in the local page](docs/screenshots/2-release-explained.png)

## Try it

The engine needs Python 3.11 or newer and no packages.

```
pip install -e .
impact demo
impact BRACKET-001 A B --show-paths
impact serve
```

Without a network the install step cannot fetch its build tool. Run it from the folder instead:
`PYTHONPATH=src python -m impact.cli demo`.

`impact serve` opens a page at http://127.0.0.1:8765 for this computer only.

The demo has a bracket whose hole spacing goes from 40 mm to 45 mm. Assembly A follows the latest
approved bracket and becomes OUTDATED. Assembly B is pinned to revision A and stays STILL VALID,
until revision A is retired.

## The answers

| Status | Meaning |
| --- | --- |
| OUTDATED | A specific rule proves that the record no longer fits |
| NEEDS REVIEW | Evidence is missing, uncertain or in conflict |
| STILL VALID | The declared evidence was checked and holds |

A connection alone never makes a record outdated. Each answer has a rule, the values before and
after, an evidence path and a next action. The exact rules are in [docs/rules.md](docs/rules.md).

## Six strategies, one answer

| ID | Strategy | How it works |
| --- | --- | --- |
| A | Full recomputation | Rebuild every decision from the facts |
| B | Always incremental | Follow reverse dependencies from the change |
| C | Fixed threshold | Choose A or B once, from direct fan-out |
| D | Bounded exploration | Do a small part of B, estimate the rest, decide once |
| E | Adaptive switching | Run B in batches and switch to A at most once when finishing looks dearer |
| F | Learned cost prediction | Predict the time of A and of B with trained regressors, pick one |

The strategy changes only the time, never the answer.

### What the study found

- Always incremental (B) was the fastest overall. Full recomputation (A) overtook it only on the
  smallest graphs, and only when most of the records were affected.
- None of the planners (C to F) beat B overall. Each one paid for its decisions and had little to win.
- Adaptive switching (E) dropped its work and rebuilt in some runs. That was rarely the faster choice.
- Every strategy gave the same answers as full recomputation.

### A seventh strategy, added later

G, the evidence ledger, patches the saved reasons of a record instead of judging it again. On 600 real
commits of a public code base its time averaged 0.251 of B's (geometric mean ratio), 3.98 times the speed. On the synthetic
graphs its time matched B's within the 95 percent interval. Method and numbers: [docs/evidence-ledger.md](docs/evidence-ledger.md).

The numbers, with intervals and all losses, are in [docs/results.md](docs/results.md).

## Commands

| Task | Command |
| --- | --- |
| Install with test tools | `pip install --require-hashes -r requirements.lock` then `pip install -e . --no-deps` |
| Tests | `python -m pytest -q` |
| Every local check | `python scripts/verify_all.py` |
| Check the page in a real browser (needs Playwright) | `python scripts/check_page.py` |
| Small study with report on this computer | `python -m impact.cli benchmark --run runs/smoke` |
| Full study on the benchmark host | `python scripts/verify_all.py --profile t40-full --host-proof FILE --run-dir FOLDER` |
| Check a returned bundle only | `python benchmarks/verify_bundle.py FOLDER --profile t40-full --host-proof FILE` |
| Rebuild the report and charts | `python benchmarks/analyze.py FOLDER` |

`impact --help` lists the other commands: `analyze`, `history`, `explain`, `graph`, `matches`,
`benchmark`, `verify` and `mcp`.

## Where to read next

- New to this: [docs/beginner-guide.md](docs/beginner-guide.md)
- How it fits together: [docs/architecture.md](docs/architecture.md)
- The algorithms: [docs/algorithm.md](docs/algorithm.md)
- The data: [docs/data-model.md](docs/data-model.md)
- How it was measured: [docs/benchmark-methodology.md](docs/benchmark-methodology.md)
- Scope and design choices: [docs/scope.md](docs/scope.md)
- Questions and answers: [docs/faq.md](docs/faq.md)

