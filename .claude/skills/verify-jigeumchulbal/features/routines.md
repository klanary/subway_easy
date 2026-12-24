# 루틴

매일 타는 길의 요일과 시각을 정해 두면 그 시각에 [출발 알림](./departure-alert.md)이 저절로 시작된다.

## Sub-features

- `routine-create`: 경로에서 루틴을 만들고, 그 시각에 타게 될 열차를 미리 본다.
- `routine-fires`: 정한 시각에 앱을 열지 않아도 알림이 시작된다.
- `routine-list`: 목록에서 보고, 켜고 끄고, 지운다.

## How to get to it (user POV)

- 경로 상세 위쪽의 시계 버튼([루틴으로 만들기]).
- 노선도 홈의 [루틴 전체 보기]에서 루틴을 눌러 고친다.

## Driving it with verify.py

Preconditions:

- 바탕 조건. `$V doctor`에 "시간대가 한국이다"가 ok다.
- 오늘이 월~금이다. 주말이면 저장하기 전에 오늘 요일 칩을 누른다.
- 경로 상세가 열려 있다([출발 알림](./departure-alert.md)의 "상세까지 가기").

- **만들기.** `$V app tap "루틴으로 만들기" -- wait "이 시각에 타게 될 열차" -- ui -- proof routine-new`. 월~금이 `v`, 시각이 `08:00`, 미리보기 열차가 08:00에 걷는 시간을 더한 뒤다.
- **시각 바꾸기.** 3분 뒤로 바꾼다. 아래를 한 번에 부른다. 시각 칸이 바뀌고, 미리보기 열차가 그 시각 뒤로 바뀐다.

  ```bash
  read H M <<< "$(server/.venv/Scripts/python -c "from datetime import datetime, timedelta; print((datetime.now() + timedelta(minutes=3)).strftime('%H %M'))")"
  $V app tap 08:00 -- wait "Switch to text input" -- tap "Switch to text input" -- wait "Type in time" -- xy 290 1305 -- clear -- type $H -- xy 421 1305 -- clear -- type $M -- tap OK -- wait "$H:$M" -- tap 0분 -- sleep 2 -- ui -- proof routine-filled
  ```
- **저장.** `$V app tap 저장 -- wait "루틴으로 만들기" -- fresh -- ui -- proof routine-saved`. 홈 아래 패널에 "HH:MM 시청 → 종로3가"가 있다.
- **저절로 시작.** 앱을 뒤로 보내고 알림이 뜰 때까지(길어도 4분) 5초마다 본다. `$V app home; for i in $(seq 40); do date +%T; $V app alerts | tee /dev/stderr | grep -q 방면 && break; sleep 5; done`. 정한 시각 전에는 "알림 없음", 지나면 10초쯤 안에 "시청 1호선 종각 방면 / 다음 열차 …"가 나온다.
- **끝내고 지우기.** `$V app start -- sleep 1 -- ui`. 진행 화면이면 [종료]를 누른다. 홈이면 "통학 알림 진행 중" 배너를 눌러 들어간다. 그 뒤 `$V app fresh -- tap "루틴 전체 보기" -- wait "루틴" -- long "월 화 수 목 금" -- wait "이 루틴을 지울까요?" -- proof routine-delete -- tap 삭제 -- wait "등록한 루틴이 없어요"`.

## Gotchas

- 새 에뮬레이터는 GMT다. 시간대가 한국이 아니면 08:00 루틴에 17시 열차가 미리보기로 나온다. 앱 버그가 아니다. `$V up`이 맞춰 준다.
- 시각 창의 칸은 좌표로 누른다(pixel8: 시 290 1305, 분 421 1305). 다르면 `$V app ui`로 숫자의 좌표를 본다.
- 목록에서 "시청 → 종로3가"로 누르면 이름에 같은 글자가 든 켜기·끄기 스위치가 눌린다. 요일 줄("월 화 수 목 금 · …")을 누른다.
- 시각이 지난 루틴은 홈 아래 패널에 나오지 않는다. [루틴 전체 보기]에서 본다.
- `clear`를 빼면 옛 숫자 뒤에 붙는다.
- `reset`은 루틴까지 지운다. 저장을 확인할 때는 `fresh`를 쓴다.
- 실제 폰의 절전과 재부팅 뒤 동작은 볼 수 없다.
