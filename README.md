# Vector Metadata Filter Compiler ⚡

<p align="center">
  <img src="assets/architecture.svg" alt="Vector Metadata Filter Compiler Architecture" width="100%">
</p>

<p align="center">
  <a href="https://github.com/ejajmahmud/vector-metadata-filter-compiler/releases"><img src="https://img.shields.io/github/v/release/ejajmahmud/vector-metadata-filter-compiler?color=blue&label=version" alt="GitHub release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg" alt="License: MIT"></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/python-3.9+-3776AB.svg?style=flat&logo=python&logoColor=white" alt="Python 3.9+"></a>
  <a href="https://github.com/ejajmahmud/vector-metadata-filter-compiler/actions"><img src="https://img.shields.io/badge/tests-passing-brightgreen.svg" alt="Tests"></a>
</p>

**Vector Metadata Filter Compiler** is a production-ready developer tool and connector: Compiles boolean metadata filter DSLs into validated ASTs, rejects unknown fields or unsafe operators, evaluates records, and estimates selectivity.

---

## 🚀 Problem Statement

Agent-generated metadata filters in hybrid vector queries often reference non-existent schema fields, smuggle unsafe operators like $where or arbitrary regexes, and lack selectivity estimates needed to choose pre-filtering vs post-filtering.

---

## ⚡ Architecture Flow

```mermaid
flowchart LR
    DSL["JSON Boolean Filter DSL"] --> Parse["Recursive AST Parser + Depth Guard"]
    Schema["FieldSchema Registry"] --> Val["Field, Operator & Type Validator"]
    Parse --> Val
    Val --> Eval["Compiled Record Matcher"]
    Val --> SQL["Canonical SQL WHERE Emitter"]
    Val --> Sel["Selectivity Estimator (NDV/Range)"]
    Stats["Collection Stats"] --> Sel
```

---

## 📊 Performance Benchmarks

| Metric | Unvalidated Dict Pass-Through | Ad-Hoc `if/else` Filter | Filter Compiler | Improvement |
|---|---|---|---|---|
| Field & Operator Safety | Allows `$where` / typos | Partial checks | Strict allowlist + schema | **Blocks unsafe / invalid queries** |
| Pre vs Post Filter Planning | Blind heuristic | Unmeasured | Analytical selectivity [0,1] | **Informed index query plan** |
| Nested Boolean Composition | Flat AND only | Hardcoded | Arbitrary `and`/`or`/`not` AST | **Full expressive query power** |

---

## 🛠️ Installation & Quickstart

```bash
pip install vector_metadata_filter_compiler
```

### Python API

```python
from vector_metadata_filter_compiler import FieldSchema, compile_filter

schema = {"tenant": FieldSchema("tenant", "str"), "year": FieldSchema("year", "int"), "tags": FieldSchema("tags", "list")}
flt = compile_filter({"and": [{"eq": ["tenant", "acme"]}, {"gte": ["year", 2024]}, {"contains": ["tags", "security"]}]}, schema=schema)
print(flt.matches({"tenant": "acme", "year": 2025, "tags": ["rag", "security"]}), flt.to_sql_where())
```

### CLI Usage

```bash
vector-metadata-filter-compiler --help
```

---

## 📄 License

MIT License © 2026 Ejaj Mahmud
