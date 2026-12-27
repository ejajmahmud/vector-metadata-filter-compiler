"""Unit tests for vector-metadata-filter-compiler."""
import io
import json
import unittest
from contextlib import redirect_stdout

from vector_metadata_filter_compiler import (
    FieldSchema,
    FieldStats,
    FilterCompileError,
    compile_filter,
    estimate_stats_from_records,
)
from vector_metadata_filter_compiler.cli import main as cli_main


class TestVectorMetadataFilterCompiler(unittest.TestCase):
    def test_nested_boolean_and_comparison_evaluation(self) -> None:
        schema = {
            "tenant": FieldSchema("tenant", "str"),
            "year": FieldSchema("year", "int"),
            "tags": FieldSchema("tags", "list"),
        }
        flt = compile_filter(
            {
                "and": [
                    {"eq": ["tenant", "acme"]},
                    {"or": [{"gte": ["year", 2025]}, {"contains": ["tags", "urgent"]}]},
                    {"not": {"in": ["tenant", ["blocked"]]}},
                ]
            },
            schema=schema,
        )
        self.assertTrue(flt.matches({"tenant": "acme", "year": 2025, "tags": []}))
        self.assertTrue(flt.matches({"tenant": "acme", "year": 2020, "tags": ["urgent"]}))
        self.assertFalse(flt.matches({"tenant": "acme", "year": 2020, "tags": ["normal"]}))
        self.assertIn("AND", flt.to_sql_where())

    def test_rejects_unknown_fields_and_unsafe_operators(self) -> None:
        schema = {"tenant": FieldSchema("tenant", "str")}
        with self.assertRaises(FilterCompileError):
            compile_filter({"eq": ["secret_field", "x"]}, schema=schema)
        with self.assertRaises(FilterCompileError):
            compile_filter({"$where": ["tenant", "this.a == 1"]}, schema=schema)
        with self.assertRaises(FilterCompileError):
            compile_filter({"eval": ["tenant", "os.system('id')"]}, schema=schema)

    def test_rejects_type_mismatch_and_excessive_ast_depth(self) -> None:
        schema = {"year": FieldSchema("year", "int"), "flag": FieldSchema("flag", "bool")}
        with self.assertRaises(FilterCompileError):
            compile_filter({"gte": ["year", "not-an-int"]}, schema=schema)
        with self.assertRaises(FilterCompileError):
            compile_filter({"gt": ["flag", True]}, schema=schema)
        deep = {"not": {"not": {"not": {"eq": ["year", 2025]}}}}
        with self.assertRaises(FilterCompileError):
            compile_filter(deep, schema=schema, max_depth=3)

    def test_selectivity_estimation_with_stats_and_ranges(self) -> None:
        records = [{"tenant": "a" if i < 2 else "b", "score": i * 10} for i in range(10)]
        stats = estimate_stats_from_records(records)
        flt = compile_filter({"and": [{"eq": ["tenant", "a"]}, {"gte": ["score", 50]}]})
        sel = flt.estimate_selectivity(stats)
        self.assertGreater(sel, 0.0)
        self.assertLess(sel, 0.25)

        empty_stats_sel = flt.estimate_selectivity({"tenant": FieldStats(distinct_count=4)})
        self.assertGreater(empty_stats_sel, 0.0)

    def test_missing_field_on_record_returns_false(self) -> None:
        flt = compile_filter({"op": "lte", "field": "meta.priority", "value": 3})
        self.assertTrue(flt.matches({"meta": {"priority": 2}}))
        self.assertFalse(flt.matches({"meta": {}}))
        self.assertFalse(flt.matches({}))

    def test_cli_demo_json(self) -> None:
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = cli_main(["--demo", "--json"])
        self.assertEqual(code, 0)
        data = json.loads(buf.getvalue())
        self.assertEqual(data["matched_count"], 1)
        self.assertEqual(data["matched_records"][0]["id"], "r1")


if __name__ == "__main__":
    unittest.main()
