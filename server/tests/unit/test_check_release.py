"""VM이 통째로 멈춘 것을 밖에서 알아채는 `scripts.check_release`(GitHub Actions가 매일 돌린다)."""

from datetime import datetime

from app.core.clock import KST
from scripts.check_release import problem

NOW = datetime(2026, 12, 24, 8, 17, tzinfo=KST)


def test_fresh_release_is_fine():
    assert problem({"built_at": "2026-12-24T03:30:04+09:00"}, NOW) is None


def test_one_missed_night_is_told():
    said = problem({"built_at": "2026-12-23T03:30:04+09:00"}, NOW)
    assert said is not None and "2026-12-23 03:30" in said and "29시간" in said


def test_unreadable_manifest_is_told():
    for broken in ({}, {"built_at": "어제"}, {"built_at": "2026-12-24T03:30:04"}, [], None):
        assert problem(broken, NOW) is not None
