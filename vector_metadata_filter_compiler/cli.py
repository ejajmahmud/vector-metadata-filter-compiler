"""CLI entrypoint for vector-metadata-filter-compiler."""
import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from .core import (
    FieldSchema,
    FilterCompileError,
    compile_filter,
    estimate_stats_from_records,
)


def _demo_payload() -> Dict[str, Any]:
    return {
        "schema": {
            "tenant": "str",
            "year": "int",
            "tier": "str",
            "tags": "list",
        },
        "filter": {
            "and": [
                {"eq": ["tenant", "acme"]},
                {"gte": ["year", 2024]},
                {"not": {"in": ["tier", ["archived", "deleted"]]}},
                {"contains": ["tags", "rag"]},
            ]
        },
        "records": [
            {"id": "r1", "tenant": "acme", "year": 2025, "tier": "prod", "tags": ["rag", "hybrid"]},
            {"id": "r2", "tenant": "acme", "year": 2022, "tier": "prod", "tags": ["rag"]},
            {"id": "r3", "tenant": "acme", "year": 2026, "tier": "archived", "tags": ["rag"]},
            {"id": "r4", "tenant": "beta", "year": 2025, "tier": "prod", "tags": ["rag"]},
        ],
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="vector-metadata-filter-compiler",
        description="Compile, validate, evaluate, and estimate selectivity for RAG metadata filters.",
    )
    parser.add_argument("--demo", action="store_true", help="Run built-in metadata filter compiler demo")
    parser.add_argument("--input", type=str, help="Path to JSON {schema, filter, records}")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output")
    args = parser.parse_args(argv)

    if not args.demo and not args.input:
        parser.error("Provide --input <path> or --demo")

    try:
        payload = _demo_payload() if args.demo else json.loads(Path(args.input).read_text(encoding="utf-8"))
        raw_schema = payload.get("schema")
        schema: Optional[Dict[str, FieldSchema]] = None
        if isinstance(raw_schema, dict):
            schema = {
                k: FieldSchema(k, v if isinstance(v, str) else v["type"])
                for k, v in raw_schema.items()
            }
        compiled = compile_filter(payload["filter"], schema=schema)
        records = payload.get("records", [])
        matched = compiled.filter_records(records)
        stats = estimate_stats_from_records(records) if records else {}
        est_sel = compiled.estimate_selectivity(stats)
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError, FilterCompileError) as exc:
        print(json.dumps({"error": str(exc)}, indent=2), file=sys.stderr)
        return 1

    out = {
        "compiled": compiled.to_dict(),
        "estimated_selectivity": round(est_sel, 6),
        "matched_count": len(matched),
        "matched_records": matched,
    }
    if args.as_json:
        print(json.dumps(out, indent=2))
    else:
        print(f"SQL WHERE: {compiled.to_sql_where()}")
        print(f"Selectivity={est_sel:.3f} Matched={len(matched)}/{len(records)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
