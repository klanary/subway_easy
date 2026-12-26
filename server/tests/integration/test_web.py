import json
import re
import shutil
import struct
import subprocess
from pathlib import Path
from typing import get_args

import httpx
import pytest

from app.models.schemas import ArrivalGroup, Train

PAGE = Path(__file__).parents[2] / "app" / "web" / "index.html"


async def test_home_page_is_served(client):
    r = await client.get("/")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/html")
    assert "지금출발" in r.text
    # 페이지가 부르는 API 경로가 서버에 있어야 한다.
    assert "/v1/stations/search" in r.text
    assert "/arrivals" in r.text
    assert "/v1/accuracy" in r.text


async def test_logo_is_served(client):
    r = await client.get("/logo.png")
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/png"
    assert r.content[:8] == b"\x89PNG\r\n\x1a\n"


async def test_shared_link_shows_a_preview(client):
    """메신저에 주소를 붙이면 제목·설명·그림이 보인다. 그림은 절대 주소여야 읽는다."""
    page = (await client.get("/")).text
    tags = dict(re.findall(r'<meta property="og:([\w:]+)" content="([^"]+)">', page))
    assert "지금출발" in tags["title"] and tags["description"]
    image = httpx.URL(tags["image"])
    assert image.scheme == "https" and image.host == httpx.URL(tags["url"]).host
    r = await client.get(image.path)
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    size = struct.unpack(">II", r.content[16:24])  # PNG 머리의 너비와 높이
    assert size == (int(tags["image:width"]), int(tags["image:height"])) == (1200, 630)
    assert len(r.content) < 300_000


def run_js(part: str, script: str) -> dict:
    """페이지에서 `// <part>` 사이의 코드만 떼어 node로 돌린다. `CODE` 자리에 그 코드가 들어간다."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("node가 없습니다")
    page = PAGE.read_text(encoding="utf-8")
    code = re.search(rf"// <{part}>\n(.*?)// </{part}>", page, re.S).group(1)
    done = subprocess.run(
        [node, "-"], input=script.replace("CODE", code), capture_output=True, text=True,
        encoding="utf-8", timeout=30,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def run_api(answers: list, *, wanted_until: int = 99) -> dict:
    """페이지의 `api()`를 돌린다. `answers`는 차례로 오는 (상태 코드, 본문). 0은 끊긴 인터넷이다."""
    script = f"""
const answers = {json.dumps(answers)};
let calls = 0, waits = [], notes = 0;
globalThis.setTimeout = (f, ms) => {{ waits.push(ms); queueMicrotask(f); }};
globalThis.fetch = async () => {{
  const [status, body] = answers[Math.min(calls++, answers.length - 1)];
  if (status === 0) throw new TypeError("Failed to fetch");
  return new Response(body, {{ status }});
}};
CODE
api("/x", {{ wanted: () => calls < {wanted_until}, onWaking: () => notes++ }})
  .then((data) => ({{ data }}), (e) => ({{ error: e.message }}))
  .then((r) => console.log(JSON.stringify({{ ...r, calls, waits, notes }})));
"""
    return run_js("api", script)


SERVER_PROBLEM = "서버에 문제가 생겼어요. 잠시 후 다시 시도해 주세요."


def test_page_asks_again_while_the_server_wakes_up():
    # Render 앞단은 서버가 깨어나는 동안 제 화면(HTML)으로 429·502·503을 준다.
    got = run_api([(429, "<html>"), (503, "<html>"), (200, '{"ok": 1}')])
    assert got == {"data": {"ok": 1}, "calls": 3, "waits": [5000, 10000], "notes": 2}


def test_page_says_what_our_server_said_and_does_not_ask_again():
    # 우리 서버가 스스로 낸 오류는 본문에 error가 있다. 다시 물어도 같으므로 바로 알린다.
    body = json.dumps({"error": {"code": "NOT_FOUND", "message": "역 정보를 찾을 수 없어요."}})
    for status in (404, 503):
        got = run_api([(status, body)])
        assert got == {"error": "역 정보를 찾을 수 없어요.", "calls": 1, "waits": [], "notes": 0}


def test_page_says_why_it_could_not_ask():
    assert run_api([(404, "<html>")])["error"] == SERVER_PROBLEM
    got = run_api([(0, "")])
    assert got == {"error": "인터넷에 연결되어 있지 않아요.", "calls": 1, "waits": [], "notes": 0}


def test_page_gives_up_after_two_and_a_half_minutes():
    got = run_api([(503, "<html>")])
    assert got["error"] == SERVER_PROBLEM and got["calls"] == 10 and sum(got["waits"]) == 150_000


def test_page_stops_asking_when_another_station_is_opened():
    assert run_api([(503, "<html>")], wanted_until=3)["calls"] == 3


def view(expression: str) -> object:
    return run_js("view", f"CODE\nconsole.log(JSON.stringify({expression}));")


def test_page_says_the_same_time_as_the_app():
    """앱의 formatRemaining과 같다. 분을 올리면 곧 올 열차가 늦게 보여 놓친다(제품 원칙 3)."""
    seconds = [None, 0, 59, 60, 179, 3599, 3600, 3725]
    said = view(f"{json.dumps(seconds)}.map(whenText)")
    assert said == ["정보 없음", "곧 도착", "곧 도착", "1분", "2분", "59분", "1시간", "1시간 2분"]


def test_page_calls_stations_what_the_app_calls_them():
    names = view('["서울", "시청", "신촌(경의중앙선)"].map(nameOf)')
    assert names == ["서울역", "시청", "신촌"]


def test_page_names_the_basis_of_each_train():
    """실시간 방향에도 시간표로 메운 열차가 섞인다. 방향에 적힌 말과 다르면 열차에 따로 적는다."""
    said = view(
        '["realtime", "position", "timetable", "measured"].map((b) => basisTag(b, "realtime"))'
    )
    assert said == ["", "위치 계산", "시간표", "운행 기록"]
    assert view('basisTag("timetable", "timetable")') == ""


def test_page_keeps_the_trains_when_the_next_answer_fails():
    """디자인 원칙 5: 늦어진 정보는 지우지 않는다. 그새 지난 시간을 빼고, 떠난 열차는 지운다."""
    trains = [{"remainingSec": s} for s in (30, 180, None)]
    data = {"stale": False, "groups": [{"line": "1호선", "trains": trains}]}
    kept = view(f"aged({json.dumps(data)}, 61)")
    assert kept["stale"] is True
    assert [t["remainingSec"] for t in kept["groups"][0]["trains"]] == [119]
    assert view(f"aged({json.dumps(data)}, 181)") is None


ANDROID_UI = PAGE.parents[3] / "android/app/src/main/java/io/github/klanary/jigeumchulbal/ui"


def test_page_uses_the_colors_of_the_app():
    """디자인 원칙: 웹은 앱과 같은 모습의 맛보기다."""
    page = PAGE.read_text(encoding="utf-8")
    light, dark = re.findall(r":root \{(.*?)\}", page, re.S)
    palette = (ANDROID_UI / "theme/Palette.kt").read_text(encoding="utf-8")
    app_light, app_dark = palette.split("private val DarkSurface")
    names = {
        "bg": "background", "ink": "onBackground", "sub": "onSurfaceVariant",
        "brand": "primary", "on-brand": "onPrimary", "basis": "tertiary",
        "last": "error", "on-last": "onError",
        "card": "Surface", "edge": "Outline", "line": "Divider",
    }  # fmt: skip
    app_dark = "private val DarkSurface" + app_dark
    for web, app in ((light, app_light), (dark, app_dark)):
        ours = dict(re.findall(r"--([\w-]+): #(\w{6});", web))
        assert set(ours) == set(names)
        for css, kotlin in names.items():
            theirs = re.search(rf"(?:\b|Light|Dark){kotlin} = Color\(0xFF(\w{{6}})\)", app).group(1)
            assert ours[css].lower() == theirs.lower(), css


def test_page_uses_the_words_of_the_app():
    """디자인 원칙 8: 같은 뜻에는 같은 말을 쓴다."""
    page = PAGE.read_text(encoding="utf-8")
    kotlin = (ANDROID_UI / "common/Copy.kt").read_text(encoding="utf-8")
    copy = dict(re.findall(r'const val (\w+) = "([^"]*)"', kotlin))
    for name in (
        "SERVER_PROBLEM", "OFFLINE", "RETRY", "STALE", "LOADING", "SERVER_WAKING",
        "NO_RESULTS_HINT", "NO_TRAIN_INFO", "NO_LATER_TRAIN", "UNSUPPORTED_LINE",
        "THIS_TRAIN", "NEXT_TRAIN", "EXPRESS", "LAST_TRAIN", "ARRIVES",
    ):  # fmt: skip
        assert copy[name] in page, name


def test_page_uses_the_line_colors_of_the_app():
    page = PAGE.read_text(encoding="utf-8")
    kotlin = (ANDROID_UI / "common/LineColors.kt").read_text(encoding="utf-8")
    ours = dict(re.findall(r'"([^"]+)": "#(\w{6})"', page))
    assert ours == dict(re.findall(r'"([^"]+)" to 0xFF(\w{6})', kotlin))


def test_page_names_every_source_the_server_can_answer():
    """제품 원칙 2: 어디서 온 시각인지 숨기지 않는다."""
    sources = get_args(ArrivalGroup.model_fields["source"].annotation)
    bases = get_args(Train.model_fields["basis"].annotation)
    assert set(view("Object.keys(LABEL)")) == set(sources) | set(bases)
