"""지금출발 점검 도구. server/.venv의 파이썬으로 돌린다. 어느 폴더에서 불러도 된다.

  up [--server]        점검 서버(18000), 에뮬레이터, 점검용 앱을 켠다. 코드가 바뀐 것만 다시 만든다.
                       --server면 서버만(웹·API 점검)
  doctor               지금 켜진 것을 믿고 조작해도 되는지 본다(읽기만). 하나라도 나쁘면 종료 코드 1
  app 명령 [-- 명령]…   점검용 앱을 조작한다(아래)
  api 경로 [이름=값]…   서버에 물어 본문을 보이고 증거로 남긴다. 예: api v1/stations/search q=ㅅㅊ
                       경로 앞에 /를 붙이지 않는다(Git Bash가 윈도우 경로로 바꾼다)
  web 이름 [역]         웹 화면을 새 크롬(headless)으로 열어 그림과 글자를 남긴다
  fault [값]           서울시 응답을 망가뜨린다. live면 정상, stop이면 우리 서버를 끈다(up으로 다시 켠다). 값 없이 부르면 고를 수 있는 값을 보인다
  sweep [normal|input|fault]…  서버를 따로 띄워 자동 점검(up이 필요 없다)
  down                 켠 것을 끄고 에뮬레이터 설정을 되돌린다. 증거는 남긴다

app 명령(`--`로 이으면 차례로 돈다. 하나라도 안 되면 거기서 멈추고 종료 코드 1):
  fresh                앱 자료는 그대로 두고 노선도 홈에서 새로 시작
  reset                앱 자료(루틴·즐겨찾기·최근 검색)까지 지우고 새로 시작
  ui                   화면의 글자와 좌표. 표시: * 누를 수 있음, x 꺼짐, v 켜짐·골라짐
  tap 글자 [N]          똑같은 글자를 먼저, 없으면 들어 있는 글자를 누른다. N은 몇 번째(1부터)
  long 글자 | xy X Y | swipe X1 Y1 X2 Y2 | back | home | sleep 초
  type 글자             지금 칸에 글자를 넣는다(한글 됨)
  clear                지금 칸을 비운다
  wait 글자 [초]        나올 때까지 기다린다(기본 15초)
  gone 글자 [초]        사라질 때까지 기다린다
  proof 이름            증거: 이름.png(화면)와 이름.txt(글자)
  alerts               앱이 띄워 둔 알림
  crashes              앱이 죽은 기록. 있으면 종료 코드 1
  rotate 0|1 | net on|off | stop | start | kill | adb 인자…
"""

import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
SERVER, ANDROID = REPO / "server", REPO / "android"
HOME = REPO / ".verify"  # 스스로 .gitignore를 둔다. 저장소에는 올라가지 않는다
STATE = HOME / "state.json"
FAULT = HOME / "fault.txt"

PORT = 18000
BASE = f"http://127.0.0.1:{PORT}"
AVD = "pixel8"
PACKAGE = "io.github.klanary.jigeumchulbal.probe"
ACTIVITY = f"{PACKAGE}/io.github.klanary.jigeumchulbal.MainActivity"
KST = "Asia/Seoul"
KEYBOARD = f"{PACKAGE}/verify.ProbeKeyboard"
APK = ANDROID / "app/build/probe/outputs/apk/debug/app-debug.apk"
SDK = Path(os.environ.get("ANDROID_HOME") or Path(os.environ["LOCALAPPDATA"]) / "Android/Sdk")
ADB = str(SDK / "platform-tools/adb")
FAULTS = ["live", "offline", "timeout", "refused", "http500", "http429", "html", "json-null",
          "json-list", "empty", "nodata", "quota", "rows-null", "rows-weird", "stop"]  # fmt: skip
DETACHED = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP


# ---- 상태 -----------------------------------------------------------------------


def load() -> dict:
    return json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}


def save(state: dict) -> None:
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")


def need_run() -> dict:
    return load() or sys.exit("켜진 점검이 없다. 먼저 verify.py up")


def run_dir() -> Path:
    return Path(need_run()["dir"])


def log(line: str) -> None:
    with (run_dir() / "commands.log").open("a", encoding="utf-8") as f:
        f.write(f"{datetime.now():%H:%M:%S} {line}\n")


def newest(*roots: Path) -> float:
    """가장 늦게 고친 소스의 시각."""
    files = (f for r in roots for f in ([r] if r.is_file() else r.rglob("*")))
    return max(f.stat().st_mtime for f in files if f.is_file() and "__pycache__" not in f.parts)


def server_source() -> float:
    return newest(SERVER / "app", SERVER / "data", HERE / "sweep.py")


def app_source() -> float:
    return newest(ANDROID / "app/src/main", ANDROID / "app/build.gradle.kts",
                  ANDROID / "gradle/libs.versions.toml", HERE / "probe-app",
                  HERE / "probe.init.gradle.kts")  # fmt: skip


# ---- 서버 -----------------------------------------------------------------------


def get(path: str, params: dict | None = None, timeout: float = 30) -> tuple[int, str]:
    url = BASE + urllib.parse.quote(path, safe="/%")
    if params:
        url += "?" + urllib.parse.urlencode(params)
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def identity() -> dict | None:
    """18000번에 있는 서버가 스스로 밝힌 이름. 아무도 없으면 None, 남의 서버면 {}."""
    try:
        status, body = get("/_verify", timeout=5)
    except OSError:
        return None
    return json.loads(body) if status == 200 else {}


def start_server(state: dict) -> None:
    who = identity()
    if who is not None and who.get("run") != state["run"]:
        sys.exit(f"{PORT}번을 다른 프로그램이 쓰고 있다. 끄지 않고 멈춘다: {who}")
    if who and state.get("server_at", 0) > server_source():
        return print("서버: 이미 최신 코드로 켜져 있다")
    if who:
        stop_server()
    FAULT.write_text("live", encoding="utf-8")
    state["server_at"] = time.time()
    with (Path(state["dir"]) / "server.log").open("ab") as out:
        subprocess.Popen(
            [sys.executable, str(HERE / "sweep.py"), "serve", str(FAULT), str(PORT), state["run"]],
            cwd=SERVER, stdin=subprocess.DEVNULL, stdout=out, stderr=out, creationflags=DETACHED,
        )  # fmt: skip
    until = time.time() + 40
    # 실측 자료(measured)까지 받아야 신분당선 같은 노선이 차고, 첫 경로 검색은 운행표를 읽느라 느리다
    while not (who := identity()) or not who["measured"]:
        if time.time() > until:
            sys.exit(f"서버가 40초 안에 준비되지 않았다: {who}. {state['dir']}/server.log를 본다")
        time.sleep(0.3)
    get("/v1/routes", {"from": "강남", "to": "시청"})
    print(f"서버: {BASE} 준비됨")


def stop_server() -> None:
    FAULT.write_text("stop", encoding="utf-8")
    until = time.time() + 15
    while identity() is not None:
        if time.time() > until:
            sys.exit(f"{PORT}번 서버가 멈추지 않는다")
        time.sleep(0.3)


# ---- 에뮬레이터와 앱 --------------------------------------------------------------


def adb(*args: str, check: bool = True, timeout: float = 60) -> bytes:
    done = subprocess.run([ADB, "-e", *args], capture_output=True, timeout=timeout)
    if check and done.returncode:
        sys.exit(f"adb {' '.join(args)}: {(done.stderr or done.stdout).decode('utf-8', 'replace')}")
    return done.stdout


def shell(*args: str, **options) -> str:
    return adb("shell", *args, **options).decode("utf-8", "replace").strip()


def emulators() -> list[str]:
    out = subprocess.run([ADB, "devices"], capture_output=True, text=True).stdout
    return re.findall(r"^(emulator-\d+)\s", out, re.M)


def start_emulator(state: dict) -> None:
    found = emulators()
    if len(found) > 1:
        sys.exit(f"에뮬레이터가 여러 대다: {found}. 하나만 남긴다")
    if not found:
        with (Path(state["dir"]) / "emulator.log").open("ab") as out:
            subprocess.Popen(
                [str(SDK / "emulator/emulator"), "-avd", AVD, "-no-snapshot-save", "-no-boot-anim"],
                stdin=subprocess.DEVNULL, stdout=out, stderr=out, creationflags=DETACHED,
            )  # fmt: skip
        state["owns_emulator"] = True
        save(state)
    until = time.time() + 180
    while not emulators() or shell("getprop", "sys.boot_completed", check=False) != "1":
        if time.time() > until:
            sys.exit("에뮬레이터가 3분 안에 켜지지 않았다")
        time.sleep(1)
    whose = "" if state.get("owns_emulator") else " (원래 켜져 있던 것. down이 끄지 않는다)"
    print("에뮬레이터: 준비됨" + whose)


def build(state: dict) -> None:
    if APK.exists() and APK.stat().st_mtime > app_source():
        return print("앱: 이미 최신 코드로 만들어져 있다")
    out = Path(state["dir"]) / "build.log"
    env = os.environ | {
        "VERIFY_PROBE_APP": str(HERE / "probe-app"),
        "VERIFY_SERVER_URL": f"http://10.0.2.2:{PORT}/",
    }
    with out.open("wb") as f:
        code = subprocess.run(
            [str(ANDROID / "gradlew.bat"), "-I", str(HERE / "probe.init.gradle.kts"),
             ":app:assembleDebug", "--console=plain"],
            cwd=ANDROID, env=env, stdin=subprocess.DEVNULL, stdout=f, stderr=f,
        ).returncode  # fmt: skip
    if code:
        tail = out.read_text("utf-8", "replace").splitlines()[-30:]
        sys.exit("앱 빌드 실패:\n" + "\n".join(tail))
    APK.touch()  # 바뀐 것이 없으면 gradle이 파일을 다시 쓰지 않는다
    print("앱: 만들었다")


def install(state: dict) -> None:
    if "device_before" not in state:  # down이 되돌릴 값
        keys = ("secure default_input_method", "system accelerometer_rotation", "system user_rotation",
                "global auto_time_zone")
        state["device_before"] = {k: shell("settings", "get", *k.split()) for k in keys}
        state["timezone_before"] = timezone()
        save(state)
    if state.get("installed_at", 0) < APK.stat().st_mtime or not installed():
        adb("install", "-r", str(APK), timeout=180)
        state["installed_at"] = time.time()
        shell("pm", "grant", PACKAGE, "android.permission.POST_NOTIFICATIONS")
        shell("appops", "set", PACKAGE, "SCHEDULE_EXACT_ALARM", "allow")
        adb("logcat", "-b", "crash", "-c")
    use_keyboard()
    shell("settings", "put", "global", "auto_time_zone", "0")
    set_timezone(KST)  # 새 에뮬레이터는 GMT다. 그대로면 루틴 시각과 미리보기가 9시간 어긋난다
    print("앱: 깔았다")


def timezone() -> str:
    return shell("getprop", "persist.sys.timezone")


def set_timezone(zone: str) -> None:
    shell("cmd", "alarm", "set-timezone", zone)


def use_keyboard() -> None:
    """앱을 강제로 끄면 같은 패키지의 입력기도 풀린다. 켤 때마다 다시 고른다."""
    until = time.time() + 20
    while KEYBOARD not in shell("ime", "list", "-a", "-s"):  # 깐 직후에는 시스템이 아직 모른다
        if time.time() > until:
            sys.exit(f"시스템이 점검용 입력기를 찾지 못했다: {KEYBOARD}")
        time.sleep(0.5)
    shell("ime", "enable", KEYBOARD)
    shell("ime", "set", KEYBOARD)


def installed() -> bool:
    return PACKAGE in shell("pm", "list", "packages", PACKAGE)


# ---- 앱 조작 ---------------------------------------------------------------------

Node = tuple[str, tuple[int, int], str]


def nodes() -> list[Node]:
    """(글자, 가운데 좌표, 표시)."""
    for _ in range(4):  # 화면이 움직이는 동안은 읽히지 않는다
        raw = adb("exec-out", "uiautomator dump /dev/tty", check=False).decode("utf-8", "replace")
        if "</hierarchy>" in raw:
            break
        time.sleep(1)
    else:
        sys.exit(f"화면을 읽지 못했다: {raw[:200]}")
    out: list[Node] = []

    def visit(n, off: bool, clickable: bool) -> None:
        off = off or n.get("enabled") == "false"
        clickable = clickable or n.get("clickable") == "true"
        on = "true" in (n.get("checked"), n.get("selected"))
        text = n.get("text") or n.get("content-desc")
        if not text and n.get("checkable") == "true":
            text = "(칩·스위치)"  # 글자가 따로 떨어져 있다. 켜짐(v)을 보려고 남긴다
        if text:
            x1, y1, x2, y2 = map(int, re.findall(r"-?\d+", n.get("bounds")))
            mark = "*" * clickable + "x" * off + "v" * on
            out.append((text, ((x1 + x2) // 2, (y1 + y2) // 2), mark))
        for child in n:
            visit(child, off, clickable)

    for top in ET.fromstring(raw[raw.index("<?xml") : raw.index("</hierarchy>") + 12]):
        visit(top, False, False)
    return out


def listing(seen: list[Node]) -> str:
    return "\n".join(f"{x:>5},{y:<5}{mark:<3} {text!r}" for text, (x, y), mark in seen)


def find(text: str, nth: str = "1") -> tuple[str, str]:
    seen = nodes()
    hits = [n for n in seen if n[0] == text] or [n for n in seen if text in n[0]]
    if len(hits) < int(nth):
        sys.exit(f"화면에 '{text}'이 {nth}개 없다. 지금 화면:\n{listing(seen)}")
    _, (x, y), mark = hits[int(nth) - 1]
    if "x" in mark:
        sys.exit(f"'{text}'은 꺼져 있어 누를 수 없다. 지금 화면:\n{listing(seen)}")
    return str(x), str(y)


def wait_for(text: str, seconds: str, present: bool) -> None:
    until = time.time() + float(seconds)
    while True:
        seen = nodes()
        if any(text in t for t, _, _ in seen) == present:
            return
        if time.time() > until:
            what = "나오지 않았다" if present else "사라지지 않았다"
            sys.exit(f"'{text}'이 {seconds}초 안에 {what}. 지금 화면:\n{listing(seen)}")


def app(name: str, *args: str) -> None:
    if name in ("fresh", "reset"):
        if name == "reset":  # pm clear는 권한도 지운다
            shell("pm", "clear", PACKAGE)
            shell("pm", "grant", PACKAGE, "android.permission.POST_NOTIFICATIONS")
        app("stop")
        app("start")
        wait_for("어디로 갈까요?", "20", True)
        time.sleep(1)  # 노선도 그림이 뜰 때까지
    elif name == "start":
        use_keyboard()
        shell("am", "start", "-W", "-n", ACTIVITY)
    elif name == "stop":
        shell("am", "force-stop", PACKAGE)
    elif name == "kill":  # 시스템이 메모리를 비운 것처럼. 앱이 뒤에 있을 때만 듣는다
        shell("am", "kill", PACKAGE)
    elif name == "ui":
        print(listing(nodes()))
    elif name == "tap":
        shell("input", "tap", *find(*args))
    elif name == "long":
        at = find(*args)
        shell("input", "swipe", *at, *at, "800")
    elif name == "xy":
        shell("input", "tap", *args)
    elif name == "swipe":
        shell("input", "swipe", *args, "300")
    elif name in ("back", "home"):
        shell("input", "keyevent", f"KEYCODE_{name.upper()}")
    elif name == "sleep":
        time.sleep(float(args[0]))
    elif name == "type":
        text = base64.b64encode(args[0].encode()).decode()
        out = shell("am", "broadcast", "-a", "verify.TEXT", "-p", PACKAGE, "--es", "b64", text)
        if "result=1" not in out:
            sys.exit(f"글자가 들어가지 않았다. 입력 칸을 먼저 누른다: {out}")
    elif name == "clear":
        shell("input", "keyevent", "KEYCODE_MOVE_END", *["KEYCODE_DEL"] * 40)
    elif name in ("wait", "gone"):
        wait_for(args[0], args[1] if len(args) > 1 else "15", name == "wait")
    elif name == "proof":
        path = run_dir() / args[0]
        Path(f"{path}.png").write_bytes(adb("exec-out", "screencap", "-p"))
        text = f"{datetime.now():%Y-%m-%d %H:%M:%S}\n{listing(nodes())}\n"
        Path(f"{path}.txt").write_text(text, encoding="utf-8")
        print(f"{path}.png, .txt")
    elif name == "alerts":
        text = shell("dumpsys", "notification", "--noredact")
        found = [
            " / ".join(re.findall(r"android\.(?:title|text)=\w+ \((.*)\)", record))
            for record in text.split("NotificationRecord(")[1:]
            if f"pkg={PACKAGE}" in record[:200]
        ]
        print("\n".join(found) or "알림 없음")
        log("  알림: " + ("; ".join(found) or "없음"))
    elif name == "crashes":
        text = adb("logcat", "-d", "-b", "crash").decode("utf-8", "replace")
        if PACKAGE in text:
            sys.exit(text)
        print("앱이 죽은 기록 없음")
    elif name == "rotate":
        shell("settings", "put", "system", "accelerometer_rotation", "0")
        shell("settings", "put", "system", "user_rotation", args[0])
    elif name == "net":
        shell("cmd", "connectivity", "airplane-mode", "disable" if args[0] == "on" else "enable")
    elif name == "adb":
        print(adb(*args).decode("utf-8", "replace"))
    else:
        sys.exit(f"모르는 app 명령 '{name}'\n{__doc__}")


# ---- 명령 -----------------------------------------------------------------------


def make_home() -> None:
    HOME.mkdir(exist_ok=True)
    (HOME / ".gitignore").write_text("*\n", encoding="utf-8")


def up(*args: str) -> None:
    make_home()
    state = load()
    if not state:
        run = f"{datetime.now():%Y%m%d-%H%M%S}"
        state = {"run": run, "dir": str(HOME / "runs" / run)}
        Path(state["dir"]).mkdir(parents=True)
        save(state)
    only_server = "--server" in args
    jobs = [start_server] if only_server else [start_server, start_emulator, build]
    with ThreadPoolExecutor() as pool:  # 서로 상관없는 준비라 함께 한다
        results = [pool.submit(job, state) for job in jobs]
    failed = [str(e) for r in results if (e := r.exception())]
    save(state)
    if failed:
        sys.exit("\n".join(failed))
    if not only_server:
        install(state)
        save(state)
    print(f"증거 폴더: {state['dir']}")


def doctor() -> None:
    state, bad = need_run(), []

    def check(name: str, ok: bool, fix: str = "") -> bool:
        print(f"{'ok  ' if ok else 'BAD '} {name}" + ("" if ok else f" → {fix}"))
        if not ok:
            bad.append(name)
        return ok

    who = identity()
    ours = bool(who) and who.get("run") == state["run"]
    if check(f"{PORT}번 서버가 이번 점검({state['run']})의 것", ours, f"up. 응답: {who}"):
        check("서버가 지금 코드로 켜졌다", state["server_at"] > server_source(), "up")
        check("실측 자료를 받았다", who["measured"], "인터넷과 server.log")
        print(f"     고장: {who['fault']}")
        if who["fault"] == "live":
            status, body = get("/v1/stations/시청/arrivals")
            groups = json.loads(body).get("groups", []) if status == 200 else []
            sources = sorted({g["source"] for g in groups})
            check(f"시청 도착에 실시간이 있다: {status} {sources}", "realtime" in sources,
                  "01:00~05:00이면 정상. 아니면 server/.env의 키와 서울시 상태")  # fmt: skip
    if "installed_at" in state:
        found = emulators()
        if check(f"에뮬레이터가 한 대다: {found}", len(found) == 1, "하나만 남기고 up"):
            keyboard = shell("settings", "get", "secure", "default_input_method")
            airplane = shell("settings", "get", "global", "airplane_mode_on")
            check("점검용 앱이 깔려 있다", installed(), "up")
            check("앱이 지금 코드로 만들어졌다", state["installed_at"] > app_source(), "up")
            check("한글 입력기가 켜져 있다", keyboard == KEYBOARD, f"up. 지금: {keyboard}")
            check(f"시간대가 한국이다: {timezone()}", timezone() == KST, "up")
            check("인터넷이 켜져 있다", airplane != "1", "app net on")
    else:
        print("     앱 없이 서버만 켠 점검이다")
    sys.exit(1 if bad else 0)


def api(path: str, *pairs: str) -> None:
    params = dict(p.split("=", 1) for p in pairs)
    started = time.perf_counter()
    status, body = get("/" + path, params)
    took = time.perf_counter() - started
    try:
        body = json.dumps(json.loads(body), ensure_ascii=False, indent=1)
    except ValueError:
        pass
    n = len(list(run_dir().glob("api-*.json"))) + 1
    saved = run_dir() / f"api-{n:02}.json"
    saved.write_text(body, encoding="utf-8")
    log(f"  → {status}, {took:.2f}초, {saved.name}")
    print(f"{status} {took:.2f}초 {saved}\n{body[:6000]}")


def web(name: str, station: str = "") -> None:
    chrome = shutil.which("chrome") or r"C:\Program Files\Google\Chrome\Application\chrome.exe"
    url = BASE + "/" + (f"?station={urllib.parse.quote(station)}" if station else "")
    path = run_dir() / name

    def shoot(*how: str) -> str:
        # 새 프로필이라 사용자의 크롬과 섞이지 않는다
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile:
            return subprocess.run(
                [chrome, "--headless", f"--user-data-dir={profile}", "--window-size=500,1400",
                 "--virtual-time-budget=6000", *how, url],
                capture_output=True, timeout=60,
            ).stdout.decode("utf-8", "replace")  # fmt: skip

    with ThreadPoolExecutor() as pool:
        picture = pool.submit(shoot, f"--screenshot={path}.png")
        dom = pool.submit(shoot, "--dump-dom").result()
        picture.result()
    body = re.sub(r"(?s)<(script|style)\b.*?</\1>", "", dom[dom.find("<body") :])
    body = re.sub(r"(?s)<(\w+)[^>]*\shidden\b[^>]*>.*?</\1>", "", body)
    text = re.sub(r"\s*\n\s*", "\n", re.sub(r"<[^>]+>", "\n", body)).strip()
    Path(f"{path}.txt").write_text(f"{url}\n{text}\n", encoding="utf-8")
    print(f"{path}.png, .txt\n{text}")


def fault(value: str = "") -> None:
    if value not in FAULTS:
        sys.exit(f"고를 수 있는 값: {' '.join(FAULTS)}")
    FAULT.write_text(value, encoding="utf-8")
    print(f"서울시 응답: {value}. 서버가 답을 20초 기억하니 아직 안 연 역으로 본다")


def sweep(*parts: str) -> None:
    make_home()
    out = HOME / "runs" / f"{datetime.now():%Y%m%d-%H%M%S}-sweep"
    out.mkdir(parents=True)

    def one(part: str) -> int:
        command = [sys.executable, str(HERE / "sweep.py"), part]
        with (out / f"{part}.txt").open("wb") as f, (out / f"{part}.err").open("wb") as err:
            return subprocess.run(command, cwd=SERVER, stdout=f, stderr=err).returncode

    names = parts or ("normal", "input", "fault")
    with ThreadPoolExecutor() as pool:
        codes = list(pool.map(one, names))
    for name in names:
        print((out / f"{name}.txt").read_text(encoding="utf-8"))
    print(f"종료 코드 {dict(zip(names, codes))}. 증거: {out}")
    sys.exit(1 if any(codes) else 0)


def down() -> None:
    state = need_run()
    who = identity()
    if who and who.get("run") == state["run"]:
        stop_server()
        print("서버를 껐다")
    if "device_before" in state and len(emulators()) == 1:
        app("net", "on")
        set_timezone(state["timezone_before"])
        for key, value in state["device_before"].items():
            if value == "null":
                shell("settings", "delete", *key.split())
            else:
                shell("settings", "put", *key.split(), value)
        if installed():
            adb("uninstall", PACKAGE)
        print("에뮬레이터 설정을 되돌리고 점검용 앱을 지웠다")
    if state.get("owns_emulator") and emulators():
        adb("emu", "kill")
        until = time.time() + 30
        while emulators() and time.time() < until:
            time.sleep(1)
        print("에뮬레이터를 껐다" if not emulators() else "에뮬레이터가 아직 꺼지는 중이다")
    FAULT.unlink(missing_ok=True)
    STATE.unlink()
    print(f"증거는 남아 있다: {state['dir']}")


def main() -> None:
    commands = {"up": up, "doctor": doctor, "api": api, "web": web,
                "fault": fault, "sweep": sweep, "down": down}  # fmt: skip
    name, *args = sys.argv[1:] or [""]
    if name == "app":
        if "installed_at" not in need_run():
            sys.exit("앱이 깔려 있지 않다. 먼저 verify.py up")
        steps: list[list[str]] = [[]]
        for arg in args:
            if arg == "--":
                steps.append([])
            else:
                steps[-1].append(arg)
        for step in filter(None, steps):
            log("app " + " ".join(step))
            try:
                app(*step)
            except SystemExit as e:
                if e.code:
                    log(f"  실패: {str(e.code).splitlines()[0]}")
                raise
    elif name in commands:
        if name in ("api", "web", "fault"):
            log(" ".join([name, *args]))
        commands[name](*args)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
