"""Stdlib-only LabelTimeline v1 domain package.

Boundary adapters in `robot_data_studio.projects` resolve dataset and artifact
context before calling these pure domain functions.
"""

from .declarations import ProducerRegistry, ReplayPlan, validate_declaration
from .evidence import EvidenceResolution, collect_evidence_paths, resolve_evidence
from .generator import (
    MistakeObservation,
    StageAnchor,
    StageNameProposal,
    annotate_mistakes,
    apply_stage_names,
    build_execution_score,
    derive_outcome,
    derive_stage_anchors,
    derive_subgoals,
    stages_from_anchors,
)
from .instructions import (
    InstructionDeclaration,
    SemanticVerdict,
    UnavailableVerifier,
    verify_instructions,
)
from .models import LabelTimeline, ProducerDeclaration
from .store import PublishResult, TimelinePackageStore
from .validator import ValidationResult, validate_document

__all__ = [
    'EvidenceResolution',
    'InstructionDeclaration',
    'LabelTimeline',
    'MistakeObservation',
    'ProducerDeclaration',
    'ProducerRegistry',
    'PublishResult',
    'ReplayPlan',
    'SemanticVerdict',
    'StageAnchor',
    'StageNameProposal',
    'TimelinePackageStore',
    'UnavailableVerifier',
    'ValidationResult',
    'annotate_mistakes',
    'apply_stage_names',
    'build_execution_score',
    'collect_evidence_paths',
    'derive_outcome',
    'derive_stage_anchors',
    'derive_subgoals',
    'resolve_evidence',
    'stages_from_anchors',
    'validate_declaration',
    'validate_document',
    'verify_instructions',
]
