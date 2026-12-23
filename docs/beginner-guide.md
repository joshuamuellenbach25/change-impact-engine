# Beginner guide

## The problem in one picture

A bracket has two holes 40 mm apart. A drawing shows that number. A work instruction was written from the
drawing, an inspection checks it, and a release approval relies on the inspection. Now the holes move to
45 mm. The approval never mentions the bracket, but it is no longer right.

## Walk through it

1. `impact demo` loads the three sources and applies three changes, one after the other.
2. `impact BRACKET-001 A B --show-paths` previews only the first change. Read a path from left to right:
   each arrow means "is relied on by".
3. To keep the changes, give a folder: `impact demo --state state`. Without `--state` each command starts from
   the first day, before any change.
4. `impact explain RELEASE-200 --state state` answers why, and `impact history ASSEMBLY-B --state state` shows
   when the answer moved.
5. `impact serve` shows the same in a browser. Press Preview, then Apply.

## Read the code in this order

| Step | File | Ask yourself |
| --- | --- | --- |
| 1 | `src/impact/examples/engineering.json` | Which lines say that assembly B is pinned? |
| 2 | `src/impact/models.py` | What does one decision contain? |
| 3 | `src/impact/rules.py` | Which rule makes a record outdated? |
| 4 | `src/impact/algorithms/full.py` | Why are causes evaluated first? |
| 5 | `src/impact/algorithms/incremental.py` | When does it stop early? |
| 6 | `src/impact/algorithms/adaptive.py` | What does it compare after each batch? |
| 7 | `src/impact/engine.py` | What happens when something fails? |

## Try a change yourself

1. Copy the folder `src/impact/examples` to a new place and edit the copy.
2. In `engineering.json`, change the shim so that it relies on `hole_spacing_mm`.
3. Load it in Python and look:

```python
from pathlib import Path
from impact.demo import first_transaction
from impact.engine import ImpactEngine

engine = ImpactEngine([first_transaction(Path("my-copy"))])
change = {"known": "2026-02-02", "events": [
    {"kind": "set_revision_state", "record": "engineering:BRACKET-001",
     "revision": "B", "state": "APPROVED"}]}
result = engine.preview(change, "E")
print({name: item.status for name, item in result.after.items()})
```

Status 0 is still valid, 1 needs review and 2 is outdated.

## Words

| Word | Meaning |
| --- | --- |
| Record | A part, drawing, instruction, inspection or approval |
| Revision | One frozen version of a record |
| Link | "This record relies on that one", with the fields it relies on |
| Basis | The upstream revision a record was last checked against |
| Pinned | Stays on one revision, whatever comes later |
| Incremental | Recompute only what a change can reach |
| Overlay | New answers held apart until all of them are ready |
| Regret | Time lost against the better of A and B |
