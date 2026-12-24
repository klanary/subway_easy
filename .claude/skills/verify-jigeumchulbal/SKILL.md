---
name: verify-jigeumchulbal
description: 지금출발(subway_easy)의 안드로이드 앱, 웹 화면, 중계 서버를 진짜로 켜서 사용자처럼 조작하고 증거를 남긴다. "잘 되는지 봐 줘", "망가뜨려 봐", 배포·릴리스 전, 도착·경로·검색·알림·루틴 코드를 바꾼 뒤, 시험은 통과하는데 실제 화면이 의심스러울 때 쓴다.
---

# 지금출발 검증

시험 통과는 시작일 뿐이다. 진짜 서버와 앱을 켜서 쓰고, 일부러 고장을 낸 뒤, **사용자가 무엇을 보는지**로 판단한다. 점검만 한다. 찾은 버그는 보고하고, 고치기·커밋·배포는 사용자가 시켰을 때만 한다.

- **주 화면**: 안드로이드 앱(`android/`). 에뮬레이터 `pixel8`에서 이름이 다른 점검용 앱(`….jigeumchulbal.probe`)을 조작한다. 원래 앱과 `local.properties`는 건드리지 않는다.
- **곁 화면**: 웹 화면 `/`와 API `/v1/*`(`server/`). 앱 없이도 볼 수 있다.
- **도구**: `scripts/verify.py` 하나로 켜고, 살피고, 조작하고, 끈다. 명령 전체는 인자 없이 부르면 나온다.
- **기능 지도**: [features/README.md](features/README.md). 조작하기 전에 읽고, 볼 기능의 파일을 그대로 따라 한다.

명령은 Git Bash용이다. Bash의 현재 폴더는 호출 사이에 바뀔 수 있으니 저장소 최상위에서 이렇게 시작한다.

```bash
cd "$(git rev-parse --show-toplevel)"; V="server/.venv/Scripts/python .claude/skills/verify-jigeumchulbal/scripts/verify.py"
```

## 무엇을 볼까

| 바뀐 곳 | 할 것 |
|---|---|
| `server/` | 시험, `sweep`, `up --server` 뒤 [웹](features/web.md)과 `api` |
| `android/` | 시험, `up` 뒤 바뀐 기능의 지도 파일, 고장 표 |
| 둘 다, 릴리스 전, "다 봐 줘" | 전부. 지도의 모든 기능 |

시험은 서로 상관없으니 한꺼번에 돌리고 종료 코드를 따로 찍는다(`| tail`은 실패를 0으로 감춘다).

```bash
P="$PWD/server/.venv/Scripts/python"; L=$(mktemp -d); run() { n=$1; shift; "$@" > "$L/$n" 2>&1; echo "$n 종료 코드 $?"; }
(cd server && run ruff "$P" -m ruff check .) &
(cd server && run integration "$P" -m pytest -q -p no:cacheprovider tests/integration) &
(cd server && run unit "$P" -m pytest -q -p no:cacheprovider tests/unit) &
(cd android && run android ./gradlew testDebugUnitTest assembleDebug --console=plain) &
wait; tail -n 4 "$L"/*
```

## Launch

```bash
$V up            # 서버(127.0.0.1:18000) + 에뮬레이터 + 점검용 앱
$V up --server   # 서버만. 웹·API 점검에는 이것으로 충분하다
```

준비되면 마지막 줄에 `증거 폴더: …`가 나온다. 그 전에 끝나면 까닭을 말하고 종료 코드 1이다. `up`은 여러 번 불러도 된다. 코드를 고친 뒤 다시 부르면 바뀐 것만 다시 켜거나 만든다.

필요한 것: `server/.venv`(없으면 `cd server && python -m venv .venv && .venv/Scripts/python -m pip install -c requirements.txt -e ".[dev]"`), `server/.env`의 `SEOUL_REALTIME_API_KEY`(없으면 실시간 대신 시간표만 나온다), Android SDK와 `pixel8` AVD, JDK. DB와 운행표는 저장소에 들어 있어 따로 채울 것이 없다.

**한 번에 하나만 돈다.** 포트 18000과 에뮬레이터를 함께 쓰기 때문이다. `up`은 다른 프로그램이 포트를 쓰거나 에뮬레이터가 여러 대면 건드리지 않고 멈춘다. 평소 개발 서버(8000)와는 부딪히지 않는다.

## Doctor

```bash
$V doctor
```

읽기만 한다. 서버가 이번 점검의 것인지, 서버와 앱이 **지금 코드**인지, 실시간 키가 통하는지, 입력기·시간대·인터넷이 맞는지 본다. 이상한 일이 생기면 앱을 의심하기 전에 이것부터 부른다. `BAD` 옆에 고칠 방법이 나온다.

## Drive

앱은 화면의 글자와 접근성 이름으로 조작한다. `--`로 이으면 한 번에 돌고, 안 되면 그 자리에서 지금 화면을 보이고 멈춘다.

```bash
$V app fresh -- tap "어디로 갈까요?" -- wait "역 이름 또는 초성" -- tap "역 이름 또는 초성" -- type ㅅㅊ -- wait 시청 -- tap 시청 -- wait 출발로 -- proof sheet
$V api v1/stations/search q=ㅅㅊ      # 앞에 /를 붙이지 않는다
$V web web-sicheong 시청              # 웹 화면을 그 역으로 연 그림과 글자
```

웹에서 직접 치고 누르는 것은 브라우저 도구로 `http://127.0.0.1:18000/`을 열어 한다([web.md](features/web.md)).

`sweep`은 서버를 따로 띄워 자동으로 돌린다. `up`이 필요 없다(약 30초).

```bash
$V sweep         # normal, input, fault를 동시에. 이름을 적으면 그것만
```

- **normal**: 진짜 서울시 응답. 출력된 열차와 경로를 **직접 읽는다.** 그 역의 노선·방향이 다 있는지, 행선지와 걸린 시간이 상식적인지는 스크립트가 모른다.
- **input**: 이상한 입력, 분당 60번 제한, 동시 요청, 무작위 경로 60개. 실패하면 출력된 `PROBE_SEED=값`을 앞에 붙여 되풀이한다.
- **fault**: 서울시 응답을 12가지로 망가뜨리고, 끊겼다가 돌아오는 것도 본다.

`FAIL`은 의심이다. 스택은 증거 폴더의 `*.err`에 있다. 한 요청으로 줄여 다시 내 보고, 서버 잘못인지 스크립트의 기대가 틀렸는지 정한다.

### 망가뜨리기

`$V fault 값`으로 서울시 응답을 바꾼다(`live`가 정상). 고장마다 `app fresh`로 시작하고 **앞에서 안 연 역**을 연다. 서버가 답을 20초 기억한다.

| 고장 | 사용자에게 이렇게 보여야 한다 |
|---|---|
| `fault refused`, `fault html` | 1~9호선은 "시간표" 표시와 함께 열차가 나온다 |
| `fault timeout` | "불러오는 중이에요" 뒤 약 11초에 시간표 |
| `app net off` | "인터넷에 연결되어 있지 않아요."와 [다시 시도]. `app net on` 뒤 누르면 살아난다 |
| `fault stop`(우리 서버가 꺼짐) | 끝없이 돌지 않고 오류와 [다시 시도]. `up`으로 켠 뒤 누르면 살아난다 |
| 출발 알림을 켠 채 `fault refused` | 알림이 남아 있다(`app alerts`) |
| `app rotate 1`, `app home -- kill -- start` | 보던 화면이나 홈이 뜬다. 죽지 않는다(`app crashes`) |

여기서 멈추지 말고, 이번에 바뀐 코드가 가장 싫어할 상황을 두세 개 더 만든다. 끝에 `fault live`로 돌린다.

## Evidence

`.verify/runs/<시작 시각>/`에 쌓인다. 스스로 git에서 빠지고, `down`이 지우지 않는다.

- `commands.log`: 부른 명령과 시각, 실패, 알림. `이름.png`와 `이름.txt`(`app proof`, `web`), `api-NN.json`, `server.log`
- `sweep`은 `<시작 시각>-sweep/`에 따로 남긴다.

증거의 기준:

- 사용자가 가는 길로 간다. 내부 함수나 점검용 주소(`/_verify`)로 증명하지 않는다.
- 누르기 전과 뒤를 모두 `proof`로 남긴다. 마지막 화면만으로는 부족하다.
- 그림은 Read로 열어 겹침·잘림을 본다. 글자만 보면 놓친다.
- 화면 밖의 결과도 본다: 알림은 `app alerts`, 저장은 앱을 `fresh`로 다시 켠 뒤, 서버 호출은 `server.log`.
- 고장(`fault`)은 바깥의 서울시 API에서만 낸다. 우리 서버와 앱은 언제나 진짜다.

## Cleanup

```bash
$V down
```

서버는 스스로 끝나게 하고, 점검용 앱을 지우고, 입력기·시간대·화면 회전·인터넷을 되돌린다. 에뮬레이터는 `up`이 켰을 때만 끈다. 이름으로 프로세스를 죽이지 않는다. 실패한 시도 뒤에도 부른다. 끝나면 증거 폴더가 남았는지, `git status --short`가 시작할 때와 같은지 본다.

## 보고

1. **결론** 한 줄: 잘 된다 / 문제 N개 / 여기까지만 확인했다
2. **찾은 문제**: 사용자가 겪는 일, 되풀이하는 명령, 원인 줄(`파일:줄`), 얼마나 일어날 법한지
3. **해 본 것과 결과**: 실제로 돌린 것만. 기능 이름과 증거 파일
4. **못 본 것**: 지도에서 건너뛴 길과 까닭, 그리고 아래에서 해당하는 것

이 방법으로 볼 수 없는 것: 도착 시각이 실제 열차와 맞는지, 실제 폰의 절전과 재부팅 뒤 루틴(`docs/measurements/device-checklist.md`), 진짜 키보드가 화면을 가리는 모습(점검용 입력기는 화면이 없다), 배포된 서버와 VM(`/health`의 `commit`으로 어느 코드인지 먼저 본다).

TalkBack을 켠 채 `app tap`으로 누른 것은 TalkBack 확인이 아니다. adb의 누르기는 TalkBack을 거치지 않는다. 에뮬레이터 콘솔의 `event mouse X Y 0 1|0`으로 진짜 터치를 낸다.

## Helpers

- `scripts/verify.py`: 위의 모든 명령. 파이썬 기본 라이브러리만 쓴다.
- `scripts/sweep.py`: 서버를 띄우고 고장을 내는 곳. 고장 종류는 `FAULTS`, 이상한 입력은 `BAD_INPUT`에 더한다. `verify.py`가 부른다.
- `scripts/probe.init.gradle.kts`, `scripts/probe-app/`: 점검용 앱의 이름·서버 주소·한글 입력기. `up`이 쓴다.
