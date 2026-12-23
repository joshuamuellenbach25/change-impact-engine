# Decision rules (specification 1.0)

This file defines what the engine must answer. It was written before the engine.
The labeled cases and the independent oracle are built from this file alone.

## 1. Input: transactions of events

A transaction is `{"known": "YYYY-MM-DD", "events": [...]}`. `known` is the date the
events became known. Each event can carry `"effective": "YYYY-MM-DD"`, the date the
fact applies from. When it is left out, `effective` equals `known`.
Nothing edits or deletes an event. Each gets the next sequence number `seq`, in
transaction order and then list order. Dates are ISO strings and compare as text.

| kind | fields (defaults) |
| --- | --- |
| `add_record` | `record`, `source`, `type`, `access` ("public"), `authority` (null), `independent_evidence` (false) |
| `add_revision` | `record`, `revision`, `properties` ({}), `state` ("DRAFT") |
| `set_revision_state` | `record`, `revision`, `state`: `DRAFT`, `APPROVED`, `RETIRED` or `WITHDRAWN` |
| `add_link` | `link`, `dependent`, `target_ref`, `policy`: FOLLOW or PINNED, `strength`: STRICT, REVIEW or INFO, `fields` (null, meaning unknown), `dependent_revision` (null), `basis_revision` (null), `pinned_revision` (null), `requires_authority` (false), `link_type` ("depends_on") |
| `set_link_state` | `link`, `active` (true or false; `add_link` starts it as true) |
| `set_access` | `record`, `access` |
| `set_authority` | `record`, `authority`: CONTROLLING, SUPERSEDED or UNVERIFIED |
| `set_independent_evidence` | `record`, `value` |
| `set_mapping` | `ref`, `record` (null), `state`: CONFIRMED, CANDIDATE, REJECTED, CONFLICTING or UNRESOLVED, `note` ("") |

Record and link names are unique forever, and a revision name is unique in its record.
A transaction that repeats one, names an unknown record, revision or link, or has a
`known` date before the latest one is refused as a whole. `target_ref` and mapping
records can name things that do not exist yet.

## 2. The view

A question has an effective date E and a knowledge date K. The current view uses the
`known` date of the newest transaction for both, so an empty transaction moves the clock.
An event is visible when `known <= K` and `effective <= E`.
Access is the exception: the access label in force now is always used.

For facts that can be set again (revision state, link state, authority, independent
evidence, mapping, access) the visible event with the greatest (`effective`, `seq`) wins.
The first value comes from the creating event.

The viewer holds a set of access labels. A record is **eligible** when it is visible and
its access label is in the set. Only eligible records get a decision.

The **current revision** of a record is the visible revision in state APPROVED whose
approval has the greatest (`effective`, `seq`). It is null when none is approved.

## 3. Severity and affected fields

Severity 0 is STILL VALID, 1 is NEEDS REVIEW and 2 is OUTDATED.
A decision holds `status`, the current `revision`, an `affected` map from field name to
severity (1 or 2, the maximum wins), and a set of reasons. The name `*` means "unknown
fields". `status` is the greatest severity among the reasons, or 0 without reasons.

Each reason is (`rule`, `severity`, `link`, `upstream`, `upstream_revision`, `field`,
`before`, `after`). Unused text parts are empty strings.

"Affects the watched fields" means: each name in the link's `fields`, or `*` when
`fields` is null.

## 4. Rules for one record

**No revision.** A record without a current revision gets `NO_APPROVED_REVISION`,
severity 1, reason field `*`, affected `*`. None of its links are evaluated.

Otherwise evaluate every link that is active, visible, belongs to the record, is not INFO,
and has `dependent_revision` null or equal to the current revision. An INFO link never
matters. For each link apply the steps in order.

**Step 1, identity.** If a mapping event is visible for `target_ref`, use it. CONFIRMED
gives its record. Other states give `ID_CANDIDATE`, `ID_REJECTED`, `ID_CONFLICTING` or
`ID_UNRESOLVED`. Without a mapping, the target is the visible record whose name equals
`target_ref`, else `ID_UNRESOLVED`. A CONFIRMED mapping to a record that is not visible (or
null) gives `MISSING_RECORD`. All of these have severity 1, affect the watched fields,
have reason field `*`, leave `upstream` empty, and end the link.

**Step 2, access.** A visible but not eligible target gives `RESTRICTED_EVIDENCE`,
severity 1, affects the watched fields, reason field `*`. `link`, `upstream` and
`upstream_revision` are empty so no hidden name leaks. End the link.

**Step 3, revision.** All reasons in this step have reason field `*`, affect the watched
fields and end the link.
- PINNED, pinned revision null or not visible: `PIN_MISSING`, severity 1.
- PINNED, state DRAFT: `PIN_DRAFT`, severity 1.
- PINNED, state `RETIRED` or `WITHDRAWN`: `PIN_RETIRED`, severity 2 for any strength,
  `before` = pinned revision, `after` = its state.
- PINNED and APPROVED: resolved revision = the pinned revision.
- FOLLOW, target without a current revision: `NO_APPROVED_TARGET`, severity 1.
- FOLLOW otherwise: resolved revision = the target's current revision.

For the three PINNED reasons `upstream_revision` is the pinned revision (empty when null).
For `NO_APPROVED_TARGET` it is empty. From here on it is the resolved revision, and
`upstream` is always the target record from step 3 on.

**Step 4, authority.** Only when `requires_authority` is true. SUPERSEDED gives
`AUTHORITY_SUPERSEDED`, severity 2. UNVERIFIED or null gives `AUTHORITY_UNVERIFIED`,
severity 1. Reason field `*`, affects the watched fields. Continue with step 5.

**Step 5, comparison.** The basis is `basis_revision`. For a PINNED link with a null basis
it is the pinned revision. If the basis is null or not visible: `NO_BASIS`, severity 1,
reason field `*`, affects the watched fields, go to step 6. Otherwise:
- `fields` known: check each field in the basis and resolved properties. Absent from
  either one gives `FIELD_MISSING`, severity 1 (`before` and `after` hold the values, empty
  when absent). Different values give `FIELD_CHANGED`, severity 2 for STRICT and 1 for
  REVIEW, with both values. The reason field and affected field are that field.
- `fields` null: if the two property maps differ in any way, `UNKNOWN_FIELDS`, severity 1,
  field `*`, affected `*`, `before` = basis revision, `after` = resolved revision.
- If basis and resolved are different revisions and this step added no reason:
  `REVISION_NOT_RELEVANT`, severity 0, field `*`, `before` = basis, `after` = resolved.
  It affects nothing.

Values are shown as text: text as it is, anything else as compact JSON. A field keeps one
value type in all revisions, so "different" never depends on 1 against 1.0.

**Step 6, pin note.** A PINNED link whose resolved revision is not the target's current
revision gets `PIN_HELD`, severity 0, field `*`, `before` = pinned revision, `after` = the
current revision (empty when null). It affects nothing.

**Step 7, upstream impact.** The link **transmits** only when the resolved revision equals
the target's current revision. For each (`f`, `s`) in the target decision's affected map:
- `fields` known and `f` is one of them: severity 2 if `s` is 2 and the link is STRICT,
  else 1. Affects `f`.
- `fields` known and `f` is `*`: severity 1. Affects each watched field.
- `fields` known and `f` is another name: nothing.
- `fields` null: severity 1. Affects `f`.

The rule name is `UPSTREAM_OUTDATED` when `s` is 2 and `UPSTREAM_REVIEW` when `s` is 1.
The reason field is `f`.

## 5. Cycles

Draw an arrow from target to dependent for every evaluated link that transmits, between
eligible records. A cyclic group is a strongly connected component with two or more
records, or one record with an arrow to itself. If no member has independent evidence,
every member also gets `CYCLE_UNSUPPORTED`, severity 1, field `*`, affected `*`, other
parts empty. Inside a group the answer is the least fixed point: start with empty affected
maps and apply section 4 until nothing changes.

## 6. Reading the result

STILL VALID means the declared evidence was checked. **Unaffected** is a separate display
label for a STILL VALID record without reasons. A connection alone never causes a status.
