# 열차 위치 수집기 운영 안내

설계는 `docs/ml/2026-11-13-train-eta-model-plan.md` §2, 코드는 `server/ml/`에 있다. 이 문서는 수집기를 **무료 상시 VM**(리눅스)에 띄우는 방법과, VM이 준비되기 전에 **개발 PC**(Windows)에서 돌리는 방법을 적는다.

> **2026-11-15 첫 실행에서 확인한 것:** 위치 키가 정상 호출 1,000회에서 `ERROR-337`로 막혔다(`docs/ml/2026-11-15-first-run-observations.md` §0). 같은 날 키를 바꾼 뒤에는 66분 동안 2,508회를 오류 없이 불렀다(같은 문서 §8). 하루 4.6만 회를 버티는지는 아직 모르므로 처음 며칠은 `key_usage.quota_hit_at`을 본다. 한도에 걸리면 `--lines`·`--period`로 줄인다(예: `--lines 경의중앙선,수인분당선 --period 60`이면 하루 약 2,400회). 2026-11-15 사용자 결정으로 지금은 수집기와 서버가 **같은 키 값**을 쓴다. 이 경우 수집기가 한도에 걸리면 앱의 실시간 도착도 자정까지 멈추므로, 수집을 시작한 첫날은 `key_usage.quota_hit_at`을 꼭 본다. 걸리면 수집기 전용 키를 따로 넣는다.

## 1. 수집기가 하는 일

- 서울시 실시간 열차 위치 API(`realtimePosition`)를 19개 호선에 대해 30초마다 부른다(05:00~다음 날 01:00 KST). 하루 약 4.6만 회.
- 결과를 SQLite 한 파일(`server/ml_data/collector.sqlite`)에 쌓는다. 표는 `raw_snapshots`(응답 원문, zlib 압축), `events`(정리한 이벤트), `station_map`(역 잇기), `key_usage`(키별 호출 수) 네 개다.
- 키는 `SEOUL_POSITION_API_KEY` → `SEOUL_SPARE_KEY_1` → `SEOUL_SPARE_KEY_2` 순서로만 쓴다. `ERROR-337`(일일 한도)이 오면 그 키는 그날 쉬고 다음 키로 넘어간다. 세 키가 모두 막히면 자정까지 쉰다.
- 서버가 쓰는 `SEOUL_REALTIME_API_KEY`와 `SEOUL_OPENAPI_KEY`는 읽지 않는다. 키 값은 로그와 DB에 남지 않는다(이름 `position`·`spare1`·`spare2`만 남는다).
- 수집기와 별개로, 같은 VM에서 매일 01:30에 공식 시간표를 받는 타이머(`subway-ml-official`)가 돈다(`docs/ml/timetable-changes.md` §6). 이 타이머만 일반 인증키 `SEOUL_OPENAPI_KEY`를 쓴다. VM `.env`에 그 키를 직접 더해야 돌고, 없으면 종료 코드 2로 끝날 뿐 수집기와 밤 작업에는 영향이 없다. 2026-11-17 15시에 VM에 반영했다(키 추가, 타이머 켜짐).
- 시간 계산은 코드 안에서 KST로 한다. VM의 시간대가 달라도 수집 시간은 맞지만, 아래 백업 타이머는 VM 시간대를 따르므로 KST로 맞춘다.

## 2. VM 준비 (사용자가 할 일)

### 지금 돌고 있는 VM (2026-11-16 만듦)

| 항목 | 값 |
|---|---|
| 클라우드 | Azure, 구독 Azure for Students(학교 계정), 리소스 그룹 `subway-collector-rg` |
| VM | `subway-collector`, Korea Central(서울), Ubuntu 24.04, Standard_B2ts_v2(vCPU 2, 메모리 1GB) + 스왑 1GB, 표준 SSD 30GB |
| 공인 IP | `20.214.155.56`(SSH 22번만 열림, 키로만 접속) |
| 접속 | `ssh -i ~/.ssh/subway_vm azureuser@20.214.155.56` (계정은 `azureuser`, 키는 PC의 `C:\Users\klanary\.ssh\subway_vm`) |
| 비용 | 화면 표시 VM 시간당 0.0130달러(월 약 9.5달러). 디스크(읽기·쓰기 포함)와 IP를 더해 월 18~19달러로 어림([자세히](../cost.md)). 학생 크레딧에서 빠진다 |

- Oracle Cloud는 쓰지 못해 Azure로 정했다. 학생 구독의 서울 리전에서는 무료로 알려진 B1s·B2ats_v2를 고를 수 없어("사용할 수 없음") 가장 싼 B2ts_v2를 골랐다.
- 크레딧이 떨어지면 VM이 멈춘다. Azure 포털의 구독 화면에서 남은 크레딧을 가끔 본다.
- 코드를 고친 뒤 VM에 반영: `ssh -i ~/.ssh/subway_vm azureuser@20.214.155.56 'cd ~/subway_easy && git pull && sudo systemctl restart subway-collector'`.
- 아래 명령의 `ubuntu`는 이 VM에서는 `azureuser`로 바꿔 읽는다.

### 빠른 설치 — 스크립트 한 번

VM을 만들고 SSH로 들어간 뒤 아래 두 줄이면 된다(Ubuntu 24.04 권장).

```bash
git clone <저장소 주소> ~/subway_easy
bash ~/subway_easy/server/ml/deploy/setup_vm.sh
```

- 스크립트는 시간대를 KST로 맞추고, 스왑이 없으면 1GB를 만들고, 가상 환경과 의존성(`requirements.txt`에 적힌 버전)을 깔고, `.env` 틀(아래 표의 키 이름 여섯 줄, 값은 비움)을 만들고, `systemd` 서비스와 타이머를 모두 등록한다.
- 키 확인은 `--once --any-hour`로 하므로 새벽(01:00~05:00)에 돌려도 바로 끝난다. 서비스는 그 시간에는 쉬다가 05:00에 수집을 시작한다.
- 처음에는 키가 없으므로 "아직 키가 없어 수집기를 시작하지 않았습니다"에서 멈춘다. `nano ~/subway_easy/server/.env`로 `SEOUL_POSITION_API_KEY=` 뒤에 값을 넣고 **같은 스크립트를 다시 실행**하면, 한 바퀴 불러 확인한 뒤 수집기를 시작한다.
- 스크립트는 키 값을 읽거나 출력하지 않는다(값이 있는 줄이 있는지만 본다). 여러 번 돌려도 된다.
- PC에서 돌리던 수집은 VM을 시작하기 전에 멈춘다(§6).

| `.env`의 이름 | 쓰는 곳 | 없으면 |
|---|---|---|
| `SEOUL_POSITION_API_KEY` | 수집기 | 수집을 시작하지 않는다 |
| `SEOUL_SPARE_KEY_1`, `SEOUL_SPARE_KEY_2` | 수집기 예비 키 | 한도에 걸리면 자정까지 쉰다 |
| `SEOUL_OPENAPI_KEY` | 공식 시간표 받기(01:30) | 새 시간표를 못 받는다 |
| `GITHUB_RELEASE_TOKEN` | 내보내기(03:30, §4의 토큰 만들기) | 서버가 새 운행표를 못 받는다 |
| `DISCORD_WEBHOOK_URL` | 실패·변경 알림 | 알림이 오지 않는다 |

아래는 같은 일을 손으로 하는 순서다. 스크립트를 썼다면 §5(상태 확인)로 넘어간다.

### 손으로 설치

상시 리눅스 VM이면 어디든 같다(처음에는 Oracle Cloud를 기준으로 적었다). Ubuntu 24.04(Python 3.12 포함)를 권한다. 아래에서 `ubuntu`는 VM 계정 이름이고, 다르면 바꾼다.

```bash
sudo timedatectl set-timezone Asia/Seoul
sudo apt update && sudo apt install -y python3-venv git sqlite3
git clone <저장소 주소> ~/subway_easy
cd ~/subway_easy/server
python3 -m venv .venv
.venv/bin/pip install -c requirements.txt -e .
```

키를 넣는다. **값은 직접 입력한다.** 없는 예비 키는 비워 둔다. 이름마다 쓰는 곳은 위 표에 있다. 서버의 실시간 도착 키(`SEOUL_REALTIME_API_KEY`)는 VM에 넣지 않는다.

```bash
cat > ~/subway_easy/server/.env <<'EOF'
SEOUL_POSITION_API_KEY=
SEOUL_SPARE_KEY_1=
SEOUL_SPARE_KEY_2=
SEOUL_OPENAPI_KEY=
GITHUB_RELEASE_TOKEN=
DISCORD_WEBHOOK_URL=
EOF
nano ~/subway_easy/server/.env     # 값을 채운다
chmod 600 ~/subway_easy/server/.env
```

한 바퀴만 돌려 확인한다. 오류 없이 끝나고 행 수가 나오면 된다.

```bash
cd ~/subway_easy/server
.venv/bin/python -m ml.collector --once --any-hour
sqlite3 ml_data/collector.sqlite "SELECT COUNT(*) FROM events; SELECT * FROM key_usage;"
```

## 3. `systemd` 서비스

단위 파일의 원본은 `server/ml/deploy/`에 있다(`@SERVER_DIR@`·`@USER@`는 설치 스크립트가 채운다). 아래는 계정이 `ubuntu`일 때 채워진 모습이다.

`/etc/systemd/system/subway-collector.service`:

```ini
[Unit]
Description=지금출발 열차 위치 수집기
After=network-online.target
Wants=network-online.target
OnFailure=subway-alert@%N.service

[Service]
User=ubuntu
WorkingDirectory=/home/ubuntu/subway_easy/server
ExecStart=/home/ubuntu/subway_easy/server/.venv/bin/python -m ml.collector
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now subway-collector
systemctl status subway-collector
journalctl -u subway-collector -n 50
```

- `Restart=always`라서 죽거나 VM이 다시 켜져도 다시 뜬다. 다시 뜰 때 그날 한도에 걸린 키는 `key_usage`에서 읽어 다시 쓰지 않는다.
- 01:00~05:00에는 프로세스가 떠 있는 채로 쉰다(끄지 않는다).
- 로그는 `journalctl`과 `server/ml_data/collector.log`(5MB씩 5개까지 돌려 씀) 두 곳에 남는다. 10분마다 요약 한 줄(호출, 오류, 새 이벤트 수)이 찍힌다.
- 코드를 고친 뒤에는 `git pull && sudo systemctl restart subway-collector`.

### 실패 알림

작업은 실패하면 스스로 Discord로 알린다(`ml/alerts.py`). 메모리 한도로 강제로 꺼지거나 시작도 못 하면 스스로 알릴 수 없으므로, 모든 유닛의 `OnFailure=`가 `subway-alert@.service`(`python -m ml.unit_failed`)를 불러 대신 알린다. 작업이 이미 알린 실패는 다시 알리지 않고, 같은 작업은 6시간에 한 번만 알린다. 유닛 파일을 고친 뒤에는 `git pull`만으로 바뀌지 않는다. `setup_vm.sh`를 다시 돌린다(수집기가 잠깐 다시 뜬다).

VM이 통째로 멈추면 이 알림도 멈춘다. 그래서 GitHub Actions의 `vm-watch`가 매일 08:17쯤 릴리스의 `manifest.json`을 보고, 26시간 넘게 새로 올라오지 않았으면 실패로 끝난다. GitHub가 메일로 알린다. 예약 실행은 `main` 브랜치에 있는 파일로만 돌고, 저장소에 60일 동안 활동이 없으면 GitHub가 끈다.

## 배포 서버 깨워 두기

`subway-server-keepalive.timer`가 05:00~00:50에 10분마다 `python -m ml.keepalive`를 돌린다. Render 무료 서버는 15분 동안 요청이 없으면 잠들고, 그 뒤 첫 요청을 앞단이 429로 막기도 한다. 막히면 1분 간격으로 네 번까지 묻고 결과를 적는다.

```bash
journalctl -u subway-server-keepalive -n 20
sudo systemctl disable --now subway-server-keepalive.timer   # 끄기
```

## 4. 매일 백업

`python -m ml.backup`은 세 가지를 한다.

1. 끝난 운행일(01:00부터 다음 날 01:00)마다 파일 하나를 `server/ml_data/backups/day-YYYYMMDD.sqlite.gz`로 만든다. 이미 있는 날은 건너뛴다. 그날의 이벤트와 원본 응답, 그리고 작은 표(`station_map`, `key_usage`) 전체가 들어 있다.
2. 수집 DB에는 최근 14일만 남긴다(`--keep-days`). 지우기 직전에 하루치 파일을 풀어 DB와 줄마다 견준다. 파일이 깨졌거나 DB가 그 뒤에 바뀌었으면 다시 만들고, 그래도 다르면 지우지 않고 종료 코드 1로 끝난다(Discord로 알린다).
3. 줄인 출발 기록(`points.sqlite`)도 날마다 `points-YYYYMMDD.sqlite.gz`로 만든다(하루 4.4MB). 밤 작업이 빠진 호선을 나중에 채우기도 하므로, 최근 14일의 파일은 매일 견주고 새 줄이 있으면 다시 만든다. `points.sqlite`에서는 아무것도 지우지 않는다. 백업(02:10)이 밤 작업(02:40)보다 먼저라 어제 몫은 다음 날 밤에 만든다.

- **14일이 지난 날은 하루치 파일이 VM에 있는 유일한 사본이다.** 스크립트는 이 파일을 지우지 않는다. VM 밖으로 옮긴 것을 확인한 뒤에만 사람이 지운다.
- 밤 작업은 많아야 14일 전까지만 읽으므로(`nightly.CATCH_UP_DAYS`) 시간표 계산은 같다. 더 오래된 기록이 필요한 `recover_passes`, `evaluate`, `position_eval`, `now_eval`에는 되살린 DB를 준다.
- 되살리기: `python -m ml.backup --restore 새.sqlite`. 파일을 모두 모아 수집 DB 하나로 만든다. 이미 있는 파일에는 쓰지 않는다. 줄인 출발 기록은 `--restore-points 새.sqlite`로 되살린다.
- `recover_passes`로 14일보다 오래된 날을 고쳤으면 그날의 `points-*.sqlite.gz`를 지우고 백업을 다시 돌린다. 오래된 파일은 저절로 견주지 않는다.
- 지운 자리는 새 기록이 다시 쓴다. DB 파일은 더 커지지 않을 뿐 줄지는 않는다. 줄이려면 낮에 수집기를 잠깐 멈추고 `VACUUM`을 한 번 돌린다(DB만 한 빈 공간이 필요하다).

12-23까지는 매일 DB 전체를 `collector-YYYYMMDD.sqlite.gz`로 복사하고 7개를 두었다. 하나가 1.3GB까지 커졌고, 만들 때마다 5GB쯤이 비어 있어야 해서 바꿨다. 새 스크립트는 옛 파일을 건드리지 않는다.

`/etc/systemd/system/subway-collector-backup.service`:

```ini
[Unit]
Description=지금출발 수집 DB 백업
OnFailure=subway-alert@%N.service

[Service]
Type=oneshot
User=ubuntu
WorkingDirectory=/home/ubuntu/subway_easy/server
ExecStart=/home/ubuntu/subway_easy/server/.venv/bin/python -m ml.backup
```

`/etc/systemd/system/subway-collector-backup.timer`:

```ini
[Unit]
Description=지금출발 수집 DB 백업(매일 02:10 KST)

[Timer]
OnCalendar=*-*-* 02:10:00
Persistent=true

[Install]
WantedBy=timers.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now subway-collector-backup.timer
systemctl list-timers subway-collector-backup.timer
```

### 백업을 VM 밖으로 옮기기 (사용자가 할 일)

VM이 지워지면 백업도 함께 사라진다. PC의 `server/`에서 돌리면 없거나 바뀐 파일만 `~/subway-backups`로 받는다.

```powershell
.venv\Scripts\python -m scripts.pull_backups azureuser@20.214.155.56 --key ~/.ssh/subway_vm
```

하루치 파일 두 가지와 시간표 변경 판단(`change_state.json`)을 받는다. 받은 뒤 해시를 견주고, VM의 파일은 지우지 않는다. VM의 파일이 PC의 것보다 작으면 덮지 않고 알린다. 다른 곳에 두는 값은 [비용](../cost.md#기록-보관)에 적었다. PC의 `~/subway-backups`에는 옛 방식의 백업도 두 개 있다(`collector-20261216`, `collector-20261222`). 12-02~12-08의 원본 응답은 여기에만 있으니 `collector-20261216.sqlite.gz`는 지우지 않는다.

### 디스크

- 2026-12-22 백업(37일, 이벤트 1,578만 건)으로 PC에서 쟀다. 하루치 파일은 원본이 있는 날 48~55MB, 원본이 이미 지워진 옛날은 10~13MB이고, 37개를 합쳐 1.04GB다. 처음 한 번은 281초 걸렸다(VM은 더 느리다). 다시 돌리면 바로 끝난다.
- 되살린 DB는 네 표 모두 원본과 줄마다 같았다. 최근 14일만 남긴 DB는 `VACUUM` 뒤 3.8GB에서 1.8GB가 됐다.
- 하루치 파일은 하루 50MB쯤 늘어난다. `df -h`로 남은 공간을 가끔 보고, VM 밖으로 옮긴 옛 파일을 지운다.

### 밤 작업(시간표 변경 판단)

`setup_vm.sh`는 `subway-ml-nightly.timer`(매일 02:40)도 등록한다. 전날 하루치로 시간표 변경을 판단하고 실측 시간표를 다시 만든다. 처음에는 관찰 모드다. 자세한 내용과 기록 읽는 법은 `docs/ml/timetable-changes.md`.

수집이 끊기면 다음 날 02:40에 Discord로 알린다(`collection_gaps`). 어제 자료가 통째로 없거나, 노선마다 지난 7일의 절반 넘는 날에 모으던 시간대의 정상 응답이 60건(기대의 절반)보다 적을 때다. 실측 시간표의 `as_of`에는 자료가 있는 마지막 날을 적는다. 그래서 수집이 14일 넘게 멈추면 서버가 실측 시간표를 쓰지 않는다.

### 실측 결과물 내보내기 (매일 03:30, 2026-11-18)

`setup_vm.sh`는 `subway-ml-publish.timer`도 등록한다. 매일 03:30에 `python -m ml.publish`가 열차 운행표(`trips-<시각>.json.gz`, 역 시간표와 경로 검색용: 공식 시간표 캐시 + 실측)를 만들어 올린다. 수·일에는 여기에 더해 최근 7일로 구간 시간(B2)을 호선마다 만들고, 밤 작업이 만든 실측 시간표(B1)와 함께 GitHub 릴리스 `measured-timetable`에 올린다. 서버용으로 줄인 사본(B1은 역 연결만. 시각은 운행표가 보낸다)을 빌드마다 다른 이름(`measured_timetable-<시각>.json.gz`, `segment_times-<시각>.json.gz`)으로 먼저 올리고, `manifest.json`을 바꾼 뒤 옛 파일을 지운다. 올리다 실패해도 옛 파일과 옛 manifest가 그대로 남는다. 서버는 이 릴리스를 6시간마다 확인해 받아 간다. 실패하면 Discord로 알린다.

**사용자가 할 일 — 토큰 만들기**

1. GitHub → Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token.
2. Repository access: Only select repositories → `klanary/subway_easy`. Permissions: Contents → Read and write. 만료일은 넉넉히(만료되면 내보내기가 실패하고 Discord로 알림이 온다).
3. VM에서 `nano ~/subway_easy/server/.env`로 `GITHUB_RELEASE_TOKEN=<토큰>` 한 줄을 더한다. 값은 다른 곳에 붙여 넣지 않는다.
4. 처음 한 번 손으로 돌려 확인: `sudo systemctl start subway-ml-publish && journalctl -u subway-ml-publish -n 20`. 저장소의 Releases에 `measured-timetable`이 생기면 된다.

### 신분당선은 원본 응답에서 만든다 (2026-12-18)

신분당선은 열차 번호 하나가 하루에 여러 번 오간다. 이벤트 표는 (운행일·호선·번호·역·상태)마다 한 줄만 남겨 첫 운행만 남으므로, 밤 작업은 이 노선만 원본 응답(`raw_snapshots`)을 읽어 운행으로 나눈다(`ml/passes.py`). 여러 날의 운행은 통째로 묶어 시간표를 만든다(`ml/pass_groups.py`). 묶음 이름은 실제 열차 번호가 아니라서 서버와 앱에 보내지 않는다. 검산 결과는 `docs/ml/2026-12-shinbundang-trips.md`.

- 원본은 14일만 남는다. 원본이 없는 날은 이미 저장한 신분당선 기록을 그대로 둔다.
- **처음 반영할 때 한 번** 지난 기록을 되살린다. 가장 오래된 백업을 풀어 수집 DB와 함께 준다. 낮에 돌린다(밤 작업 시간 01:00~04:00은 피한다). 낮에는 수집기가 돌고 있어 메모리가 빠듯하므로 `nice`를 붙인다.

```bash
cd ~/subway_easy/server
mkdir -p ml_data/tmp
nice -n 19 gunzip -c ml_data/backups/collector-<가장 오래된 날>.sqlite.gz > ml_data/tmp/oldest.sqlite
nice -n 19 .venv/bin/python -m ml.recover_passes --source ml_data/collector.sqlite --source ml_data/tmp/oldest.sqlite
rm -f ml_data/tmp/oldest.sqlite ml_data/tmp/oldest.sqlite-shm ml_data/tmp/oldest.sqlite-wal
```

  원본이 남은 날마다 정상 응답이 더 많은 쪽에서 신분당선 출발과 수집 횟수를 다시 뽑고, 그 밖의 날의 신분당선 기록(첫 운행만 담긴 예전 기록)과 예전 변경 판단은 지운다. 다른 노선은 건드리지 않고 수집 DB는 읽기만 한다. 수집 DB가 없거나 상태 파일이 깨졌거나 원본이 하나도 없으면 아무것도 바꾸지 않고 종료 코드 2로 멈춘다. 두 번 돌려도 결과가 같다.
- 되살린 뒤 바로 내보내려면 밤 작업을 한 번 돌리고(`sudo systemctl start subway-ml-nightly`) `nice -n 19 .venv/bin/python -m ml.publish --rebuild`를 돌린다. `--rebuild`는 요일과 상관없이 실측 시간표·구간 시간·운행표를 모두 새로 올린다. 서버는 6시간마다 새 자료를 확인한다.

## 5. 상태 확인

```bash
cd ~/subway_easy/server
sqlite3 ml_data/collector.sqlite "SELECT * FROM key_usage ORDER BY day DESC LIMIT 6;"
sqlite3 ml_data/collector.sqlite "SELECT service_date, COUNT(*) FROM events GROUP BY 1 ORDER BY 1 DESC LIMIT 7;"
sqlite3 ml_data/collector.sqlite "SELECT line, MAX(received_at) FROM raw_snapshots GROUP BY 1;"
sqlite3 ml_data/collector.sqlite "SELECT line, statn_id, statn_nm FROM station_map WHERE station_id IS NULL;"
```

- `key_usage.quota_hit_at`에 값이 있으면 그 키가 그날 한도에 걸린 것이다. **그 시각과 그때까지의 `calls`가 그 키의 실제 일일 한도**이므로 설계 문서 §0에 적는다.
- 마지막 질의에 나오는 역은 우리 역 표와 잇지 못한 이름이다. `server/scripts/build_stations.py`의 `EXTRA_ALIASES`에 더하고 역 표를 다시 만든 뒤(`python -m scripts.build_stations data/raw/station_master.json data/stations.sqlite data/raw/station_info.json data/raw/realtime_directions.json`) 수집기를 다시 띄우면, 이미 쌓인 이벤트까지 이어진다. 2026-11-15에 다섯 개(성수종착, 세종왕릉, 한국항공대, 시우, 4.19 민주묘지)를 이렇게 더했다.
- 다른 역에 **잘못 이어진** 줄도 같은 방법으로 고친다(2026-12-19). 수집기는 뜰 때마다 모든 역 연결(`station_map`)을 지금의 이름 찾기로 다시 맞추므로, 이름 찾기나 역 표를 고친 뒤 코드를 받고 수집기를 다시 띄우면 된다. 바꾼 줄은 로그에 `역을 다시 잇는다: 7호선 총신대입구(이수)(1007000736): 총신대입구 → 이수`처럼 남는다. 지금 찾지 못하는 이름은 이은 대로 둔다. 고칠 줄이 있을 때만 그동안 수집이 쉰다(이벤트 1,400만 줄에서 한 역의 이벤트를 찾는 데 14초쯤).
- 1~9호선 역은 공식 시간표가 있으면 운행표에 들어간다. 받을 역은 역 연결이 아니라 역 코드 표에서 고르므로(2026-12-19), 역 코드 표에 역이 늘었을 때만 따로 받으면 된다. `nice -n 19 .venv/bin/python -m ml.b0`(`--refresh` 없이)는 캐시에 없는 역만 받는다. 이어서 `nice -n 19 .venv/bin/python -m ml.publish`를 돌리면 새 운행표가 올라간다.

## VM을 잃었을 때 되살리기

위에서부터 차례로 한다. 자료를 되살리지 않고 1~3만 해도 수집은 다시 시작된다. 못 모은 시간의 자료는 되살릴 수 없으므로 수집부터 시작한다. 이 순서를 새 VM에서 처음부터 끝까지 해 본 적은 아직 없다.

1. **VM을 만든다.** §2의 표와 같은 크기, Ubuntu 24.04, SSH 키 접속만 연다.
2. **설치한다.** `git clone <저장소 주소> ~/subway_easy` 뒤 `bash ~/subway_easy/server/ml/deploy/setup_vm.sh`. 스왑도 여기서 만들어진다(`swapon --show`로 확인).
3. **키를 넣는다.** `nano ~/subway_easy/server/.env`로 §2 표의 여섯 이름을 채우고 같은 스크립트를 다시 돌린다. 값은 서울 열린데이터광장, GitHub 토큰, Discord 웹훅 화면에서 다시 받는다.
4. **공식 시간표를 받는다.** `cd ~/subway_easy/server && nice -n 19 .venv/bin/python -m ml.b0`. 이것만 있어도 1~9호선 운행표를 만들 수 있다.
5. **지난 자료를 되살린다**(VM 밖에 둔 백업이 있을 때만). 낮에 한다.
   - 하루치 파일(`day-*.sqlite.gz`)은 `ml_data/backups/`에 넣고 `nice -n 19 .venv/bin/python -m ml.backup --restore ml_data/restored.sqlite`.
   - 옛 방식의 백업(`collector-*.sqlite.gz`)은 DB 전체라 `gunzip -c`로 `ml_data/restored.sqlite`에 풀면 된다.
   - `sudo systemctl stop subway-collector`로 멈추고, 새로 모은 `ml_data/collector.sqlite`(와 `-wal`, `-shm`)를 다른 이름으로 옮긴 뒤 `restored.sqlite`를 그 자리에 놓고 다시 켠다. 옮겨 둔 파일에는 새 VM이 그사이 모은 자료가 있다. 합치는 스크립트는 없다.
   - 줄인 출발 기록은 `points-*.sqlite.gz`를 `ml_data/backups/`에 넣고 `nice -n 19 .venv/bin/python -m ml.backup --restore-points ml_data/points.sqlite`. 새 VM의 밤 작업이 이미 `points.sqlite`를 만들었으면 먼저 다른 이름으로 옮긴다.
   - `change_state.json`은 `ml_data/`에 그대로 놓는다. 없으면 시간표 변경 판단을 처음부터 다시 쌓는다.
6. **결과물을 만든다.** `sudo systemctl start subway-ml-nightly`가 끝난 뒤 `nice -n 19 .venv/bin/python -m ml.publish --rebuild`. 자료가 사흘보다 적으면 실측 시간표가 비므로, 되살린 자료가 없으면 `--rebuild`를 하지 말고 며칠 기다린다. 그동안 서버는 릴리스의 지난 결과를 쓴다. 그사이에는 `sudo systemctl disable --now subway-ml-publish.timer`로 내보내기를 멈춰 둔다(수·일에는 저절로 새로 만든다). 사흘치가 모이면 `enable --now`로 다시 켠다.
7. **확인한다.** §5의 질의, `systemctl list-timers 'subway-*'`(타이머 다섯 개), 다음 날 아침 `journalctl -u subway-ml-nightly -n 20`. 옛 VM이 살아 있으면 그쪽 수집기를 끈다(같은 키로 두 배를 부르지 않게).

## 6. 개발 PC(Windows)에서 돌리기 — VM 준비 전의 대안

### 한 번 돌려 보기

```powershell
cd "<저장소>\server"
.venv\Scripts\python -m ml.collector --max-minutes 75
```

`Ctrl+C`로 멈춘다(돌던 호출을 끝내고 닫는다).

### 작업 스케줄러

PC가 켜져 있는 동안 계속 돌게 한다. 로그온할 때와 매일 04:55에 시작하고, 이미 돌고 있으면 새로 띄우지 않는다. PowerShell에서 한 번 실행한다(`<저장소>`를 실제 경로로 바꾼다. 경로에 한글·공백이 있어도 된다).

```powershell
$server  = "<저장소>\server"
$action  = New-ScheduledTaskAction -Execute "$server\.venv\Scripts\python.exe" -Argument "-m ml.collector" -WorkingDirectory $server
$trigger = @((New-ScheduledTaskTrigger -AtLogOn), (New-ScheduledTaskTrigger -Daily -At 04:55))
$set     = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -StartWhenAvailable
Register-ScheduledTask -TaskName "SubwayCollector" -Action $action -Trigger $trigger -Settings $set

$backup  = New-ScheduledTaskAction -Execute "$server\.venv\Scripts\python.exe" -Argument "-m ml.backup" -WorkingDirectory $server
Register-ScheduledTask -TaskName "SubwayCollectorBackup" -Action $backup -Trigger (New-ScheduledTaskTrigger -Daily -At 02:10) -Settings (New-ScheduledTaskSettingsSet -StartWhenAvailable)
```

- 멈추기: `Stop-ScheduledTask SubwayCollector`. 지우기: `Unregister-ScheduledTask SubwayCollector`.
- PC가 절전에 들어가면 그동안은 수집이 빈다. 절전을 끄거나, 비는 시간을 감수한다. 분석은 "관측 일수 하한"으로 빈 칸을 걸러 낸다.
- PC와 VM에서 **동시에 돌리지 않는다**. 같은 키로 호출이 두 배가 된다. VM이 준비되면 PC 작업을 지운다. PC에서 모은 DB는 따로 보관하고, 합치려면 `events`를 같은 규칙(가장 이른 `event_at`)으로 넣어야 한다(합치는 스크립트는 아직 없다).

## 7. 문제 해결

| 증상 | 볼 곳 | 조치 |
|---|---|---|
| `수집기 키가 없습니다` | `server/.env` | 세 키 이름 중 하나 이상에 값을 넣는다 |
| 로그에 `쉬는 중: 쓸 수 있는 키가 없음` | `key_usage.quota_hit_at` | 세 키가 모두 한도에 걸렸다. 자정에 다시 시작한다. 예비 키를 더하거나 주기·호선을 줄인다(`--period 60`, `--exclude`) |
| `위치 API 호출 실패: ConnectTimeout` | 네트워크 | 다음 주기에 다시 부른다. 계속되면 VM의 외부 접속을 확인한다 |
| `위치 API 본문을 읽을 수 없음` | 서울시 서버 점검 | 기다린다. `key_usage.errors`에 세어진다 |
| `역을 잇지 못함` | `station_map` | §5의 별칭 추가 |
| 디스크가 찬다 | `du -sh ml_data` | 하루치 파일을 VM 밖으로 옮기고, 온전한지 확인한 뒤 VM에서 지운다 |
