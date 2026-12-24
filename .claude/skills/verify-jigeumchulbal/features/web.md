# 웹 화면

설치하지 않고 역을 찾아 다음 열차를 보는 한 쪽짜리 화면이다. 주소의 `?station=역`으로 바로 열 수 있다.

## Sub-features

- `web-home`: 앱 소개와 검색 칸을 보인다.
- `web-search`: 이름·초성으로 역을 찾는다.
- `web-station`: 고른 역의 방향별 다음 열차를 보이고 20초마다 새로 읽는다.
- `web-fallback`: 실시간이 끊기면 "시간표"로 보인다.

## How to get to it (user POV)

- 서버 주소 `/`를 연다.
- `/?station=시청`처럼 역이 든 주소를 연다.

## Driving it with verify.py

Preconditions:

- `$V up --server`(또는 `$V up`)와 `$V doctor`가 끝났다.

- **첫 화면.** `$V web web-home`. "앱 받기"와 "여기서는 다음 열차만 맛보기로 볼 수 있어요"가 있다.
- **역 주소.** `$V web web-sicheong 시청`. `시청`, "HH:MM:SS 기준", 네 방향과 "실시간" 표시가 있고, 앱 소개는 사라진다.
- **검색 조작.** 브라우저 도구로 `http://127.0.0.1:18000/`을 연다. `find`로 `역 이름 검색` 칸의 ref를 얻어 누르고 `ㄱㄴ`을 친다. 1초 뒤 `강남`, `가능` 버튼이 나온다. `강남`을 누르면 주소가 `?station=강남`이 되고 2호선과 신분당선 열차가 나온다. `get_page_text`로 읽어 보고에 옮긴다.
- **실시간이 끊김.** `$V fault refused; $V web web-refused 충무로; $V fault live`. 표시가 "시간표"이고 시각이 "HH:MM"이다.

## Gotchas

- `$V web`은 창 없는 새 크롬으로 연다. 사용자의 크롬과 섞이지 않지만 누르거나 치지는 못한다. 조작은 브라우저 도구로 한다.
- 브라우저 도구의 ref는 화면이 바뀌면 달라진다. 누르기 직전에 `find`를 다시 부른다.
- 같은 역을 20초 안에 다시 열면 고장 전의 답이 나온다.
