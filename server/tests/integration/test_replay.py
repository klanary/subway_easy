"""전 역 재생: 녹화한 순간에 모든 역이 보일 열차가 기준과 같은지(도구와 뜻은 tests/replay.py)."""

import difflib

import pytest

from tests.replay import baseline_path, recordings, replay

SHOWN = 40


def test_there_are_recordings():
    assert recordings()


@pytest.mark.parametrize("name", recordings())
async def test_every_station_answers_as_before(name):
    before = baseline_path(name).read_text(encoding="utf-8").splitlines()
    after = await replay(name)
    if after == before:
        return
    changed = [
        x
        for x in difflib.unified_diff(before, after, lineterm="", n=0)
        if x[0] in "+-" and x[:3] not in ("+++", "---")
    ]
    pytest.fail(
        f"{name}: {len(changed)}줄이 바뀌었습니다. 뜻한 변화면 server/에서 "
        "`python -m tests.replay --update`를 돌리고 git diff로 확인합니다.\n"
        + "\n".join(changed[:SHOWN]),
        pytrace=False,
    )
