"""Weighted directed graph (adjacency lists)."""
from __future__ import annotations


class Graph:
    """Directed graph with positive integer edge weights (transit minutes)."""

    def __init__(self) -> None:
        self._adj: dict[int, list[tuple[int, int]]] = {}

    def add_node(self, node: int) -> None:
        self._adj.setdefault(node, [])

    def add_edge(self, u: int, v: int, weight: int) -> None:
        if weight <= 0:
            raise ValueError(f"edge weight must be positive, got {weight}")
        self.add_node(u)
        self.add_node(v)
        self._adj[u].append((v, weight))

    def neighbors(self, u: int) -> list[tuple[int, int]]:
        return self._adj.get(u, [])

    def nodes(self) -> list[int]:
        return sorted(self._adj)

    def edges(self) -> list[tuple[int, int, int]]:
        return [(u, v, w) for u in sorted(self._adj) for v, w in self._adj[u]]

    def __len__(self) -> int:
        return len(self._adj)

    @classmethod
    def from_edges(cls, edges, nodes=()) -> "Graph":
        g = cls()
        for n in nodes:
            g.add_node(n)
        for u, v, w in edges:
            g.add_edge(u, v, w)
        return g
