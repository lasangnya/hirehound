import uuid

import pytest

from api.matching.fusion import Hit, K, fuse

A, B, C = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()


def hits(*job_ids: uuid.UUID, query: str = "q") -> list[Hit]:
    return [Hit(job_id, uuid.uuid4(), query, "vector") for job_id in job_ids]


def test_a_job_ranked_well_in_several_lists_beats_one_first_place() -> None:
    fused = fuse([hits(A, B), hits(C, B), hits(B)])

    assert [job_id for job_id, _, _ in fused][0] == B
    assert fused[0][1] == pytest.approx(1 / (K + 2) + 1 / (K + 2) + 1 / (K + 1))


def test_a_job_counts_once_per_list_at_its_best_chunk() -> None:
    fused = dict((job_id, score) for job_id, score, _ in fuse([hits(A, A, A, B)]))

    assert fused[A] == pytest.approx(1 / (K + 1))
    assert fused[B] == pytest.approx(1 / (K + 2))  # A's extra chunks don't push B down


def test_evidence_is_strongest_first() -> None:
    fused = fuse([hits(B, A, query="weak"), hits(A, query="strong")])
    evidence = next(evidence for job_id, _, evidence in fused if job_id == A)

    assert [hit.query for hit in evidence] == ["strong", "weak"]


def test_nothing_in_nothing_out() -> None:
    assert fuse([]) == []
    assert fuse([[]]) == []
