"""Byte-bounded, least-recently-used in-memory cache."""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from typing import Generic, TypeVar

K = TypeVar("K")
V = TypeVar("V")


@dataclass(slots=True)
class _Entry(Generic[V]):
    value: V
    size: int


class ImageCache(Generic[K, V]):
    def __init__(self, max_bytes: int, *, size_of: Callable[[V], int] | None = None) -> None:
        if max_bytes <= 0:
            raise ValueError("max_bytes must be positive")
        self.max_bytes = max_bytes
        self._size_of = size_of or self._default_size
        self._entries: OrderedDict[K, _Entry[V]] = OrderedDict()
        self.current_bytes = 0

    def get(self, key: K) -> V | None:
        entry = self._entries.get(key)
        if entry is None:
            return None
        self._entries.move_to_end(key)
        return entry.value

    def put(self, key: K, value: V) -> bool:
        size = int(self._size_of(value))
        if size < 0:
            raise ValueError("cached value size cannot be negative")
        old = self._entries.pop(key, None)
        if old:
            self.current_bytes -= old.size
        if size > self.max_bytes:
            return False
        self._entries[key] = _Entry(value, size)
        self.current_bytes += size
        while self.current_bytes > self.max_bytes:
            _, evicted = self._entries.popitem(last=False)
            self.current_bytes -= evicted.size
        return True

    def clear(self) -> None:
        self._entries.clear()
        self.current_bytes = 0

    def __len__(self) -> int:
        return len(self._entries)

    @staticmethod
    def _default_size(value: V) -> int:
        if hasattr(value, "nbytes"):
            return int(value.nbytes)  # type: ignore[union-attr]
        if hasattr(value, "size") and hasattr(value, "getbands"):
            width, height = value.size  # type: ignore[union-attr]
            return int(width * height * len(value.getbands()))  # type: ignore[union-attr]
        if isinstance(value, (bytes, bytearray, memoryview)):
            return len(value)
        raise TypeError("size_of is required for this value type")
