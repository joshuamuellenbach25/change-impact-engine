# Scope and design choices

## Meaning

- An answer covers the declared links. A dependency that nobody recorded stays outside it. STILL VALID means the
  declared evidence holds.
- Values are compared for equality. Tolerances, units and geometry are outside the rules.
- One field holds one kind of value. Keep numbers and true/false values in separate fields.
- One approved revision is current at a time. Effectivity by serial number, site or lot is outside the rules.
- The labels and the independent solver come from the same rules text. They catch coding mistakes, and the rules text
  is the reference for both.

## Data

- All data of the main study is synthetic. Strategy G was also measured on one public code history, see
  [evidence-ledger.md](evidence-ledger.md). The three adapters read JSON files shaped like typical sources.

## Speed

- Everything runs in plain Python on one core.
- Paired trials, random order and intervals over whole graphs control for the shared benchmark server.
- The planners calibrate their prices to the machine they run on. Every strategy returns the same answers on any
  machine.
- All facts live in memory. The largest measured graph holds 100,000 records.
- Opening a state folder rebuilds the answers once.

## Use

- One process writes to a state folder at a time, and a second writer gets an error. The MCP server and the reading
  commands copy the state once, at their start.
- When a record is restricted later, its name also disappears from old answers. The references that led to it are
  hidden as well.
- The access label filters the view.
- SQLite runs with its write-ahead log on its normal setting, and the tests cover program crashes.
