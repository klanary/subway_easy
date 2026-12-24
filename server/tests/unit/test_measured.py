"""실측 결과물 조회(설계 2026-11-17 §4.3). 픽스처는 실제 형식을 줄인 것이다."""

import json
from datetime import date, datetime

import pytest

from app.core.clock import KST
from app.services.measured import MeasuredData
from ml.publish import server_b1, server_b2
from tests.helpers import FIXTURES_DIR


def at(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=KST)


def load(name: str) -> dict:
    return json.loads((FIXTURES_DIR / "measured" / name).read_text(encoding="utf-8"))


@pytest.fixture
def data() -> MeasuredData:
    return MeasuredData.from_artifacts(
        server_b1(load("b1_small.json")), server_b2(load("b2_small.json"))
    )


def test_hop_seconds_prefers_hour_then_day_then_all(data):
    args = ("경의중앙선", "하행", "공덕", "서강대")
    assert data.hop_seconds(*args, express=False, at=at("2026-11-18T08:30")) == 340
    assert data.hop_seconds(*args, express=False, at=at("2026-11-18T10:00")) == 350
    assert data.hop_seconds(*args, express=False, at=at("2026-11-21T10:00")) == 360
    assert data.hop_seconds(*args, express=True, at=at("2026-11-18T08:30")) is None


def test_as_of_is_read(data):
    assert data.as_of == date(2026, 11, 17)
