"""Reciprocal rank fusion (RRF): merge ranked lists into one ranking.

Each list (one per query and search method) ranks jobs. A job earns
1 / (K + rank) from every list it appears in; the totals decide the order.
Ranks, not raw scores, are combined: cosine similarity and keyword scores
are on different scales, but "3rd place" means the same in both. K = 60 is
the usual choice; it keeps one first place from outweighing many good ranks.
"""

import uuid
from collections import defaultdict
from dataclasses import dataclass

K = 60


@dataclass(frozen=True)
class Hit:
    """One search result: a chunk of a job, found by one query."""

    job_id: uuid.UUID
    chunk_id: uuid.UUID
    query: str  # the query's text, for showing why a job matched
    method: str  # "vector" or "keyword"


def fuse(ranked_lists: list[list[Hit]]) -> list[tuple[uuid.UUID, float, list[Hit]]]:
    """(job_id, score, evidence) by score, best first. Within a list a job
    counts once, at its best-ranked chunk; evidence is those best hits,
    strongest contribution first."""
    scores: dict[uuid.UUID, float] = defaultdict(float)
    evidence: dict[uuid.UUID, list[tuple[float, Hit]]] = defaultdict(list)
    for hits in ranked_lists:
        seen: set[uuid.UUID] = set()
        for hit in hits:
            if hit.job_id in seen:
                continue  # a job's later chunks in the same list add nothing
            seen.add(hit.job_id)
            contribution = 1 / (K + len(seen))  # len(seen) is the job's rank, from 1
            scores[hit.job_id] += contribution
            evidence[hit.job_id].append((contribution, hit))
    ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
    return [
        (job_id, score, [hit for _, hit in sorted(evidence[job_id], key=lambda e: -e[0])])
        for job_id, score in ranked
    ]
