from dataclasses import dataclass
import time
from typing import Any, Callable
import uuid

from core.graph import DependencyGraph
from core.hasher import compute_node_signature, hash_value
from storage.db import StorageManager


OperationFunc = Callable[[dict[str, Any], dict[str, Any]], Any]


@dataclass
class NodeExecutionResult:
    node_id: str
    status: str
    signature: str
    output: Any
    output_hash: str
    duration_ms: float


class OperationRegistry:
    def __init__(self) -> None:
        self._handlers: dict[str, OperationFunc] = {}
        self._register_defaults()

    def register(self, name: str, func: OperationFunc) -> None:
        self._handlers[name] = func

    def get(self, name: str) -> OperationFunc:
        if name not in self._handlers:
            raise ValueError(f"Unsupported operation: {name}")
        return self._handlers[name]

    def available_operations(self) -> list[str]:
        return sorted(self._handlers.keys())

    def _register_defaults(self) -> None:
        self.register("constant", lambda params, inputs: params.get("value", 0))
        self.register(
            "add",
            lambda params, inputs: sum(inputs.values()) + params.get("offset", 0),
        )
        self.register(
            "multiply",
            lambda params, inputs: self._product(inputs.values()) * params.get("factor", 1),
        )
        self.register(
            "clamp",
            lambda params, inputs: max(
                params.get("min_val", float("-inf")),
                min(params.get("max_val", float("inf")), sum(inputs.values())),
            ),
        )
        self.register(
            "threshold_flag",
            lambda params, inputs: sum(inputs.values()) >= params.get("threshold", 0),
        )
        self.register(
            "format_summary",
            lambda params, inputs: {
                "label": params.get("label", "result"),
                "inputs": dict(sorted(inputs.items())),
                "total": sum(v for v in inputs.values() if isinstance(v, (int, float))),
            },
        )

    @staticmethod
    def _product(values: Any) -> float | int:
        result: float | int = 1
        for val in values:
            result *= val
        return result


class IncrementalSolver:
    def __init__(
        self,
        storage: StorageManager,
        registry: OperationRegistry | None = None,
    ) -> None:
        self.storage = storage
        self.registry = registry or OperationRegistry()
        self.latest_outputs: dict[str, Any] = {}
        self.latest_output_hashes: dict[str, str] = {}

    def build_graph(self) -> tuple[DependencyGraph, dict[str, dict[str, Any]]]:
        graph = DependencyGraph()
        node_records: dict[str, dict[str, Any]] = {}

        for node in self.storage.get_all_nodes():
            node_id = node["node_id"]
            graph.add_node(node_id)
            node_records[node_id] = node

        for source_id, target_id in self.storage.get_all_edges():
            graph.add_edge(source_id, target_id)

        graph.validate_acyclic()
        return graph, node_records

    def plan(self, updated_nodes: list[str] | None = None) -> dict[str, Any]:
        graph, node_records = self.build_graph()
        full_order = graph.topological_sort()

        if updated_nodes:
            affected = set(graph.get_affected_subgraph(updated_nodes))
        else:
            affected = set(full_order)

        plan_steps: list[dict[str, Any]] = []
        for node_id in full_order:
            node = node_records[node_id]
            source_nodes = sorted(graph.upstream.get(node_id, set()))
            has_source_hashes = all(s in self.latest_output_hashes for s in source_nodes)

            if node_id not in affected and has_source_hashes:
                predicted_status = "UNAFFECTED"
            elif has_source_hashes:
                source_hashes = {s: self.latest_output_hashes[s] for s in source_nodes}
                sig = compute_node_signature(
                    node_id=node_id,
                    operation=node["operation"],
                    params=node["params"],
                    source_output_hashes=source_hashes,
                )
                cached = self.storage.get_cached_artifact(sig)
                predicted_status = "CACHE_HIT" if cached else "RECOMPUTE"
            else:
                predicted_status = "RECOMPUTE"

            plan_steps.append(
                {
                    "node_id": node_id,
                    "operation": node["operation"],
                    "source_nodes": source_nodes,
                    "predicted_status": predicted_status,
                }
            )

        return {
            "mode": "dry_run_preview",
            "execution_order": full_order,
            "updated_nodes": updated_nodes or full_order,
            "steps": plan_steps,
        }

    def solve(self, updated_nodes: list[str] | None = None) -> dict[str, Any]:
        graph, node_records = self.build_graph()
        full_order = graph.topological_sort()

        if updated_nodes:
            dirty_candidates = set(graph.get_affected_subgraph(updated_nodes))
        else:
            dirty_candidates = set(full_order)

        run_id = f"run_{uuid.uuid4().hex[:10]}"
        self.storage.create_run(run_id, updated_nodes or full_order)

        recomputed_count = 0
        cache_hit_count = 0
        cutoff_count = 0
        results: list[NodeExecutionResult] = []

        for node_id in full_order:
            start_time = time.perf_counter()
            node = node_records[node_id]
            source_nodes = sorted(graph.upstream.get(node_id, set()))

            source_hashes = {
                s: self.latest_output_hashes[s]
                for s in source_nodes
                if s in self.latest_output_hashes
            }
            signature = compute_node_signature(
                node_id=node_id,
                operation=node["operation"],
                params=node["params"],
                source_output_hashes=source_hashes,
            )

            previous_output_hash = self.latest_output_hashes.get(node_id)

            if node_id not in dirty_candidates and previous_output_hash is not None:
                status = "UNAFFECTED"
                output = self.latest_outputs[node_id]
                output_hash = previous_output_hash
                cache_hit_count += 1
            else:
                cached = self.storage.get_cached_artifact(signature)
                if cached is not None:
                    status = "CACHE_HIT"
                    output = cached["output"]
                    output_hash = cached["output_hash"]
                    cache_hit_count += 1
                else:
                    handler = self.registry.get(node["operation"])
                    source_inputs = {s: self.latest_outputs[s] for s in source_nodes}
                    output = handler(node["params"], source_inputs)
                    output_hash = hash_value(output)

                    self.storage.save_cached_artifact(
                        signature=signature,
                        node_id=node_id,
                        output=output,
                        output_hash=output_hash,
                    )

                    if (
                        previous_output_hash is not None
                        and output_hash == previous_output_hash
                    ):
                        status = "EARLY_CUTOFF"
                        cutoff_count += 1
                    else:
                        status = "RECOMPUTED"
                        recomputed_count += 1

            self.latest_outputs[node_id] = output
            self.latest_output_hashes[node_id] = output_hash

            duration_ms = (time.perf_counter() - start_time) * 1000.0
            self.storage.record_trace(
                run_id=run_id,
                node_id=node_id,
                status=status,
                signature=signature,
                output_hash=output_hash,
                duration_ms=duration_ms,
            )

            results.append(
                NodeExecutionResult(
                    node_id=node_id,
                    status=status,
                    signature=signature,
                    output=output,
                    output_hash=output_hash,
                    duration_ms=round(duration_ms, 3),
                )
            )

        self.storage.finalize_run(
            run_id=run_id,
            total_nodes=len(full_order),
            recomputed_count=recomputed_count,
            cache_hit_count=cache_hit_count,
            cutoff_count=cutoff_count,
        )

        return {
            "run_id": run_id,
            "total_nodes": len(full_order),
            "recomputed_count": recomputed_count,
            "cache_hit_count": cache_hit_count,
            "cutoff_count": cutoff_count,
            "results": [
                {
                    "node_id": r.node_id,
                    "status": r.status,
                    "signature": r.signature,
                    "output": r.output,
                    "output_hash": r.output_hash,
                    "duration_ms": r.duration_ms,
                }
                for r in results
            ],
        }