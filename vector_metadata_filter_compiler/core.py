"""Core metadata filter DSL AST compiler, schema validator, evaluator, and selectivity estimator."""
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple, Union


LOGICAL_OPS: Set[str] = {"and", "or", "not"}
COMPARE_OPS: Set[str] = {"eq", "ne", "in", "nin", "gt", "gte", "lt", "lte", "contains"}
ALLOWED_OPS: Set[str] = LOGICAL_OPS | COMPARE_OPS
NUMERIC_TYPES: Set[str] = {"int", "float", "number"}


class FilterCompileError(ValueError):
    """Raised when a metadata filter DSL fails parsing, schema, or safety validation."""


@dataclass(frozen=True)
class FieldSchema:
    """Allowed metadata field type and operator constraints."""

    name: str
    field_type: str  # "str", "int", "float", "number", "bool", "list"
    allowed_ops: Optional[Set[str]] = None

    def __post_init__(self) -> None:
        if not self.name or not self.name.strip():
            raise FilterCompileError("FieldSchema name cannot be empty.")
        if self.field_type not in ("str", "int", "float", "number", "bool", "list"):
            raise FilterCompileError(f"Unsupported field_type '{self.field_type}'.")


@dataclass(frozen=True)
class FieldStats:
    """Summary statistics for analytical selectivity estimation."""

    distinct_count: int = 10
    min_value: Optional[float] = None
    max_value: Optional[float] = None
    null_fraction: float = 0.0
    value_frequencies: Dict[Any, float] = field(default_factory=dict)


@dataclass(frozen=True)
class FilterNode:
    """Validated AST node for logical or comparison metadata predicates."""

    op: str
    field: Optional[str] = None
    value: Any = None
    children: Tuple["FilterNode", ...] = ()

    def to_dict(self) -> Dict[str, Any]:
        if self.op in ("and", "or"):
            return {self.op: [c.to_dict() for c in self.children]}
        if self.op == "not":
            return {"not": self.children[0].to_dict()}
        return {"op": self.op, "field": self.field, "value": self.value}


def _resolve_field(record: Dict[str, Any], field_path: str) -> Tuple[bool, Any]:
    cur: Any = record
    for part in field_path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return False, None
    return True, cur


def _is_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool)


def _validate_value_type(op: str, field_name: str, value: Any, ftype: Optional[str]) -> None:
    if op in ("in", "nin"):
        if not isinstance(value, (list, tuple, set)) or len(value) == 0:
            raise FilterCompileError(f"Operator '{op}' on '{field_name}' requires a non-empty list.")
        if ftype is not None:
            for item in value:
                _validate_value_type("eq", field_name, item, ftype)
        return

    if op in ("gt", "gte", "lt", "lte"):
        if not (_is_number(value) or isinstance(value, str)):
            raise FilterCompileError(f"Range operator '{op}' on '{field_name}' requires number or str.")
        if ftype in NUMERIC_TYPES and not _is_number(value):
            raise FilterCompileError(f"Field '{field_name}' expects numeric value for '{op}'.")
        if ftype == "str" and not isinstance(value, str):
            raise FilterCompileError(f"Field '{field_name}' expects string value for '{op}'.")
        if ftype in ("bool", "list"):
            raise FilterCompileError(f"Range operator '{op}' is invalid for field type '{ftype}'.")
        return

    if op == "contains":
        if ftype == "str" and not isinstance(value, str):
            raise FilterCompileError(f"Operator 'contains' on string field '{field_name}' requires a string.")
        if isinstance(value, (dict, list)) and ftype == "str":
            raise FilterCompileError(f"Operator 'contains' on '{field_name}' cannot take container value.")
        return

    if ftype is not None:
        if ftype == "str" and not isinstance(value, str):
            raise FilterCompileError(f"Field '{field_name}' expects str, got {type(value).__name__}.")
        if ftype == "int" and (not isinstance(value, int) or isinstance(value, bool)):
            raise FilterCompileError(f"Field '{field_name}' expects int, got {type(value).__name__}.")
        if ftype in ("float", "number") and not _is_number(value):
            raise FilterCompileError(f"Field '{field_name}' expects number, got {type(value).__name__}.")
        if ftype == "bool" and not isinstance(value, bool):
            raise FilterCompileError(f"Field '{field_name}' expects bool, got {type(value).__name__}.")


def _parse_node(
    expr: Any,
    schema: Optional[Dict[str, FieldSchema]],
    depth: int,
    max_depth: int,
) -> FilterNode:
    if depth > max_depth:
        raise FilterCompileError(f"Filter AST exceeds max_depth={max_depth}.")
    if not isinstance(expr, dict) or not expr:
        raise FilterCompileError("Filter node must be a non-empty dict.")

    if "and" in expr or "or" in expr:
        if len(expr) != 1:
            raise FilterCompileError("Logical node must contain exactly one key ('and' or 'or').")
        op = "and" if "and" in expr else "or"
        raw_children = expr[op]
        if not isinstance(raw_children, list) or not raw_children:
            raise FilterCompileError(f"Logical '{op}' requires a non-empty list of child filters.")
        children = tuple(_parse_node(c, schema, depth + 1, max_depth) for c in raw_children)
        return FilterNode(op=op, children=children)

    if "not" in expr:
        if len(expr) != 1:
            raise FilterCompileError("Logical 'not' node must contain only 'not'.")
        child = _parse_node(expr["not"], schema, depth + 1, max_depth)
        return FilterNode(op="not", children=(child,))

    # Comparison node: either {"op": ..., "field": ..., "value": ...} or {"eq": [field, value]}
    if "op" in expr:
        op = expr["op"]
        field_name = expr.get("field")
        if "value" not in expr:
            raise FilterCompileError("Comparison node missing 'value'.")
        value = expr["value"]
    elif len(expr) == 1:
        op, payload = next(iter(expr.items()))
        if op not in COMPARE_OPS:
            raise FilterCompileError(f"Unsupported or unsafe operator '{op}'.")
        if not isinstance(payload, (list, tuple)) or len(payload) != 2:
            raise FilterCompileError(f"Shorthand '{op}' must be [field, value].")
        field_name, value = payload[0], payload[1]
    else:
        raise FilterCompileError(f"Unrecognized filter node keys: {sorted(expr.keys())}.")

    if not isinstance(op, str) or op not in COMPARE_OPS:
        raise FilterCompileError(f"Unsupported or unsafe operator '{op}'.")
    if not isinstance(field_name, str) or not field_name.strip():
        raise FilterCompileError("Filter field name must be a non-empty string.")

    ftype: Optional[str] = None
    if schema is not None:
        if field_name not in schema:
            raise FilterCompileError(f"Unknown metadata field '{field_name}'.")
        fschema = schema[field_name]
        ftype = fschema.field_type
        if fschema.allowed_ops is not None and op not in fschema.allowed_ops:
            raise FilterCompileError(f"Operator '{op}' not permitted on field '{field_name}'.")

    _validate_value_type(op, field_name, value, ftype)
    norm_val = tuple(value) if op in ("in", "nin") and isinstance(value, (list, set)) else value
    return FilterNode(op=op, field=field_name, value=norm_val)


def _eval_node(node: FilterNode, record: Dict[str, Any]) -> bool:
    if node.op == "and":
        return all(_eval_node(c, record) for c in node.children)
    if node.op == "or":
        return any(_eval_node(c, record) for c in node.children)
    if node.op == "not":
        return not _eval_node(node.children[0], record)

    assert node.field is not None
    found, actual = _resolve_field(record, node.field)
    if not found:
        return False

    val = node.value
    if node.op == "eq":
        return actual == val
    if node.op == "ne":
        return actual != val
    if node.op == "in":
        return actual in val
    if node.op == "nin":
        return actual not in val
    if node.op == "contains":
        if isinstance(actual, str):
            return str(val) in actual
        if isinstance(actual, (list, tuple, set)):
            return val in actual
        return False
    if node.op in ("gt", "gte", "lt", "lte"):
        if actual is None or isinstance(actual, bool):
            return False
        try:
            if node.op == "gt":
                return actual > val
            if node.op == "gte":
                return actual >= val
            if node.op == "lt":
                return actual < val
            return actual <= val
        except TypeError:
            return False
    return False


def _estimate_node_selectivity(node: FilterNode, stats: Dict[str, FieldStats]) -> float:
    if node.op == "and":
        prob = 1.0
        for child in node.children:
            prob *= _estimate_node_selectivity(child, stats)
        return max(0.0, min(1.0, prob))
    if node.op == "or":
        inv = 1.0
        for child in node.children:
            inv *= 1.0 - _estimate_node_selectivity(child, stats)
        return max(0.0, min(1.0, 1.0 - inv))
    if node.op == "not":
        return max(0.0, min(1.0, 1.0 - _estimate_node_selectivity(node.children[0], stats)))

    assert node.field is not None
    st = stats.get(node.field, FieldStats())
    non_null = max(0.0, min(1.0, 1.0 - st.null_fraction))
    ndv = max(1, st.distinct_count)

    if node.op == "eq":
        if node.value in st.value_frequencies:
            return max(0.0, min(1.0, st.value_frequencies[node.value]))
        return non_null / ndv
    if node.op == "ne":
        eq_sel = st.value_frequencies.get(node.value, non_null / ndv)
        return max(0.0, min(1.0, non_null - eq_sel))
    if node.op == "in":
        total = 0.0
        for v in node.value:
            total += st.value_frequencies.get(v, non_null / ndv)
        return max(0.0, min(non_null, total))
    if node.op == "nin":
        in_sel = sum(st.value_frequencies.get(v, non_null / ndv) for v in node.value)
        return max(0.0, non_null - min(non_null, in_sel))
    if node.op in ("gt", "gte", "lt", "lte") and _is_number(node.value):
        if st.min_value is not None and st.max_value is not None and st.max_value > st.min_value:
            span = float(st.max_value - st.min_value)
            pos = max(0.0, min(1.0, (float(node.value) - float(st.min_value)) / span))
            frac = (1.0 - pos) if node.op in ("gt", "gte") else pos
            return max(0.0, min(1.0, non_null * frac))
        return non_null * 0.33
    if node.op == "contains":
        return non_null * 0.25
    return non_null * 0.5


def _sql_literal(val: Any) -> str:
    if isinstance(val, str):
        escaped = val.replace("'", "''")
        return f"'{escaped}'"
    if isinstance(val, bool):
        return "TRUE" if val else "FALSE"
    if val is None:
        return "NULL"
    return str(val)


def _node_to_sql(node: FilterNode) -> str:
    if node.op == "and":
        return "(" + " AND ".join(_node_to_sql(c) for c in node.children) + ")"
    if node.op == "or":
        return "(" + " OR ".join(_node_to_sql(c) for c in node.children) + ")"
    if node.op == "not":
        return f"(NOT {_node_to_sql(node.children[0])})"
    col = node.field
    op_map = {"eq": "=", "ne": "!=", "gt": ">", "gte": ">=", "lt": "<", "lte": "<="}
    if node.op in op_map:
        return f"{col} {op_map[node.op]} {_sql_literal(node.value)}"
    if node.op == "in":
        items = ", ".join(_sql_literal(v) for v in node.value)
        return f"{col} IN ({items})"
    if node.op == "nin":
        items = ", ".join(_sql_literal(v) for v in node.value)
        return f"{col} NOT IN ({items})"
    if node.op == "contains":
        return f"{col} CONTAINS {_sql_literal(node.value)}"
    raise FilterCompileError(f"Cannot render SQL for op '{node.op}'.")


@dataclass
class CompiledFilter:
    """Compiled metadata filter AST with record evaluator, SQL exporter, and selectivity estimator."""

    root: FilterNode
    referenced_fields: Tuple[str, ...]

    def matches(self, record: Dict[str, Any]) -> bool:
        if not isinstance(record, dict):
            return False
        return _eval_node(self.root, record)

    def filter_records(self, records: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
        return [r for r in records if self.matches(r)]

    def estimate_selectivity(self, stats: Optional[Dict[str, FieldStats]] = None) -> float:
        return _estimate_node_selectivity(self.root, stats or {})

    def to_sql_where(self) -> str:
        return _node_to_sql(self.root)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ast": self.root.to_dict(),
            "referenced_fields": list(self.referenced_fields),
            "sql_where": self.to_sql_where(),
        }


def _collect_fields(node: FilterNode, out: Set[str]) -> None:
    if node.field:
        out.add(node.field)
    for child in node.children:
        _collect_fields(child, out)


def estimate_stats_from_records(records: Sequence[Dict[str, Any]]) -> Dict[str, FieldStats]:
    """Compute per-field cardinality and range statistics from sample metadata records."""
    if not records:
        return {}
    all_keys: Set[str] = set()
    for rec in records:
        all_keys.update(rec.keys())

    stats: Dict[str, FieldStats] = {}
    n = len(records)
    for key in sorted(all_keys):
        vals: List[Any] = []
        nulls = 0
        for rec in records:
            if key not in rec or rec[key] is None:
                nulls += 1
            else:
                vals.append(rec[key])
        hashable_vals: List[Any] = [
            tuple(v) if isinstance(v, list) else v for v in vals
        ]
        freq: Dict[Any, float] = {}
        for hv in hashable_vals:
            freq[hv] = freq.get(hv, 0.0) + (1.0 / n)
        num_vals = [float(v) for v in vals if _is_number(v)]
        stats[key] = FieldStats(
            distinct_count=max(1, len(set(hashable_vals))),
            min_value=min(num_vals) if num_vals else None,
            max_value=max(num_vals) if num_vals else None,
            null_fraction=nulls / n,
            value_frequencies=freq,
        )
    return stats


def compile_filter(
    expr: Dict[str, Any],
    schema: Optional[Dict[str, FieldSchema]] = None,
    max_depth: int = 8,
) -> CompiledFilter:
    """Parse and validate a boolean metadata filter DSL into a CompiledFilter."""
    if max_depth <= 0:
        raise FilterCompileError("max_depth must be positive.")
    root = _parse_node(expr, schema, depth=1, max_depth=max_depth)
    fields: Set[str] = set()
    _collect_fields(root, fields)
    return CompiledFilter(root=root, referenced_fields=tuple(sorted(fields)))
