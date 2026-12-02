from fastapi import Body,  FastAPI, HTTPException

from api.schemas import (
    EdgeCreateRequest,
    GraphStateResponse,
    NodeCreateRequest,
    NodeResponse,
    SolveRequest,
)
from core.graph import CyclicDependencyError
from core.solver import IncrementalSolver
from storage.db import StorageManager


app = FastAPI(
    title="Task Weaver",
    description="Incremental DAG dependency resolver with cycle detection and SHA-256 caching.",
    version="1.0.0",
)

storage = StorageManager()
solver = IncrementalSolver(storage=storage)


@app.get(
    "/graph",
    response_model=GraphStateResponse,
    summary="Inspect Graph",
    description="Returns all nodes, edges, topological order, and cached outputs.",
)
def get_graph_state() -> GraphStateResponse:
    try:
        graph, _ = solver.build_graph()
        order = graph.topological_sort()
    except CyclicDependencyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    raw_nodes = storage.get_all_nodes()
    nodes = [
        NodeResponse(
            node_id=n["node_id"],
            operation=n["operation"],
            params=n["params"],
            updated_at=n["updated_at"],
            latest_output=solver.latest_outputs.get(n["node_id"]),
            latest_output_hash=solver.latest_output_hashes.get(n["node_id"]),
        )
        for n in raw_nodes
    ]

    return GraphStateResponse(
        nodes=nodes,
        edges=storage.get_all_edges(),
        topological_order=order,
        available_operations=solver.registry.available_operations(),
    )


@app.post(
    "/nodes",
    status_code=201,
    summary="Create or Update Node",
    description="Creates or updates a node with a typed operation.",
)
def upsert_node(payload: NodeCreateRequest) -> dict[str, str]:
    params = payload.model_dump(exclude={"node_id", "operation"})
    storage.upsert_node(
        node_id=payload.node_id,
        operation=payload.operation,
        params=params,
    )
    return {"status": "saved", "node_id": payload.node_id}


@app.post(
    "/edges",
    status_code=201,
    summary="Connect Two Nodes",
    description="Connects source_id -> target_id. Automatically registers any missing node as constant(0) and rejects cycles.",
)
def add_edge(payload: EdgeCreateRequest) -> dict[str, str]:
    existing_ids = {n["node_id"] for n in storage.get_all_nodes()}
    created_nodes: list[str] = []

    if payload.source_id not in existing_ids:
        storage.upsert_node(node_id=payload.source_id, operation="constant", params={"value": 0})
        created_nodes.append(payload.source_id)

    if payload.target_id not in existing_ids:
        storage.upsert_node(node_id=payload.target_id, operation="add", params={"offset": 0})
        created_nodes.append(payload.target_id)

    storage.add_edge(payload.source_id, payload.target_id)
    try:
        graph, _ = solver.build_graph()
        graph.validate_acyclic()
    except CyclicDependencyError as exc:
        storage.remove_edge(payload.source_id, payload.target_id)
        for node_id in created_nodes:
            storage.delete_node(node_id)
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    return {
        "status": "connected",
        "source_id": payload.source_id,
        "target_id": payload.target_id,
    }


@app.post(
    "/solve",
    summary="Execute Solve",
    description="Evaluates the graph in topological order using SHA-256 caching and early-cutoff propagation.",
)
def execute_solve(payload: SolveRequest | None = Body(default=None)) -> dict:
    try:
        target_nodes = payload.updated_nodes if payload and payload.updated_nodes else None
        return solver.solve(updated_nodes=target_nodes)
    except (CyclicDependencyError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

@app.get(
    "/runs",
    summary="List Execution Runs",
    description="Returns recent execution run summaries and cache savings.",
)
def list_runs(limit: int = 20) -> list[dict]:
    return storage.get_recent_runs(limit=limit)