"""경로 검색 한 번이 얼마나 걸리나. 저장소에 든 운행표에 무작위 두 역 500쌍을 묻는다.

결과와 조건은 docs/measurements/2026-12-25-route-search-speed.md에 있다.

사용법 (server/에서):  python -m scripts.measure_raptor
"""

import gc
import gzip
import json
import random
import statistics
import time
import tracemalloc
from datetime import datetime, timedelta
from pathlib import Path

from app.core.clock import KST
from app.services.raptor import search
from app.services.trips import TripsData

SEED = Path("data/trips_seed.json.gz")
MONDAY = datetime(2026, 12, 28, tzinfo=KST)
PAIRS, ROUNDS = 500, 5


def main() -> None:
    raw = json.loads(gzip.decompress(SEED.read_bytes()))
    tracemalloc.start()
    data = TripsData.from_artifact(raw)
    print(f"운행표가 쓰는 메모리 {tracemalloc.get_traced_memory()[0] / 1e6:.1f}MB")
    tracemalloc.stop()
    stations = raw["stations"]
    del raw
    gc.collect()

    rng = random.Random(1)
    asks = [
        (*rng.sample(stations, 2), MONDAY + timedelta(minutes=rng.randint(360, 1320)))
        for _ in range(PAIRS)
    ]
    medians = []
    for _ in range(ROUNDS):
        took = []
        for origin, dest, at in asks:
            started = time.perf_counter()
            search(data, origin, dest, at)
            took.append((time.perf_counter() - started) * 1000)
        medians.append(statistics.median(took))
    late = statistics.quantiles(took, n=20)[-1]
    print(
        f"검색 한 번 중앙값 {statistics.median(medians):.2f}ms"
        f" ({min(medians):.2f}~{max(medians):.2f}), 95번째 백분위 {late:.2f}ms"
    )


if __name__ == "__main__":
    main()
