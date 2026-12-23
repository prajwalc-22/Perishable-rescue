"""Dijkstra's shortest path with a binary min-heap (heapq), written from scratch."""
from __future__ import annotations

import heapq
import math

from .graph import Graph


def dijkstra(graph: Graph, source: int) -> tuple[dict[int, float], dict[int, int]]:
    """Single-source shortest paths. O((V + E) log V).

    Returns (dist, prev): dist[n] is math.inf when n is unreachable.
    """
    dist = {n: math.inf for n in graph.nodes()}
    if source not in dist:
        raise KeyError(f"unknown node {source}")
    prev: dict[int, int] = {}
    dist[source] = 0
    heap = [(0, source)]
    while heap:
        d, u = heapq.heappop(heap)
        if d > dist[u]:          # stale heap entry (lazy deletion)
            continue
        for v, w in graph.neighbors(u):
            nd = d + w
            if nd < dist[v]:
                dist[v] = nd
                prev[v] = u
                heapq.heappush(heap, (nd, v))
    return dist, prev


def reconstruct_path(prev: dict[int, int], source: int, target: int) -> list[int]:
    if target != source and target not in prev:
        return []
    path = [target]
    while path[-1] != source:
        path.append(prev[path[-1]])
    path.reverse()
    return path


def shortest_path(graph: Graph, source: int, target: int) -> tuple[float, list[int]]:
    """(minutes, path) or (inf, []) when unreachable."""
    dist, prev = dijkstra(graph, source)
    if math.isinf(dist.get(target, math.inf)):
        return math.inf, []
    return dist[target], reconstruct_path(prev, source, target)
