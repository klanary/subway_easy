"""부하 시험(스펙 9.3절). 외부 API 대신 저장해 둔 응답을 돌려주는 서버를 이 PC에 띄우고 잰다.

1. 앱처럼 쓰기: 사용자마다 역 3곳의 도착을 30초마다, 경로 2개를 2분마다 묻는다.
   앱 요청 수와 외부 API 호출 수를 견준다.
2. 한계: 여러 연결이 무작위 두 역의 경로를 쉬지 않고 물어, 1초에 몇 건을 처리하는지 본다.

사용법 (server/에서):  python scripts/load_test.py --users 50 --seconds 600
                      python scripts/load_test.py --users 0      (한계만)
"""

import argparse
import asyncio
import json
import os
import random
import socket
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

import httpx

sys.path.insert(0, os.getcwd())

STATIONS = {
    "시청": "seoul_realtime_cityhall.json",
    "홍대입구": "seoul_realtime_hongdae.json",
    "서울역": "seoul_realtime_sample_seoul.json",
}
ROUTES = [("방이", "소사"), ("홍대입구", "강남")]
ARRIVALS_EVERY, ROUTES_EVERY = 30, 120
UPSTREAM_DELAY = 0.1  # 외부 API가 답하는 데 걸리는 시간(가정)
DEPART = "2026-12-28T08:30:00+09:00"  # 월요일 아침
TOKEN = "load-test"


def serve(port: int) -> None:
    import uvicorn

    from app.core.config import Settings
    from app.main import create_app

    def body(name: str) -> dict:
        saved = json.loads((Path("tests/fixtures") / name).read_text(encoding="utf-8"))
        return saved.get("body", saved)

    arrivals = {name: body(file) for name, file in STATIONS.items()}
    positions = body("seoul_position_line5.json")

    async def upstream(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(UPSTREAM_DELAY)
        if "realtimePosition" in request.url.path:
            return httpx.Response(200, json=positions)
        name = request.url.path.rsplit("/", 1)[-1]
        return httpx.Response(200, json=arrivals.get(name, arrivals["시청"]))

    settings = Settings(
        _env_file=None,
        seoul_realtime_api_key="load-test",
        measured_base_url="",
        metrics_token=TOKEN,
        rate_limit_per_minute=10**9,  # 모든 사용자가 한 IP에서 온다
    )
    app = create_app(settings, transport=httpx.MockTransport(upstream))
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


class Load:
    def __init__(self, http: httpx.AsyncClient):
        self._http = http
        self.took: list[float] = []
        self.statuses: Counter[int] = Counter()

    async def get(self, path: str, **params: str) -> None:
        started = time.perf_counter()
        response = await self._http.get(path, params=params)
        self.took.append((time.perf_counter() - started) * 1000)
        self.statuses[response.status_code] += 1

    def report(self) -> str:
        took = sorted(self.took)
        p50, p95 = took[len(took) // 2], took[int(len(took) * 0.95)]
        return f"{len(took)}건, p50 {p50:.0f}ms, p95 {p95:.0f}ms, 응답 {dict(self.statuses)}"


async def upstream_calls(http: httpx.AsyncClient) -> dict:
    return (await http.get("/v1/metrics", headers={"X-Metrics-Token": TOKEN})).json()


async def like_the_app(http: httpx.AsyncClient, users: int, seconds: float) -> None:
    arrivals, routes = Load(http), Load(http)
    before = await upstream_calls(http)
    ends = time.perf_counter() + seconds

    async def every(period: float, ask) -> None:
        await asyncio.sleep(random.uniform(0, min(period, seconds)))
        while (now := time.perf_counter()) < ends:
            await ask()
            await asyncio.sleep(min(period, ends - now))

    async def ask_arrivals() -> None:
        for name in STATIONS:
            await arrivals.get(f"/v1/stations/{name}/arrivals")

    async def ask_routes() -> None:
        for start, end in ROUTES:
            await routes.get("/v1/routes", **{"from": start, "to": end})

    async with asyncio.TaskGroup() as group:
        for _ in range(users):
            group.create_task(every(ARRIVALS_EVERY, ask_arrivals))
            group.create_task(every(ROUTES_EVERY, ask_routes))
    after = await upstream_calls(http)
    asked = after["requests"]["total"] - before["requests"]["total"]
    called = sum(
        after["upstream"][name]["callsToday"] - before["upstream"][name]["callsToday"]
        for name in after["upstream"]
    )
    print(f"[앱처럼 쓰기] 사용자 {users}명, {seconds:.0f}초")
    print(f"  도착 {arrivals.report()}")
    print(f"  경로 {routes.report()}")
    print(f"  앱 요청 {asked}건에 외부 API 호출 {called}번({called / asked:.1%})")


async def at_the_limit(http: httpx.AsyncClient, workers: int, seconds: float) -> None:
    from app.services.station_index import StationIndex

    index = StationIndex.load("data/stations.sqlite")
    names = [s.id for s in index.all() if any(map(index.realtime_supported, s.lines))]
    rnd = random.Random(1)
    load = Load(http)
    for _ in range(50):  # 데우기
        start, end = rnd.sample(names, 2)
        await http.get("/v1/routes", params={"from": start, "to": end, "departAt": DEPART})
    began, cpu = time.perf_counter(), time.process_time()

    async def work() -> None:
        while time.perf_counter() - began < seconds:
            start, end = rnd.sample(names, 2)
            await load.get("/v1/routes", **{"from": start, "to": end, "departAt": DEPART})

    await asyncio.gather(*(work() for _ in range(workers)))
    elapsed = time.perf_counter() - began
    print(f"[한계] 연결 {workers}개, {elapsed:.0f}초: 1초에 {len(load.took) / elapsed:.0f}건")
    print(f"  경로 {load.report()}")
    print(f"  시험 도구의 CPU {(time.process_time() - cpu) / elapsed:.0%}(100%면 도구가 한계)")


async def run(args: argparse.Namespace, base_url: str) -> None:
    async with httpx.AsyncClient(base_url=base_url, timeout=30) as http:
        for _ in range(100):
            try:
                await http.get("/health")
                break
            except httpx.TransportError:
                await asyncio.sleep(0.2)
        if args.users:
            await like_the_app(http, args.users, args.seconds)
        if args.workers:
            await at_the_limit(http, args.workers, args.limit_seconds)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--users", type=int, default=50, help="앱처럼 쓰는 사용자 수(0이면 뺀다)")
    parser.add_argument("--seconds", type=float, default=600)
    parser.add_argument("--workers", type=int, default=8, help="한계를 볼 연결 수(0이면 뺀다)")
    parser.add_argument("--limit-seconds", type=float, default=15)
    parser.add_argument("--serve", type=int, metavar="PORT", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.serve:
        serve(args.serve)
        return
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = subprocess.Popen(
        [sys.executable, __file__, "--serve", str(port)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        asyncio.run(run(args, f"http://127.0.0.1:{port}"))
    finally:
        server.terminate()
        server.wait()


if __name__ == "__main__":
    main()
