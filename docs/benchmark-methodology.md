# How the strategies were measured

## Setup

- All results come from one shared Linux server. Laptop timings are used for development only and never
  appear as results.
- Each run is one container with one processor core, 4 GB of memory, no network and a system disk mounted for reading only.
  Other services on the server kept running. The load is recorded with each trial, not hidden.
- The package is built from one commit. Every file has a checksum, and a lock file pins the dependency versions.

## Workloads

- Seven graph shapes: sparse, dense regions, chains, hubs, diamonds, nested assemblies and circles.
- Sizes 1,000, 10,000 and 100,000 records.
- A planned share of records affected, from 0.01 to 100 percent. A share smaller than one record is marked
  infeasible in the plan before the run.
- Streams of twelve mixed edits: additions, removals, retirements, mappings, access changes, backdated facts
  and edits without effect.

- Every workload is timed three times for each strategy, with the strategies in a new random order each time. The
  repeat with the middle total time stands for the workload.

## Splits

| Split | Templates | Seeds | Used for |
| --- | --- | --- | --- |
| Train | t0, t1, t2 | 1000 and up | Prices for D and E, the models of F, the first resource pilot |
| Validation | t3 | 2000 and up | Threshold, probe size, batch size, margins, model choice |
| Final | t4, t5 | 3000 and up | The reported comparison, five graphs for each size and shape |
| Ablation, memory | t4, t5 | 4000 and up | One feature removed at a time |

D and E are tuned on validation graphs with the prices from training, so they are tuned with the numbers they later
use. Training and validation use no dense or cyclic graphs. A check refuses overlapping splits. The policy
file and its checksum are fixed before the first final trial.

## One trial

1. The graph is loaded and all saved decisions are present. Garbage is collected outside the clock.
2. The clock starts, the change is applied, the strategy runs, events and decisions are committed, the clock
   stops. Planning, probing, dropped work and undo are inside.
3. Outside the clock the result is compared with a fresh rebuild. The independent solver checks each workload up
   to 10,000 records and one workload in each block at 100,000.
4. The state is rewound, so each strategy starts from the same place. The order of strategies is random with a
   recorded seed.

A planner must also show, in its trace, that its own algorithm ran. A fallback does not count.

## Numbers

- **Time ratio**: geometric mean of paired ratios. The 95 percent interval resamples whole graphs, because trials
  on the same graph are not independent.
- **Regret**: a planner's time minus the smaller time of A and B on the same input. Negative values are kept.
- **Choice accuracy** for C, D and F: the choice was within 5 percent of the better one. E has no single choice.
- **Crossover**: the interval between the largest share where B is clearly faster and the smallest share where A
  is. If the interval of a ratio includes 1, neither is called faster.
- Python's garbage collector runs normally. It scans the loaded graph again while strategy A builds a new one, which
  costs A more than B. Two ablations measure this with the loaded graph hidden from the collector.
- A commit writes its events and decisions to SQLite's log inside the clock. Moving the log into the main table later
  (the checkpoint) happens between trials. Left to itself it lands on some trial by chance, and on the slow disk of the
  server that hid every other difference. All strategies write the same rows, so none of them gains from this.
- The report lists every failed and repeated block.
- p99 is shown for groups of 1,000 samples and up.

## Evidence

A run writes its plan, environment, raw trials, block log, load log, policy and report, plus a checksum list. A secret
key kept outside the repository signs the start record and the checksum list. Checking needs a copy of the same key.
`benchmarks/verify_bundle.py` recomputes what must exist from the plan, not from the results, and fails on anything
missing, repeated, stale, changed, unsigned or wrong. Setup times, export times, memory figures and the load are
reported as recorded and cannot be confirmed afterwards. The signature proves that the holder of the key made the
bundle. It does not protect against someone with control of the server.

The study is meant to run twice, the second time from a clean copy of the final commit. `docs/results.md` names the
runs behind its numbers.
