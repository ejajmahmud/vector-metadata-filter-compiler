"""Validated boolean metadata filter DSL compiler, evaluator, and selectivity estimator."""
from .core import (
    ALLOWED_OPS,
    CompiledFilter,
    FieldSchema,
    FieldStats,
    FilterCompileError,
    FilterNode,
    compile_filter,
    estimate_stats_from_records,
)

__version__ = "0.1.0"
__all__ = [
    "ALLOWED_OPS",
    "CompiledFilter",
    "FieldSchema",
    "FieldStats",
    "FilterCompileError",
    "FilterNode",
    "compile_filter",
    "estimate_stats_from_records",
]
