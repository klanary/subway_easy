from functools import lru_cache

from pydantic import NonNegativeInt
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """서버 설정. 필드 이름과 같은 환경 변수(대소문자 무시)나 `.env`에서 읽는다."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    seoul_realtime_api_key: str = ""

    # 0 = 제한 없음. 서울시 키는 2026-11-15부터 한도가 없다(호출 수는 그래도 센다).
    # 음수는 오타로 보고 받지 않는다(서버가 뜨지 않음).
    seoul_realtime_daily_limit: NonNegativeInt = 0

    # VM 실측 결과물(GitHub 릴리스)을 받는 주소. 비우면 실측을 쓰지 않는다(설계 2026-11-17).
    measured_base_url: str = (
        "https://github.com/klanary/subway_easy/releases/download/measured-timetable"
    )

    # /v1/metrics를 볼 때 X-Metrics-Token 헤더로 보내는 값. 비어 있으면 지표 주소를 닫는다(404).
    metrics_token: str = ""

    rate_limit_per_minute: int = 60
    stations_db_path: str = "data/stations.sqlite"
    # 운행표를 아직 받지 못했을 때(막 켜졌거나 GitHub 장애) 쓰는 사본. 비우면 쓰지 않는다.
    trips_seed_path: str = "data/trips_seed.json.gz"
    # 열차 위치로 도착을 계산하는 노선(설계 2026-11-22). 되돌려 보기에서 이긴 노선만 넣는다.
    # [지금]: barvlDt가 0인 열차를 위치로 계산. 재생 평가에서 문구 어림보다 나은 노선만
    # (docs/ml/2026-12-25-now-eval.md).
    # 서울교통공사 노선은 초 단위 값이 와서 거의 바뀌지 않는다.
    position_now_lines: list[str] = [
        "1호선", "2호선", "3호선", "4호선", "5호선", "6호선", "7호선", "8호선", "9호선", "GTX-A",
        "경강선", "경의중앙선", "경춘선", "공항철도", "서해선", "수인분당선", "신림선", "신분당선",
        "우이신설선",
    ]  # fmt: skip
    # 서울시가 초 단위 시간을 줘도 위치로 셈하는 노선. 같은 열차를 견줘 위치가 더 맞은 노선만.
    position_first_lines: list[str] = [
        "1호선", "2호선", "3호선", "4호선", "5호선", "6호선", "7호선", "9호선",
    ]  # fmt: skip
    # 아무도 묻지 않아도 위치를 이어서 받아 두는 노선. 신분당선은 위치의 시각이 늘 새로 찍혀,
    # 지켜보지 않으면 처음 보는 열차가 앞 역을 언제 떠났는지 모른다(2026-12-24, 2분 넘게 늦음).
    position_watch_lines: list[str] = ["신분당선"]
    # [시각 선택] 60분 안: 2026-11-22 평가에서 모든 시점에 시간표를 이긴 노선이 없어
    # 비워 둔다.
    position_at_lines: list[str] = []
    fixtures_dir: str = "tests/fixtures"
    upstream_timeout_sec: float = 5.0
    upstream_retry_delay_sec: float = 0.5


@lru_cache
def get_settings() -> Settings:
    return Settings()
