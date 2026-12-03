# Architecture decision records

The distilled decisions behind `decision-spec`. Each one is the fix for an
observed failure, written so the reasoning survives a change in the code.

| ADR | Decision |
| --- | --- |
| [0001](0001-decision-spec-format.md) | One typed Decision Spec per version. |
| [0002](0002-asymmetric-gating.md) | The gate drops only below a floor. |
| [0003](0003-model-pinning.md) | Pin the model to a dated snapshot. |
| [0004](0004-proof-by-construction.md) | Proof is constructed, not checked afterwards. |
| [0005](0005-escalation-never-drops.md) | Escalation annotates, never drops. |
| [0006](0006-closed-set-inventory-inference.md) | Closed-set inference over a capability map. |
| [0007](0007-score-is-probability-mass.md) | A score is a probability mass, not a point share. |
| [0008](0008-abstention-and-no-evidence.md) | Abstention is a third outcome. |
| [0009](0009-extract-selection-not-generation.md) | Extract selects a value; it never writes one. |
| [0010](0010-counting-is-enumeration.md) | A count is enumerated, with a belief floor. |
| [0011](0011-providers-read-the-corpus.md) | Measurement providers read the whole corpus. |
