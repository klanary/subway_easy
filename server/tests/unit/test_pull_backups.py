import hashlib

import pytest

from scripts.pull_backups import pull

DAY = "backups/day-20261120.sqlite.gz"
POINTS = "backups/points-20261120.sqlite.gz"
STATE = "change_state.json"


class Vm:
    """VM에 있는 파일(내용, 고친 시각)과 PC가 읽어 간 파일."""

    def __init__(self):
        self.files = {DAY: (b"day" * 100, 1000), POINTS: (b"points", 1000), STATE: (b"{}", 1000)}
        self.read: list[str] = []
        self.garble = False

    def __call__(self, command, out):
        verb, _, path = command.partition(" ")
        if verb == "cat":
            body = self.files[path][0]
            self.read.append(path)
            out.write(body[:-1] if self.garble else body)
            return b""
        if verb == "sha256sum":
            return f"{hashlib.sha256(self.files[path][0]).hexdigest()}  {path}\n".encode()
        return "".join(f"{len(b)} {t} {p}\n" for p, (b, t) in self.files.items()).encode()


@pytest.fixture
def vm():
    return Vm()


def test_the_first_pull_brings_everything(vm, tmp_path):
    fetched, problems = pull(vm, tmp_path / "b")
    assert (len(fetched), problems) == (3, [])
    got = {p.name: p.read_bytes() for p in (tmp_path / "b").iterdir()}
    assert got == {path.split("/")[-1]: body for path, (body, _) in vm.files.items()}


def test_the_next_pull_brings_only_new_or_changed_files(vm, tmp_path):
    pull(vm, tmp_path)
    vm.read.clear()
    vm.files["backups/day-20261121.sqlite.gz"] = (b"new", 2000)
    vm.files[POINTS] = (b"points + a line", 2000)
    vm.files[STATE] = (b"", 2000)  # 판단 기록은 줄어들 수도 있다
    assert pull(vm, tmp_path)[1] == []
    assert sorted(vm.read) == ["backups/day-20261121.sqlite.gz", POINTS, STATE]


def test_a_damaged_transfer_leaves_no_file(vm, tmp_path):
    vm.garble = True
    fetched, problems = pull(vm, tmp_path)
    assert (fetched, len(problems)) == ([], 3)
    assert list(tmp_path.iterdir()) == []


def test_a_smaller_file_from_a_new_vm_does_not_replace_the_copy(vm, tmp_path):
    pull(vm, tmp_path)
    vm.files[DAY] = (b"day", 9000)
    fetched, problems = pull(vm, tmp_path)
    assert fetched == [] and "day-20261120" in problems[0]
    assert (tmp_path / "day-20261120.sqlite.gz").read_bytes() == b"day" * 100
