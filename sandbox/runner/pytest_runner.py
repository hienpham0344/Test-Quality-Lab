"""Run each pytest invocation in a disposable process with bounded IPC."""

import contextlib
import hashlib
import json
import os
import pathlib
import selectors
import signal
import sys
import tempfile
import time

_RESULT_LIMIT = 8 * 1024 * 1024
_LOG_LIMIT = 64 * 1024


def _remove_tree(name, parent=None):
    # Never follow a symlink created by the test, even during recursive cleanup.
    fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    try:
        with os.scandir(fd) as entries:
            for entry in entries:
                if entry.is_dir(follow_symlinks=False):
                    _remove_tree(entry.name, fd)
                else:
                    os.unlink(entry.name, dir_fd=fd)
    finally:
        os.close(fd)
    os.rmdir(name, dir_fd=parent)


def _pytest(directory, source, tests, baseline):
    os.environ.clear()
    os.environ.update(
        PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
        HOME=str(directory),
        TMPDIR=str(directory),
    )
    sys.dont_write_bytecode = True
    import coverage
    import pytest
    from metrics import coverage as measurement
    from metrics import validity

    # Stop pytest from looking for configuration or conftest in a shared tmp parent.
    (directory / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    (directory / "target.py").write_bytes(source)
    (directory / "test_generated.py").write_bytes(tests)
    os.chdir(directory)
    sys.path[0] = str(directory)
    junit = directory / "junit.xml"
    plugin = validity._Collector()
    if baseline:
        cov = coverage.Coverage(
            branch=True,
            source=["target"],
            data_file=str(directory / ".coverage"),
            config_file=False,
        )
        cov.start()
    try:
        code = int(
            pytest.main(
                [
                    "-q",
                    "--disable-warnings",
                    "--no-header",
                    "-p",
                    "no:cacheprovider",
                    f"--junitxml={junit}",
                    "test_generated.py",
                ],
                plugins=[plugin],
            )
        )
    finally:
        if baseline:
            cov.stop()
    result = {
        "exit_code": code,
        "nodeids": plugin.nodeids,
        "outcomes": plugin.outcomes,
    }
    if code in (0, 1):
        with junit.open("rb") as stream:
            result["junit"] = stream.read(2 * 1024 * 1024 + 1).decode("utf-8").strip()
        if baseline:
            try:
                result["coverage"] = measurement._report(cov, directory)
            except Exception:
                result["coverage"] = None
    return result


def _child(trusted_fd, pipes, directory, source, tests, baseline, timeout):
    log_r, log_w, res_r, res_w = pipes
    try:
        os.close(trusted_fd)
        os.close(log_r)
        os.close(res_r)
        os.dup2(log_w, 1)
        os.dup2(log_w, 2)
        os.close(log_w)
        os.setpgid(0, 0)
        signal.signal(signal.SIGALRM, signal.SIG_DFL)
        signal.setitimer(signal.ITIMER_REAL, timeout)
        result = _pytest(directory, source, tests, baseline)
        sys.stdout.flush()
        sys.stderr.flush()
        with os.fdopen(res_w, "wb") as stream:
            stream.write(json.dumps(result, allow_nan=False).encode())
        os._exit(result["exit_code"])
    except BaseException:
        os._exit(3)


def _drain(pid, log_r, res_r, deadline):
    logs, data = bytearray(), bytearray()
    expired = False
    with selectors.DefaultSelector() as selector:
        selector.register(log_r, selectors.EVENT_READ, (logs, _LOG_LIMIT))
        selector.register(res_r, selectors.EVENT_READ, (data, _RESULT_LIMIT + 1))
        try:
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    expired = True
                    break
                # Also poll when pipes close early or a descendant retains a writer.
                events = selector.select(min(0.025, remaining))
                for key, _ in events:
                    chunk = os.read(key.fd, 65536)
                    if not chunk:
                        selector.unregister(key.fd)
                        continue
                    target, limit = key.data
                    target.extend(chunk[: limit - len(target)])
                if not events or not selector.get_map():
                    if os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT):
                        # A final write can race the preceding select timeout.
                        if not selector.select(0):
                            break
        finally:
            # Reap only after killing descendants to prevent PID reuse.
            with contextlib.suppress(ProcessLookupError):
                os.killpg(pid, signal.SIGKILL)
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)
            _, status = os.waitpid(pid, 0)
    if logs:
        print(
            logs.decode("utf-8", "replace").replace("<<<TQL-", "[TQL-MARKER-SCRUBBED]"),
            file=sys.stderr,
        )
    code = os.waitstatus_to_exitcode(status)
    if expired or code == -signal.SIGALRM:
        raise TimeoutError("pytest phase timed out")
    if code not in (0, 1, 2, 5) or len(data) > _RESULT_LIMIT:
        raise ValueError("pytest phase failed")
    phase = json.loads(data)
    if (
        not isinstance(phase, dict)
        or type(phase.get("exit_code")) is not int
        or phase["exit_code"] != code
    ):
        raise ValueError("inconsistent child status")
    return phase


@contextlib.contextmanager
def _pipe():
    reader, writer = os.pipe()
    with (
        os.fdopen(reader, "rb", buffering=0) as read,
        os.fdopen(writer, "wb", buffering=0) as write,
    ):
        yield read, write


def _run_phase(trusted_fd, tmp_dir, source, tests, timeout, *, baseline=False):
    import policy

    prefix = "tql-phase-" if baseline else "tql-mut-"
    deadline = time.monotonic() + timeout
    directory = pathlib.Path(tempfile.mkdtemp(dir=tmp_dir, prefix=prefix))
    try:
        with _pipe() as (log_r, log_w), _pipe() as (res_r, res_w):
            pipes = (log_r.fileno(), log_w.fileno(), res_r.fileno(), res_w.fileno())
            pid = os.fork()
            if pid == 0:
                _child(trusted_fd, pipes, directory, source, tests, baseline, timeout)
            log_w.close()
            res_w.close()
            result = _drain(pid, log_r, res_r, deadline)
        # Reject persistent changes to either file before accepting measurements.
        policy._workspace_inputs(
            {
                "workspace_dir": directory,
                "source_sha256": hashlib.sha256(source).hexdigest(),
                "artifact_sha256": hashlib.sha256(tests).hexdigest(),
            }
        )
        return result
    finally:
        _remove_tree(directory)
