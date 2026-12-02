from collections import deque
from dataclasses import dataclass, field


class CyclicDependencyError(Exception):
    def __init__(self, cycles: list[list[str]]):
        self.cycles = cycles
        formatted = " ; ".join(" -> ".join(c + [c[0]]) for c in cycles)
        super().__init__(f"Cyclic dependency detected: {formatted}")


@dataclass
class DependencyGraph:
    upstream: dict[str, set[str]] = field(default_factory=dict)
    downstream: dict[str, set[str]] = field(default_factory=dict)

    def add_node(self, node_id: str) -> None:
        self.upstream.setdefault(node_id, set())
        self.downstream.setdefault(node_id, set())

    def add_edge(self, source: str, target: str) -> None:
        self.add_node(source)
        self.add_node(target)
        if source == target:
            raise CyclicDependencyError([[source]])
        self.downstream[source].add(target)
        self.upstream[target].add(source)

    def remove_edge(self, source: str, target: str) -> None:
        if source in self.downstream:
            self.downstream[source].discard(target)
        if target in self.upstream:
            self.upstream[target].discard(source)

    def find_cycles(self) -> list[list[str]]:
        index_counter = 0
        indices: dict[str, int] = {}
        lowlink: dict[str, int] = {}
        stack: list[str] = []
        on_stack: set[str] = set()
        cycles: list[list[str]] = []

        def strong_connect(node: str) -> None:
            nonlocal index_counter
            indices[node] = index_counter
            lowlink[node] = index_counter
            index_counter += 1
            stack.append(node)
            on_stack.add(node)

            for neighbor in sorted(self.downstream.get(node, set())):
                if neighbor not in indices:
                    strong_connect(neighbor)
                    lowlink[node] = min(lowlink[node], lowlink[neighbor])
                elif neighbor in on_stack:
                    lowlink[node] = min(lowlink[node], indices[neighbor])

            if lowlink[node] == indices[node]:
                scc: list[str] = []
                while True:
                    w = stack.pop()
                    on_stack.remove(w)
                    scc.append(w)
                    if w == node:
                        break
                if len(scc) > 1:
                    scc.reverse()
                    cycles.append(scc)

        for node in sorted(self.downstream.keys()):
            if node not in indices:
                strong_connect(node)

        return cycles

    def validate_acyclic(self) -> None:
        cycles = self.find_cycles()
        if cycles:
            raise CyclicDependencyError(cycles)

    def topological_sort(self) -> list[str]:
        self.validate_acyclic()
        in_degree = {node: len(sources) for node, sources in self.upstream.items()}
        queue = deque(sorted(node for node, deg in in_degree.items() if deg == 0))
        order: list[str] = []

        while queue:
            current = queue.popleft()
            order.append(current)
            for dependent_node in sorted(self.downstream.get(current, set())):
                in_degree[dependent_node] -= 1
                if in_degree[dependent_node] == 0:
                    queue.append(dependent_node)

        return order

    def get_affected_subgraph(self, changed_nodes: list[str]) -> list[str]:
        self.validate_acyclic()
        starting_nodes = [n for n in changed_nodes if n in self.downstream]
        visited: set[str] = set(starting_nodes)
        queue = deque(starting_nodes)

        while queue:
            current = queue.popleft()
            for dependent_node in self.downstream.get(current, set()):
                if dependent_node not in visited:
                    visited.add(dependent_node)
                    queue.append(dependent_node)

        full_order = self.topological_sort()
        return [node for node in full_order if node in visited]