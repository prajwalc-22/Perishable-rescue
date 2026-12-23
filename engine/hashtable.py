"""Hash table with separate chaining, a hand-written hash function and resizing."""
from __future__ import annotations

from typing import Any, Iterator


class ChainedHashTable:
    """Maps keys (str / int / tuples of them) to values.

    * hash function : djb2 over the key's string form
    * collisions    : separate chaining (each bucket is a list of [key, value])
    * resizing      : doubles when load factor > max_load, so puts stay O(1) amortised
    """

    def __init__(self, capacity: int = 8, max_load: float = 0.75) -> None:
        self._buckets: list[list[list[Any]]] = [[] for _ in range(max(capacity, 2))]
        self._size = 0
        self._max_load = max_load
        self.resizes = 0

    # -- hashing -----------------------------------------------------------
    @staticmethod
    def hash_key(key: Any) -> int:
        text = "|".join(map(str, key)) if isinstance(key, tuple) else str(key)
        h = 5381
        for ch in text:
            h = ((h << 5) + h + ord(ch)) & 0xFFFFFFFF
        return h

    def _bucket(self, key: Any) -> list[list[Any]]:
        return self._buckets[self.hash_key(key) % len(self._buckets)]

    # -- core operations ---------------------------------------------------
    def put(self, key: Any, value: Any) -> None:
        bucket = self._bucket(key)
        for entry in bucket:
            if entry[0] == key:
                entry[1] = value
                return
        bucket.append([key, value])
        self._size += 1
        if self._size / len(self._buckets) > self._max_load:
            self._resize()

    def get(self, key: Any, default: Any = None) -> Any:
        for k, v in self._bucket(key):
            if k == key:
                return v
        return default

    def remove(self, key: Any) -> bool:
        bucket = self._bucket(key)
        for i, entry in enumerate(bucket):
            if entry[0] == key:
                del bucket[i]
                self._size -= 1
                return True
        return False

    def append(self, key: Any, item: Any) -> None:
        """Treat the value as a list and add an item to it."""
        bucket = self._bucket(key)
        for entry in bucket:
            if entry[0] == key:
                entry[1].append(item)
                return
        self.put(key, [item])

    def __contains__(self, key: Any) -> bool:
        return any(k == key for k, _ in self._bucket(key))

    def __len__(self) -> int:
        return self._size

    def items(self) -> Iterator[tuple[Any, Any]]:
        for bucket in self._buckets:
            for k, v in bucket:
                yield k, v

    def keys(self) -> Iterator[Any]:
        return (k for k, _ in self.items())

    # -- internals / diagnostics -------------------------------------------
    def _resize(self) -> None:
        old = self._buckets
        self._buckets = [[] for _ in range(len(old) * 2)]
        self.resizes += 1
        for bucket in old:
            for k, v in bucket:
                self._bucket(k).append([k, v])

    def stats(self) -> dict:
        lengths = [len(b) for b in self._buckets]
        return {
            "size": self._size,
            "buckets": len(self._buckets),
            "load_factor": round(self._size / len(self._buckets), 3),
            "collisions": sum(n - 1 for n in lengths if n > 1),   # entries sharing a bucket
            "longest_chain": max(lengths),
            "resizes": self.resizes,
        }
