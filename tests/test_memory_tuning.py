import pytest

from lector.memory_tuning import MALLOC_VAR, ensure_malloc_tuning


class Exec:
    def __init__(self, fail=False):
        self.calls = []
        self.fail = fail

    def __call__(self, path, argv, env):
        self.calls.append((path, list(argv), dict(env)))
        if self.fail:
            raise OSError("sin permiso")


def test_macos_relaunches_with_large_cache_off():
    run = Exec()
    ensure_malloc_tuning({"HOME": "/h"}, ["main.py", "--x"], "darwin", "/py", run)
    assert run.calls == [("/py", ["/py", "main.py", "--x"], {"HOME": "/h", MALLOC_VAR: "0"})]


def test_already_set_does_not_relaunch():
    run = Exec()
    ensure_malloc_tuning({MALLOC_VAR: "0"}, ["main.py"], "darwin", "/py", run)
    assert run.calls == []


@pytest.mark.parametrize("platform", ["win32", "linux"])
def test_other_platforms_untouched(platform):
    run = Exec()
    ensure_malloc_tuning({}, ["main.py"], platform, "/py", run)
    assert run.calls == []


def test_relaunch_failure_keeps_starting():
    run = Exec(fail=True)
    ensure_malloc_tuning({}, ["main.py"], "darwin", "/py", run)  # no lanza
    assert len(run.calls) == 1
