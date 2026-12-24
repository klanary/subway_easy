"""진짜 HTTP 서버를 띄워 정상 사용, 이상한 입력, 외부 API 고장을 차례로 겪게 한다.

보통 verify.py가 부른다(`verify.py sweep`, `verify.py up`). 직접 돌리려면 server/ 폴더에서:
  .venv/Scripts/python <이 파일> [normal] [input] [fault]     # 안 적으면 셋 다
  .venv/Scripts/python <이 파일> serve FILE PORT RUN          # 계속 켜 둔다. FILE에 적힌 고장을 내고, stop이면 끝난다

실패가 하나라도 있으면 종료 코드 1. FAIL은 "의심"이다. 직접 다시 해 보고 버그인지 정한다.
"""

import asyncio
import gzip
import json
import os
import random
import socket
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, os.getcwd())
sys.stdout.reconfigure(encoding="utf-8")

import httpx  # noqa: E402
import uvicorn  # noqa: E402

from app.core.clock import KST  # noqa: E402
from app.core.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402
from app.services.station_index import StationIndex  # noqa: E402
from app.services.trips import place_of  # noqa: E402

SEOUL_HOST = "swopenapi.seoul.go.kr"
# 외부 응답 제한 5초 × 2번 + 사이 0.5초. 이보다 오래 걸리면 제한이 듣지 않는 것이다.
SLOW_SEC = 12.0
failures: list[str] = []


# ---- 고장 난 서울시 -------------------------------------------------------------


def seoul_ok(rows: list) -> httpx.Response:
    body = {"errorMessage": {"status": 200, "code": "INFO-000"}, "realtimeArrivalList": rows,
            "realtimePositionList": rows}  # fmt: skip
    return httpx.Response(200, json=body)


WEIRD_ROW = {
    "subwayId": "1002", "updnLine": "내선", "trainLineNm": None,
    "barvlDt": "-99999", "recptnDt": "어제", "arvlMsg2": None, "arvlMsg3": 7, "arvlCd": [],
    "btrainNo": {}, "bstatnNm": "", "btrainSttus": None, "lstcarAt": "?", "ordkey": None,
}  # fmt: skip

FAULTS = {
    "timeout": None,
    "refused": None,
    "http500": lambda: httpx.Response(500, text="oops"),
    "http429": lambda: httpx.Response(429),
    "html": lambda: httpx.Response(200, text="<html>점검 중입니다</html>"),
    "json-null": lambda: httpx.Response(200, json=None),
    "json-list": lambda: httpx.Response(200, json=[]),
    "empty": lambda: httpx.Response(200, json={}),
    "nodata": lambda: httpx.Response(200, json={"status": 500, "code": "INFO-200"}),
    "quota": lambda: httpx.Response(200, json={"status": 500, "code": "ERROR-337"}),
    "rows-null": lambda: httpx.Response(
        200, json={"errorMessage": {"code": "INFO-000"}, "realtimeArrivalList": None}
    ),
    "rows-weird": lambda: seoul_ok([None, "x", 3, [], {}, WEIRD_ROW]),
}


class Upstream(httpx.AsyncBaseTransport):
    """mode()가 고른 대로 서울시 응답을 망가뜨린다. "live"면 진짜로 보낸다.

    "offline"은 GitHub(운행표)까지 모두 끊는다.
    """

    def __init__(self, mode):
        self.mode = mode
        self.real = httpx.AsyncHTTPTransport()

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        mode = self.mode()
        if mode == "offline":
            raise httpx.ConnectError("offline", request=request)
        if mode == "live" or request.url.host != SEOUL_HOST:
            return await self.real.handle_async_request(request)
        if mode == "timeout":
            await asyncio.sleep(60)
        if mode in ("timeout", "refused"):
            raise httpx.ConnectError(mode, request=request)
        if mode == "rows-weird":  # 물은 역의 열차인 척해야 걸러지지 않는다
            WEIRD_ROW["statnNm"] = urllib.parse.unquote(request.url.path.rsplit("/", 1)[-1])
        response = FAULTS[mode]()
        response.request = request
        return response


# ---- 서버와 요청 ----------------------------------------------------------------


@contextmanager
def running(mode, port: int = 0, clock=time.time, extra=None, **settings):
    settings.setdefault("rate_limit_per_minute", 1_000_000)
    app = create_app(Settings(**settings), clock=clock, transport=Upstream(mode))
    for path, handler in (extra or {}).items():
        app.add_api_route(path, handler)
    if not port:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_config=None))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        if not thread.is_alive():
            sys.exit(f"서버가 뜨지 않았다(포트 {port})")
        time.sleep(0.05)
    # 실측 자료를 받기 전 1~2초는 신분당선 같은 노선이 빈다. 고장과 헷갈리지 않게 기다린다.
    until = time.time() + (0 if mode() == "offline" else 15)
    while time.time() < until and app.state.services.measured.current() is None:
        time.sleep(0.1)
    try:
        base = f"http://127.0.0.1:{port}"
        yield (base, app.state.services) if extra else base
    finally:
        server.should_exit = True
        thread.join(10)


def get(base: str, path: str, headers: dict | None = None, **params):
    """(상태, 본문, 걸린 초). 본문은 JSON이면 푼 값, 아니면 글자."""
    params = {k.rstrip("_"): v for k, v in params.items() if v is not None}
    url = base + urllib.parse.quote(path, safe="/%")
    if params:
        url += "?" + urllib.parse.urlencode(params)
    request = urllib.request.Request(url, headers=headers or {})
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=60) as r:
            status, raw = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, raw = e.code, e.read()
    took = time.perf_counter() - started
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    try:
        return status, json.loads(raw), took
    except ValueError:
        return status, raw.decode("utf-8", "replace"), took


def report(name: str, problems: list[str], note: str = "") -> None:
    print(f"{'FAIL' if problems else 'ok  '}  {name}  {note}")
    for p in problems:
        print(f"        - {p}")
        failures.append(f"{name}: {p}")


# ---- 답이 말이 되는지 ------------------------------------------------------------


def check_common(status, body, took, allowed) -> list[str]:
    out = []
    if status not in allowed:
        out.append(f"상태 {status}, 기대 {sorted(allowed)}: {str(body)[:200]}")
    if status >= 400:
        error = body.get("error") if isinstance(body, dict) else None
        if not (isinstance(error, dict) and error.get("code") and error.get("message")):
            out.append(f"앱이 읽을 오류 형식이 아니다: {str(body)[:200]}")
    if took > SLOW_SEC:
        out.append(f"{took:.1f}초 걸림")
    return out


def check_arrivals(body) -> list[str]:
    out = []
    if not body["groups"]:
        out.append("방향이 하나도 없다")
    for g in body["groups"]:
        where = f"{g['line']} {g['direction']}"
        secs = [t["remainingSec"] for t in g["trains"] if t["remainingSec"] is not None]
        if secs != sorted(secs):
            out.append(f"{where}: 먼저 오는 순서가 아니다 {secs}")
        if any(s < 0 or s > 12 * 3600 for s in secs):
            out.append(f"{where}: 남은 시간이 이상하다 {secs}")
        if g["trains"] and g["source"] == "none":
            out.append(f"{where}: 열차가 있는데 출처가 none")
    return out


def when(value: str) -> datetime:
    return datetime.fromisoformat(value)


def check_routes(body, start: str, end: str, depart: datetime | None = None) -> list[str]:
    out = []
    if not 1 <= len(body["routes"]) <= 5:
        out.append(f"경로 {len(body['routes'])}개")
    for n, r in enumerate(body["routes"], 1):
        steps = [s for leg in r["legs"] for s in leg["steps"]]
        # 이수(7호선)와 총신대입구(4호선)처럼 이름이 다른 한 역이 있다
        ends = steps[0]["boardStationId"], steps[-1]["alightStationId"]
        if [place_of(e) for e in ends] != [place_of(start), place_of(end)]:
            out.append(f"경로{n}: 출발·도착역이 물은 것과 다르다")
        previous = depart
        for s in steps:
            dep, arr = when(s["departsAt"]), when(s["arrivesAt"])
            if previous and dep < previous:
                out.append(f"경로{n}: {s['guidance']}가 앞 도착보다 먼저 떠난다")
            if arr <= dep:
                out.append(f"경로{n}: {s['guidance']} 도착이 출발보다 늦지 않다")
            if not any(c["departsAt"] == s["departsAt"] for c in s["candidates"] or []):
                out.append(f"경로{n}: 고른 열차가 후보에 없다")
            previous = arr
        if r["totalSec"] > 5 * 3600:
            out.append(f"경로{n}: {r['totalSec'] // 60}분 걸림")
    return out


def show_routes(body) -> str:
    r = body["routes"][0]
    rides = [s["guidance"] for leg in r["legs"] for s in leg["steps"]]
    return f"{len(body['routes'])}개, 첫째 {r['totalSec'] // 60}분: {' → '.join(rides)}"


def show_arrivals(body) -> str:
    parts = []
    for g in body["groups"]:
        trains = [f"{t['destination']} {t['remainingSec']}초" for t in g["trains"]]
        parts.append(f"\n        {g['line']} {g['direction']}({g['source']}): {', '.join(trains)}")
    return ("stale " if body["stale"] else "") + "".join(parts)


# ---- 1. 정상 ---------------------------------------------------------------------


def normal() -> None:
    print("\n== normal: 진짜 서울시 응답으로 평소처럼 쓴다")
    with running(lambda: "live") as base:
        wait_trips(base)
        for q, want in (("시청", "시청"), ("ㄱㄴ", "강남"), ("서울", "서울역")):
            status, body, took = get(base, "/v1/stations/search", q=q)
            names = [i["name"] for i in body.get("items", [])]
            bad = check_common(status, body, took, {200})
            report(f"검색 {q}", bad + ([] if want in names else [f"{want}이 없다: {names}"]))
        for sid in ("시청", "강남", "서울역", "정자", "김포공항"):
            status, body, took = get(base, f"/v1/stations/{sid}/arrivals")
            bad = check_common(status, body, took, {200})
            ok = status == 200
            report(f"도착 {sid}", bad + (check_arrivals(body) if ok else []),
                   show_arrivals(body) if ok else "")  # fmt: skip
        for a, b, via in (("강남", "시청", None), ("방이", "소사", None), ("강남", "판교", None),
                          ("홍대입구", "강남", "서울")):  # fmt: skip
            status, body, took = get(base, "/v1/routes", from_=a, to=b, via=via)
            bad = check_common(status, body, took, {200})
            ok = status == 200
            report(f"경로 {a}→{via or ''}→{b}", bad + (check_routes(body, a, b) if ok else []),
                   show_routes(body) if ok else "")  # fmt: skip
        status, body, took = get(base, "/v1/stations/시청/timetable", line="2호선", direction="내선")
        bad = check_common(status, body, took, {200})
        report("시간표 시청 2호선", bad, str([t["departsAt"][11:16] for t in body["trains"]]))


def wait_trips(base: str) -> None:
    """첫 경로 검색은 운행표를 읽느라 느리다. 미리 한 번 부른다."""
    get(base, "/v1/routes", from_="강남", to="시청")


# ---- 2. 이상한 입력 --------------------------------------------------------------

S, R = "/v1/stations/search", "/v1/routes"
BAD_INPUT = [
    # (이름, 경로, 파라미터, 받아 줄 상태)
    ("검색 빈칸", S, {"q": "   "}, {400}),
    ("검색 51자", S, {"q": "가" * 51}, {400}),
    ("검색 이모지", S, {"q": "🚇"}, {200}),
    ("검색 SQL", S, {"q": "'; DROP TABLE stations;--"}, {200}),
    ("검색 와일드카드", S, {"q": "%"}, {200}),
    ("검색 NUL", S, {"q": "시청\x00"}, {200, 400}),
    ("검색 limit=-1", S, {"q": "시청", "limit": -1}, {400}),
    ("검색 limit=글자", S, {"q": "시청", "limit": "많이"}, {400}),
    ("가까운 역 NaN", "/v1/stations/nearest", {"lat": "nan", "lng": "nan"}, {400}),
    ("가까운 역 무한", "/v1/stations/nearest", {"lat": "inf", "lng": "127"}, {400}),
    ("가까운 역 바다", "/v1/stations/nearest", {"lat": 0, "lng": 0}, {200}),
    ("도착 없는 역", "/v1/stations/없는역/arrivals", {}, {404}),
    ("도착 역 이름에 ..", "/v1/stations/../arrivals", {}, {404}),
    ("도착 없는 노선", "/v1/stations/시청/arrivals", {"line": "99호선"}, {200, 400, 404}),
    ("도착 틀린 시각", "/v1/stations/시청/arrivals", {"at": "내일"}, {400}),
    ("도착 9999년", "/v1/stations/시청/arrivals", {"at": "9999-12-31T23:59:59"}, {400}),
    ("도착 2월 30일", "/v1/stations/시청/arrivals", {"at": "2026-02-30T08:00:00"}, {400}),
    ("도착 시간대 끝", "/v1/stations/시청/arrivals", {"at": "2100-12-31T23:59:59-23:59"}, {200, 400}),
    ("도착 reachSec=-1", "/v1/stations/시청/arrivals", {"reachSec": -1}, {400}),
    ("시간표 count=0", "/v1/stations/시청/timetable",
     {"line": "2호선", "direction": "내선", "count": 0}, {400}),
    ("시간표 없는 방향", "/v1/stations/시청/timetable",
     {"line": "2호선", "direction": "옆으로"}, {200, 400, 404}),
    ("시간표 없는 역", "/v1/stations/없는역/timetable",
     {"line": "2호선", "direction": "내선"}, {404}),
    ("경로 같은 역", R, {"from": "시청", "to": "시청"}, {400}),
    ("경로 경유=출발", R, {"from": "시청", "to": "강남", "via": "시청"}, {400}),
    ("경로 없는 역", R, {"from": "시청", "to": "평양"}, {404}),
    ("경로 도착 빠짐", R, {"from": "시청"}, {400}),
    ("경로 새벽 3시", R, {"from": "시청", "to": "강남", "departAt": "2026-12-25T03:00:00"}, {200, 404}),
    ("경로 2000년", R, {"from": "시청", "to": "강남", "departAt": "2000-01-01T00:00:00"}, {200, 404}),
    ("경로 2100년 끝", R, {"from": "시청", "to": "강남", "departAt": "2100-12-31T23:59:59"}, {200, 404}),
    ("지표 토큰 없이", "/v1/metrics", {}, {404}),
]  # fmt: skip


def bad_input() -> None:
    print("\n== input: 이상한 입력, 몰아치기, 무작위 경로")
    with running(lambda: "nodata") as base:
        wait_trips(base)
        for name, path, params, allowed in BAD_INPUT:
            status, body, took = get(base, path, **params)
            report(name, check_common(status, body, took, allowed), str(status))
        random_routes(base)
        burst(base)
    # 요청 제한은 기본값으로
    with running(lambda: "nodata", rate_limit_per_minute=60) as base:
        codes = [get(base, "/v1/stations/search", q="시청")[0] for _ in range(65)]
        after = get(base, "/health")[0]
        bad = [] if codes.count(200) == 60 and codes.count(429) == 5 else [str(codes)]
        report("분당 60번 제한", bad + ([] if after == 200 else ["/health까지 막혔다"]))


def random_routes(base: str, count: int = 60) -> None:
    seed = int(os.environ.get("PROBE_SEED", time.time()))
    rng = random.Random(seed)
    ids = [
        s.id
        for s in StationIndex.load("data/stations.sqlite").all()
        if any(StationIndex.realtime_supported(line) for line in s.lines)
    ]
    bad, missing, slowest = [], [], 0.0
    for _ in range(count):
        a, b = rng.sample(ids, 2)
        depart = datetime.now(KST).replace(microsecond=0) + timedelta(minutes=rng.randrange(10080))
        status, body, took = get(base, R, from_=a, to=b, departAt=depart.isoformat())
        slowest = max(slowest, took)
        problems = check_common(status, body, took, {200, 404})
        if status == 200:
            problems += check_routes(body, a, b, depart)
        else:
            missing.append(f"{a}→{b} {depart:%m-%d %H:%M}")
        bad += [f"{a}→{b} {depart:%m-%d %H:%M}: {p}" for p in problems]
    if len(missing) > count / 10:
        bad.append(f"경로를 못 찾은 것이 많다: {missing}")
    report(f"무작위 경로 {count}개(PROBE_SEED={seed})", bad, f"못 찾음 {missing}, 가장 느린 것 {slowest:.2f}초")


def burst(base: str) -> None:
    """경로 검색 30개가 겹쳐도 가벼운 요청이 막히지 않아야 한다."""
    with ThreadPoolExecutor(31) as pool:
        heavy = [pool.submit(get, base, R, from_="방이", to="소사") for _ in range(30)]
        time.sleep(0.2)
        status, _, took = get(base, "/health")
        codes = [f.result()[0] for f in heavy]
    bad = [] if set(codes) == {200} else [f"상태 {codes}"]
    if status != 200 or took > 3:
        bad.append(f"그동안 /health가 {status}, {took:.1f}초")
    report("경로 30개 동시", bad, f"/health {took:.2f}초")


# ---- 3. 외부 고장 ----------------------------------------------------------------


def one_fault(mode: str) -> list[tuple[str, list[str], str]]:
    out = []
    with running(lambda: mode) as base:
        wait_trips(base)
        for sid in ("강남", "정자"):
            status, body, took = get(base, f"/v1/stations/{sid}/arrivals")
            bad = check_common(status, body, took, {200, 502, 503, 504})
            note = f"{status} {took:.1f}초 "
            if status == 200:
                bad += check_arrivals(body)
                note += str(sorted({g["source"] for g in body["groups"]}))
            out.append((f"{mode} 도착 {sid}", bad, note))
        status, body, took = get(base, R, from_="강남", to="시청")
        out.append((f"{mode} 경로는 그대로", check_common(status, body, took, {200}), ""))
    return out


def fault() -> None:
    print("\n== fault: 서울시 응답이 망가진다. 시간표로 메우거나, 읽을 수 있는 오류를 내야 한다")
    with ThreadPoolExecutor(4) as pool:
        for results in pool.map(one_fault, FAULTS):
            for result in results:
                report(*result)

    with running(lambda: "offline") as base:
        status, body, took = get(base, R, from_="강남", to="시청")
        report("인터넷이 없어도 저장소의 운행표로 경로", check_common(status, body, took, {200}))

    # 잘 되다가 끊기고, 다시 돌아온다. 시계를 밀어 캐시(20초)를 지나게 한다.
    mode, skew = ["live"], [0.0]
    with running(lambda: mode[0], clock=lambda: time.time() + skew[0]) as base:
        seen = []
        for step in ("live", "refused", "live"):
            mode[0] = step
            status, body, _ = get(base, "/v1/stations/강남/arrivals")
            seen.append((step, status, body.get("stale"), realtime(body)))
            skew[0] += 30
        bad = []
        if seen[0][1] != 200 or not seen[0][3]:
            bad.append("처음부터 실시간이 없다(키, 운행 시간, 서울시 상태를 먼저 본다)")
        if seen[1][1] == 200 and seen[1][3] and not seen[1][2]:
            bad.append("끊겼는데 옛 실시간을 새것처럼 보인다(stale=false)")
        if seen[2][1] != 200 or seen[2][3] != seen[0][3]:
            bad.append("돌아온 뒤에도 실시간이 살아나지 않는다")
        report("끊겼다가 돌아오기", bad, str(seen))


def realtime(body) -> bool:
    return any(g["source"] == "realtime" for g in body.get("groups", []))


# ---- 에뮬레이터용 ----------------------------------------------------------------


def serve(state: Path, port: int, run: str) -> None:
    modes = {"live", "offline", *FAULTS}

    def mode() -> str:
        value = state.read_text(encoding="utf-8").strip() if state.exists() else "live"
        return value if value in modes else "live"

    def identity() -> dict:
        return {"run": run, "fault": mode(), "measured": services.measured.current() is not None}

    # 이 서버가 이번 점검이 켠 것인지 verify.py doctor가 묻는 주소. 앱 코드에는 없다.
    with running(mode, port=port, extra={"/_verify": identity}) as (base, services):
        print(f"{base} 준비됨", flush=True)
        while not (state.exists() and state.read_text(encoding="utf-8").strip() == "stop"):
            time.sleep(0.3)


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["serve"]:
        serve(Path(args[1]), int(args[2]), args[3])
        sys.exit()
    parts = {"normal": normal, "input": bad_input, "fault": fault}
    for part in args or parts:
        parts[part]()
    print(f"\n실패 {len(failures)}개")
    for f in failures:
        print(f"  {f}")
    sys.exit(1 if failures else 0)
