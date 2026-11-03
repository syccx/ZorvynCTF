from __future__ import annotations

import random

from cairn.dispatcher.config import WorkerConfig


def choose_worker(
    candidates: list[WorkerConfig],
    running_counts: dict[str, int],
    category: str | None = None,
) -> list[WorkerConfig]:
    """Order candidate workers for a dispatch decision.

    Sorting key (ascending): category affinity tier, then the original
    priority -> running count -> random order. Affinity tiers:
    0 = worker tagged with the project's category, 1 = generalist
    (declares no categories), 2 = specialist of other categories. Nothing
    is ever excluded: a mismatched specialist can still take the task when
    no better worker is available.
    """
    grouped = sorted(
        candidates,
        key=lambda worker: (
            _category_affinity(worker, category),
            worker.priority,
            running_counts.get(worker.name, 0),
            random.random(),
        ),
    )
    return grouped


def _category_affinity(worker: WorkerConfig, category: str | None) -> int:
    if category is None or not worker.categories:
        return 1
    return 0 if category in worker.categories else 2
