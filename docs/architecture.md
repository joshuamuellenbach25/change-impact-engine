# Architecture

```
 engineering.json   manufacturing.json   registry.json        three synthetic sources
        |                   |                  |
        +------ adapters/ (read only) ---------+              one common shape
                            |
                     append-only events                       database.py (SQLite)
                            |
                          facts.py                            current facts, two-way indexes
                            |
          structure.py  +  groups.py  +  rules.py             order, circles, meaning
                            |
        algorithms/  A  B  C  D  E  F   <-- optimizer/        same rules, different work
                            |
                         engine.py                            commit all of it or none of it
                            |
            service.py  ->  cli.py   web/   mcp_server.py     one set of answers, three doors
```

## Parts

| File | Job |
| --- | --- |
| `adapters/` | Translate each source into records, revisions and links. They only read, and capability flags say what a source cannot answer |
| `facts.py` | Apply events to the current facts. Keeps links by dependent and by target, so a change finds its dependents without a scan. A journal can undo everything |
| `rules.py` | Decide one record from its links. The only place with business meaning |
| `structure.py` | Keep an order in which every cause comes before its dependents, and find circles |
| `groups.py` | Settle one circle of records |
| `algorithms/` | The six strategies. `full.py` and `incremental.py` do the work, the others choose between them |
| `optimizer/` | Frozen numbers for the planners, the features for F and the exported model |
| `engine.py` | Run one change: apply, decide, commit, or undo all of it |
| `history.py` | Answer for a past date |
| `explain.py` | Turn reasons into sentences and evidence paths |
| `identity.py` | Suggest matches and record what a person decided |
| `service.py` | Questions shared by the command line, the page and the MCP server |

## One update

1. `facts.apply` checks the whole transaction, applies it and returns seeds: the places where
   something changed. A bad transaction is undone and refused.
2. The strategy computes the changed decisions in an overlay. The saved ones stay untouched.
3. The engine writes the events and the changed decisions in one SQLite transaction.
4. Only then does the new state replace the old one in memory.

An error in any step undoes the facts, the order and the overlay. A preview stops after step 2.

## Boundaries

- The core uses only the standard library, needs no network and calls no language model.
- The web server listens on 127.0.0.1. It refuses other host names, other origins and any request
  for more access than it was started with. It has no login, so anyone using this computer account
  can open it.
- The MCP server's tools only read state.
- Tests and the benchmark use `verification/oracle.py`, a second solver written from
  `docs/rules.md` without looking at the engine.
