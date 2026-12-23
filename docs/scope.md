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
  [evidence-ledger.md](evidence-ledger.md). The three adapters read small JSON files shaped like typical sources.
- Synthetic graphs are more regular than real ones. The measured crossovers belong to this data.

## Speed

- Everything is plain Python on one core. In another language or database the balance between A and B shifts.
- The benchmark server was shared, so single trials are noisy. Pairing, random order and intervals over graphs reduce that.
- Prices in the fixed policy belong to one machine. On another one the planners need new calibration. The answers stay
  correct either way, and only the choice of strategy changes.
- All facts are kept in memory. One hundred thousand records is the largest size measured.
- Opening a state folder rebuilds the answers once.

## Use

- One process writes to a state folder at a time. A second writer gets an error and must be started again. The MCP
  server and the reading commands copy the state once, at their start.
- When a record is restricted later, its name also disappears from old answers. The references that led to it are
  hidden as well.
- The access label is a filter for the view. The page has no login, and the state file is stored unencrypted.
- SQLite's write-ahead log runs with its normal setting. Program crashes were tested; a power cut can lose the newest
  commits.
