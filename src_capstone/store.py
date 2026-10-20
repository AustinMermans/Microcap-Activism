"""Raw item store keyed by ``run_id``, with content-hash dedup.

Items are written here verbatim before any model reads them (design rule 4).
In-memory for now; swap for SQLite/Parquet behind the same interface later.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from typing import Any

from src_capstone.schema import RawItem


def new_run_id() -> str:
    return uuid.uuid4().hex


def audit(event: str, run_id: str, **payload: Any) -> None:
    """AUDIT HOOK (placeholder).

    Every pipeline stage calls this with a stable event name. The full audit log
    (append-only, per run, includes gate reasons and model request/response IDs)
    will be implemented here. It must never receive API keys.
    """
    return None


class RunStore:
    def __init__(self) -> None:
        self._items: dict[str, dict[str, RawItem]] = defaultdict(dict)  # run -> hash -> item

    def add(self, item: RawItem) -> bool:
        """Store ``item``. Returns False if its content hash is already stored for the run."""
        bucket = self._items[item.run_id]
        if item.content_hash in bucket:
            audit("store.duplicate", item.run_id, item_id=item.item_id, url=item.url)
            return False
        bucket[item.content_hash] = item
        audit("store.add", item.run_id, item_id=item.item_id, url=item.url, venue=item.venue)
        return True

    def add_many(self, items: list[RawItem]) -> list[RawItem]:
        """Store items; return only the newly added ones, in input order."""
        return [item for item in items if self.add(item)]

    def items(self, run_id: str) -> list[RawItem]:
        return list(self._items.get(run_id, {}).values())

    def get(self, run_id: str, item_id: str) -> RawItem | None:
        return next((i for i in self.items(run_id) if i.item_id == item_id), None)


def store_node(state: dict, *, ctx) -> dict:
    stored = ctx.store.add_many(state.get("raw_items", []))
    audit("stage.store", ctx.run_id, received=len(state.get("raw_items", [])), kept=len(stored))
    return {"stored_items": stored}
