# Corrections to frozen labels

## 1. Reason field of NO_APPROVED_REVISION

Made before the engine ran on any labeled case. The rules named the affected field `*` but
not the reason field. The label author read it as empty and the oracle author read it as `*`.
Both reported the gap. The rules now say `*`. Four cases changed in that one text part:
DEV-026, DEV-029, HOLD-009 and HOLD-021. No status, revision or impacted record changed.
The original labels had an empty reason field in those four cases.
