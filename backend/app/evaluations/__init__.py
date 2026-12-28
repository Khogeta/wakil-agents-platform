"""مجموعات التقييم واختبارات الانحدار."""
from .scoring import score_case
from .service import (
    EvaluationNotFoundError,
    EvaluationRunNotFoundError,
    EvaluationValidationError,
    create_evaluation_set,
    delete_evaluation_set,
    get_evaluation_set,
    list_evaluation_runs,
    list_evaluation_sets,
    run_evaluation,
    set_evaluation_baseline,
    update_evaluation_set,
)

__all__ = [
    "EvaluationNotFoundError",
    "EvaluationRunNotFoundError",
    "EvaluationValidationError",
    "create_evaluation_set",
    "delete_evaluation_set",
    "get_evaluation_set",
    "list_evaluation_runs",
    "list_evaluation_sets",
    "run_evaluation",
    "score_case",
    "set_evaluation_baseline",
    "update_evaluation_set",
]
