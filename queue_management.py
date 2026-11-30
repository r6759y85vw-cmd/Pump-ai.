"""Small queue helpers for keeping live token analysis focused on fresh candidates."""
from __future__ import annotations

import asyncio
from typing import TypeVar

T = TypeVar("T")


def enqueue_latest(queue: asyncio.Queue[T], item: T) -> bool:
    """Enqueue item, dropping the oldest waiting item when the bounded queue is full.

    Returns True when an older queued item was dropped. Items already being
    processed are never interrupted. This favors fresh launches over stale
    backlog while preserving asyncio.Queue task accounting.
    """
    dropped = False
    if queue.full():
        try:
            queue.get_nowait()
        except asyncio.QueueEmpty:
            # A consumer may have freed a slot between full() and get_nowait().
            pass
        else:
            queue.task_done()
            dropped = True

    try:
        queue.put_nowait(item)
    except asyncio.QueueFull:
        # Defensive fallback for unexpected concurrent queue mutation.
        return dropped or True
    return dropped
