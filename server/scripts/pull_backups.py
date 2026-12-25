"""VM의 하루치 백업을 이 PC로 옮긴다. VM이 사라져도 기록이 남게 한다.

사용법 (server/에서):
    python -m scripts.pull_backups 사용자@VM주소 --key ~/.ssh/subway_vm

없거나 바뀐 파일만 받는다. 받은 파일은 해시를 견준 뒤에 제 이름을 붙인다. VM의 파일은 읽기만 한다.
VM의 파일이 PC의 것보다 작으면 받지 않고 종료 코드 1로 알린다. VM을 새로 만들어 하루의 일부만
다시 모은 파일이 온전한 사본을 덮지 않게 한다.
"""

import argparse
import hashlib
import os
import shlex
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

REMOTE_DIR = "subway_easy/server/ml_data"
# 시간표 변경 판단(change_state.json)도 다시 만들 수 없다. 크기가 작아 통째로 받는다.
_LIST = (
    "for f in backups/day-*.sqlite.gz backups/points-*.sqlite.gz change_state.json; do"
    ' [ -f "$f" ] && stat -c "%s %Y %n" "$f"; done; true'
)

Run = Callable[[str, BinaryIO | None], bytes]  # (VM에서 돌릴 명령, 출력을 받을 파일) → 출력


@dataclass(frozen=True)
class RemoteFile:
    path: str
    size: int
    mtime: int

    @property
    def name(self) -> str:
        return self.path.rsplit("/", 1)[-1]


def ssh(host: str, key: str | None, remote_dir: str) -> Run:
    options = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=20"]
    if key:
        options += ["-i", str(Path(key).expanduser())]

    def run(command: str, out: BinaryIO | None = None) -> bytes:
        done = subprocess.run(
            ["ssh", *options, host, f"cd {shlex.quote(remote_dir)} && {command}"],
            stdout=out or subprocess.PIPE,
            check=True,
        )
        return done.stdout or b""

    return run


def listing(run: Run) -> list[RemoteFile]:
    files = []
    for line in run(_LIST, None).decode().splitlines():
        size, mtime, path = line.split(" ", 2)
        files.append(RemoteFile(path, int(size), int(mtime)))
    return files


def _fetch(run: Run, file: RemoteFile, target: Path) -> None:
    part = target.with_name(f".{target.name}.part")
    path = shlex.quote(file.path)
    try:
        with open(part, "wb") as out:
            run(f"cat {path}", out)
        with open(part, "rb") as got:
            digest = hashlib.file_digest(got, "sha256").hexdigest()
        if run(f"sha256sum {path}", None).decode().split()[0] != digest:
            raise OSError("받은 내용이 VM의 파일과 다릅니다")
        os.utime(part, (file.mtime, file.mtime))
        part.replace(target)
    finally:
        part.unlink(missing_ok=True)


def pull(run: Run, out_dir: Path) -> tuple[list[RemoteFile], list[str]]:
    """(받은 파일, 받지 못한 파일과 까닭)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    fetched: list[RemoteFile] = []
    problems: list[str] = []
    for file in listing(run):
        target = out_dir / file.name
        if target.exists():
            have = target.stat()
            if (have.st_size, int(have.st_mtime)) == (file.size, file.mtime):
                continue
            if file.name.endswith(".gz") and file.size < have.st_size:
                problems.append(f"{file.name}: VM의 파일이 더 작아 덮지 않았습니다")
                continue
        try:
            _fetch(run, file, target)
        except (OSError, subprocess.CalledProcessError) as e:
            problems.append(f"{file.name}: {e}")
            continue
        fetched.append(file)
    return fetched, problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="VM의 하루치 백업을 PC로 옮긴다")
    parser.add_argument("host", help="사용자@주소")
    parser.add_argument("--key", help="SSH 키 파일")
    parser.add_argument("--remote-dir", default=REMOTE_DIR)
    parser.add_argument("--out", default="~/subway-backups")
    args = parser.parse_args(argv)
    out_dir = Path(args.out).expanduser()
    try:
        fetched, problems = pull(ssh(args.host, args.key, args.remote_dir), out_dir)
    except subprocess.CalledProcessError as e:
        print(f"VM에서 목록을 읽지 못했습니다(종료 코드 {e.returncode})", file=sys.stderr)
        return 2
    size = sum(f.size for f in fetched) / 1_000_000
    print(f"{len(fetched)}개({size:.1f}MB)를 {out_dir}에 받았습니다")
    for line in problems:
        print(line, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
