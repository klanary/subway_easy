import json
import re
import shutil
import struct
import subprocess
from pathlib import Path
from typing import get_args

import httpx
import pytest

from app.models.schemas import ArrivalGroup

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


def run_api(answers: list, *, wanted_until: int = 99) -> dict:
    """페이지의 `api()`만 떼어 node로 돌린다. `answers`는 서버가 차례로 주는 (상태 코드, 본문)."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("node가 없습니다")
    code = re.search(r"// <api>\n(.*?)// </api>", PAGE.read_text(encoding="utf-8"), re.S).group(1)
    script = f"""
const answers = {json.dumps(answers)};
let calls = 0, waits = [], notes = 0;
globalThis.setTimeout = (f, ms) => {{ waits.push(ms); queueMicrotask(f); }};
globalThis.fetch = async () => {{
  const [status, body] = answers[Math.min(calls++, answers.length - 1)];
  return new Response(body, {{ status }});
}};
{code}
api("/x", {{ wanted: () => calls < {wanted_until}, onWaking: () => notes++ }})
  .then((data) => ({{ data }}), (e) => ({{ error: e.message }}))
  .then((r) => console.log(JSON.stringify({{ ...r, calls, waits, notes }})));
"""
    done = subprocess.run(
        [node, "-"], input=script, capture_output=True, text=True, encoding="utf-8", timeout=30
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_page_asks_again_while_the_server_wakes_up():
    # Render 앞단은 서버가 깨어나는 동안 제 화면(HTML)으로 429·502·503을 준다.
    got = run_api([(429, "<html>"), (503, "<html>"), (200, '{"ok": 1}')])
    assert got == {"data": {"ok": 1}, "calls": 3, "waits": [5000, 10000], "notes": 2}


def test_page_does_not_repeat_errors_from_our_server():
    # 우리 서버가 스스로 낸 오류는 본문에 error가 있다. 다시 물어도 같으므로 바로 알린다.
    body = json.dumps({"error": {"code": "UPSTREAM_ERROR", "message": "x"}})
    assert run_api([(503, body)])["calls"] == 1
    assert run_api([(404, "<html>")]) == {"error": "404", "calls": 1, "waits": [], "notes": 0}


def test_page_gives_up_after_two_and_a_half_minutes():
    got = run_api([(503, "<html>")])
    assert got["error"] == "503" and got["calls"] == 10 and sum(got["waits"]) == 150_000


def test_page_stops_asking_when_another_station_is_opened():
    assert run_api([(503, "<html>")], wanted_until=3)["calls"] == 3


ANDROID_UI = PAGE.parents[3] / "android/app/src/main/java/io/github/klanary/jigeumchulbal/ui"


def test_page_uses_the_colors_of_the_app():
    """디자인 원칙: 웹은 앱과 같은 모습의 맛보기다."""
    page = PAGE.read_text(encoding="utf-8")
    light, dark = re.findall(r":root \{(.*?)\}", page, re.S)
    palette = (ANDROID_UI / "theme/Palette.kt").read_text(encoding="utf-8")
    app_light, app_dark = palette.split("private val DarkSurface")
    names = {
        "bg": "background", "ink": "onBackground", "sub": "onSurfaceVariant",
        "brand": "primary", "on-brand": "onPrimary", "soft": "primaryContainer",
        "on-soft": "onPrimaryContainer",
        "warn": "tertiaryContainer", "on-warn": "onTertiaryContainer",
    }  # fmt: skip
    for web, app in ((light, app_light), (dark, app_dark)):
        for css, kotlin in names.items():
            ours = re.search(rf"--{css}: #(\w{{6}});", web).group(1)
            theirs = re.search(rf"\b{kotlin} = Color\(0xFF(\w{{6}})\)", app).group(1)
            assert ours.lower() == theirs.lower(), css


def test_page_uses_the_line_colors_of_the_app():
    page = PAGE.read_text(encoding="utf-8")
    kotlin = (ANDROID_UI / "common/LineColors.kt").read_text(encoding="utf-8")
    ours = dict(re.findall(r'"([^"]+)": "#(\w{6})"', page))
    assert ours == dict(re.findall(r'"([^"]+)" to 0xFF(\w{6})', kotlin))


def test_page_names_every_source_the_server_can_answer():
    """제품 원칙 2: 어디서 온 시각인지 숨기지 않는다."""
    labels = re.search(r"SOURCE_LABEL = \{(.*?)\}", PAGE.read_text(encoding="utf-8")).group(1)
    sources = get_args(ArrivalGroup.model_fields["source"].annotation)
    assert set(re.findall(r"(\w+):", labels)) == set(sources)
