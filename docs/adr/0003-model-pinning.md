# ADR 0003: Pin the model to a dated snapshot

Status: accepted.

## Context

Operating thresholds are tuned against a specific judge. A model update can
change answers in the middle of a run: separate questions need not obey
`P(x) = 1 - P(not x)`, and the meaning of a confidence number shifts between
releases. A threshold calibrated on one snapshot does not transfer to the next,
and the drift is invisible because the schema does not change.

A floating alias such as `...-latest` guarantees a run is not reproducible even
when the spec is.

## Decision

- `provider_model` names a dated snapshot. The linter rejects any pinned value
  containing `latest` (`RULE_MODEL_PIN`).
- The client records the resolved model string the server returns for every
  call, so a run can be checked for having used more than one model version.
- A version change requires re-running calibration before a new threshold is
  trusted. Bumping the pin is a **new spec version**, never a silent edit.

## Consequences

- Thresholds and cached answers stay valid for the life of a run.
- A model upgrade costs one recalibration cycle. That cost is explicit instead of
  being paid as silent accuracy drift.

## Alternatives considered

- **Always tracking the newest release.** Rejected: uncontrolled drift against
  calibrated thresholds.
- **Pinning per field.** Rejected: no evidence per-field pins are safer, and the
  cost ledger becomes harder to reason about.
