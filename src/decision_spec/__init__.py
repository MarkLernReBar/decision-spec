"""decision-spec: compile a YAML decision model into auditable judgments.

The public surface is small on purpose. Load a spec, compile it, run the lanes
your spec declares, and read a scored and routed result whose every value is
traceable to a stored chunk, a declared pattern, or a code computation.
"""

from decision_spec.calibration import (
    ThresholdCalibration,
    calibrate_balanced_threshold,
    calibrate_threshold,
    label_free_diagnostics,
)
from decision_spec.client import (
    ChoiceAnswer,
    ChoiceQuestion,
    DecisionProvider,
    LexicalProvider,
    MockProvider,
    NoulAnswer,
    NoulQuestion,
    OfflineProvider,
    ProviderResponse,
    choice_question,
    noul_question,
)
from decision_spec.compiler import (
    CompiledPredicates,
    CompiledSpec,
    CompileError,
    compile_predicates,
    compile_spec,
    est_tokens,
    evaluate_dnf,
    expand_inferences,
    inference_issues,
)
from decision_spec.corpus import Chunk
from decision_spec.counting import Counted, count_fields, enumerate_entries, verify_basis
from decision_spec.derived import derive_fields, page_coverage_status
from decision_spec.extract import Candidate, Extracted, candidates_for, select_extracts
from decision_spec.inferences import ItemResult, evaluate_inference, evaluate_inferences
from decision_spec.linter import Violation, errors_only, lint_spec
from decision_spec.models import (
    Aggregation,
    ChoiceDecision,
    Count,
    DecisionSpec,
    Derived,
    Extract,
    Gate,
    Inference,
    Measure,
    MissingSignal,
    NoulDecision,
    Predicate,
    Scoring,
    ScoringComponent,
    Tier,
    TierRule,
)
from decision_spec.routing import (
    GateOutcome,
    Route,
    annotate,
    confident_escape,
    gate_outcome,
    route_account,
)
from decision_spec.scoring import DecisionValue, Scored, score_account
from decision_spec.spec_io import dump_spec, load_spec, loads_spec

__version__ = "0.1.0"

__all__ = [
    "Aggregation",
    "Candidate",
    "ChoiceAnswer",
    "ChoiceDecision",
    "ChoiceQuestion",
    "Chunk",
    "CompiledPredicates",
    "CompiledSpec",
    "CompileError",
    "Count",
    "Counted",
    "DecisionProvider",
    "DecisionSpec",
    "DecisionValue",
    "Derived",
    "Extract",
    "Extracted",
    "Gate",
    "GateOutcome",
    "Inference",
    "ItemResult",
    "LexicalProvider",
    "Measure",
    "MissingSignal",
    "MockProvider",
    "NoulAnswer",
    "NoulDecision",
    "NoulQuestion",
    "OfflineProvider",
    "Predicate",
    "ProviderResponse",
    "Route",
    "Scored",
    "Scoring",
    "ScoringComponent",
    "ThresholdCalibration",
    "Tier",
    "TierRule",
    "Violation",
    "annotate",
    "calibrate_balanced_threshold",
    "calibrate_threshold",
    "candidates_for",
    "choice_question",
    "compile_predicates",
    "compile_spec",
    "confident_escape",
    "count_fields",
    "derive_fields",
    "dump_spec",
    "enumerate_entries",
    "errors_only",
    "est_tokens",
    "evaluate_dnf",
    "evaluate_inference",
    "evaluate_inferences",
    "expand_inferences",
    "gate_outcome",
    "inference_issues",
    "label_free_diagnostics",
    "lint_spec",
    "load_spec",
    "loads_spec",
    "noul_question",
    "page_coverage_status",
    "route_account",
    "score_account",
    "select_extracts",
    "verify_basis",
]
