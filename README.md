
```markdown
# Task Weaver

An incremental Directed Acyclic Graph (DAG) dependency resolver and constraint control plane built with Python, FastAPI, SQLite (WAL mode), and Streamlit.

## Architecture & Core Capabilities

- **Graph Math & Cycle Prevention (`core/graph.py`)**: Maintains bidirectional upstream/downstream adjacency maps, detects circular dependencies via Tarjan's Strongly Connected Components algorithm (`strong_connect`), computes deterministic topological execution order via Kahn's algorithm, and isolates minimal downstream subgraphs for incremental runs.
- **Content-Addressable Hashing (`core/hasher.py`)**: Computes canonical SHA-256 signatures combining each node's operation, parameters, and sorted upstream output hashes, alongside separate output hashes to support early-cutoff optimization.
- **Incremental Solver (`core/solver.py`)**: Evaluates nodes across four execution states (`RECOMPUTED`, `CACHE_HIT`, `EARLY_CUTOFF`, and `UNAFFECTED`), halting downstream propagation whenever a recomputed node produces an unchanged output hash.
- **SQLite WAL Persistence (`storage/db.py`)**: Stores graph topology, cached artifacts, execution runs, and per-node trace logs using Write-Ahead Logging and local machine timezone ISO-8601 timestamps.
- **FastAPI Control Plane (`api/main.py` & `api/schemas.py`)**: Exposes typed Pydantic discriminated unions for node operations (`constant`, `add`, `multiply`, `clamp`, `threshold_flag`, `format_summary`) and transactional edge creation with automatic cycle rollback.
- **Streamlit Dashboard (`ui/dashboard.py`)**: Displays execution stages as color-coded dependency cards, run metrics, cached node states, and historical run logs.

## Project Structure

```text
task_weaver/
├── api/
│   ├── __init__.py
│   ├── main.py
│   └── schemas.py
├── core/
│   ├── __init__.py
│   ├── graph.py
│   ├── hasher.py
│   └── solver.py
├── storage/
│   ├── __init__.py
│   └── db.py
├── ui/
│   └── dashboard.py
├── .gitignore
├── README.md
└── requirements.txt

```

## Running Locally

1. Install dependencies inside your virtual environment:
```bash
pip install -r requirements.txt

```


2. Start the FastAPI backend:
```bash
uvicorn api.main:app --reload

```


3. Launch the Streamlit dashboard in a second terminal:
```bash
streamlit run ui/dashboard.py

```