# Questions and answers

Short answers to common questions. The numbers live in `docs/results.md`, which a script writes from a checked run.

## Explain it in one minute

A part gets a new revision. Drawings, work instructions, inspections and approvals live in different sources and rely
on it, directly or through each other. The project finds which of them no longer hold and shows the path that proves
it. After each change the answers must be brought up to date. One way is to rebuild everything. Another is to follow
only what the change can reach. The main question was whether a planner can choose between them well enough to pay for
itself.

## Questions about the design

**Why not mark everything connected as outdated?**
Because most connected records do not use the value that changed. Each link lists the fields it relies on. The labeled
cases show how many needless alarms the simple methods raise and how many real problems they miss.

**What is the difference between pinned and following?**
A pinned link stays on one authorized revision. A following link moves to the newest approved one. In the demo the same
bracket change breaks assembly A and leaves assembly B alone, until the old revision is retired.

**Why two dates on each fact?**
One date says when a fact applies, the other when it became known. A question about last month must not use something
learned yesterday. Access is the exception: today's permission always applies, also to old answers.

**How do you know the incremental answer is right?**
Three checks. A fresh rebuild after every edit must give the same decisions, reasons and evidence. A second solver,
written only from the rules text, must agree. The labeled cases were fixed before the engine ran on them.

**How do circles end?**
The answer is the least fixed point. Affected fields come from a finite set and their severity only goes up, so the
rounds must end. After a link is removed the circle starts again from empty.

## Questions about the planners

**What does strategy E compare?**
Two futures: finish the waiting work, or drop it and rebuild. Time already spent is the same in both, so it stays out of
the comparison. It still counts in the measured total.

**Why can it switch only once?**
After the switch it runs the full method to the end. That rules out going back and forth.

**What is its weak point?**
The guess of the remaining work. A change that starts small and spreads late looks cheap at first. It is also useless
when one method wins on most workloads, because then every look at the queue is only overhead.

**Is strategy F machine learning for its own sake?**
It is there as a fair test. It sees only what is known before the work starts, it is trained on other graphs than the
ones in the final comparison, and its prediction time is part of the result. Compare it with the plain threshold C
before calling it useful.

**Which one would you ship?**
The simplest one that is not clearly beaten. `docs/results.md` names the losses as well as the wins. Read it first.

## Questions about the measurements

**How did you keep the comparison fair?**
The same graph, the same saved state and the same change for each strategy, in random order. The clock includes
planning, dropped work and the commit. Graph shapes, seeds and templates of the final comparison were not used for
tuning.

**What went wrong on the way?**

- An early draft tuned D and E with starting prices and then ran them with fitted ones. Now the prices are fitted
  first.
- Three ablations changed nothing, because the test graphs never used the feature that was removed. The graphs and
  the edits were extended.
- Disk checkpoints landed on random trials and made equal commits differ many times over. Now they run between
  trials, and the method says so.
- The first evidence checker accepted relabeled rows and reports that were not made from the data. Each of those
  cases is now a test.

All four were found in small trial runs and a review, before the final study.

**What do the signatures prove?**
That the holder of a key on the benchmark server made the bundle, and that nobody else changed it later. They do not
protect against the owner of the server.

## Scope

- The data of the main study is synthetic. Strategy G also ran on one public code history.
- The ideas are known: incremental view maintenance, topological order, strongly connected components, cost-based
  planning. The work is in combining, testing and measuring them.
