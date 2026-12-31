"""Single-owner Linux render supervision and durable local reconciliation."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import resource
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path


class RenderError(ValueError):
    """Only static diagnostics are persisted."""


@dataclass(frozen=True)
class Limits:
    memory_mb: int = 4096
    cpus: int = 2
    threads: int = 2
    cpu_seconds: int = 5400
    timeout: int = 3600
    temp_mb: int = 4096
    reserve_mb: int = 4096
    concurrency: int = 1

    @classmethod
    def load(cls, root: Path):
        path = root / "worker.json"
        if path.is_symlink():
            raise RenderError("unsafe configuration")
        if not path.exists():
            return cls()
        if not path.is_file() or path.stat().st_size > 4096:
            raise RenderError("invalid configuration")
        config = json.loads(path.read_text(encoding="utf8"))
        ceilings = dict(
            memory_mb=16384,
            cpus=8,
            threads=16,
            cpu_seconds=86400,
            timeout=43200,
            temp_mb=65536,
            reserve_mb=262144,
            concurrency=4,
        )
        if not isinstance(config, dict) or any(
            type(v) is not int or not 1 <= v <= ceilings.get(k, 0) for k, v in config.items()
        ):
            raise RenderError("invalid worker limit")
        return cls(**config)


def checksum(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1048576), b""):
            h.update(chunk)
    return h.hexdigest()


def sync(path: Path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def lock(stack: ExitStack, path: Path):
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        return False
    stack.callback(os.close, fd)
    return True


@dataclass
class Job:
    folder: Path
    limits: Limits
    deadline: float
    stale: Callable[[], bool] | None = None

    def log(self, event, **fields):
        with (self.folder / "events.jsonl").open("a", encoding="utf8") as log:
            print(json.dumps(dict(time=time.time(), event=event, **fields)), file=log)

    def check(self):
        if time.monotonic() >= self.deadline:
            raise RenderError("job deadline exceeded")
        if (self.stale and self.stale()) or (self.folder / "cancel").exists():
            raise RenderError("render canceled")
        if shutil.disk_usage(self.folder).free < self.limits.reserve_mb << 20:
            raise RenderError("disk reserve reached")

    def publish(self, temp: Path, dest: Path, key: str):
        sync(temp)
        sync(temp.parent)
        if temp.stat().st_size > self.limits.temp_mb << 20:
            raise RenderError("temporary file budget exceeded")
        record = self.folder / "ready.json"
        with tempfile.NamedTemporaryFile(mode="w", dir=self.folder, delete=False) as out:
            json.dump(dict(key=key, name=dest.name, sha256=checksum(temp)), out)
        sync(Path(out.name))
        os.replace(out.name, record)
        sync(self.folder)
        self.check()
        os.link(temp, dest)
        sync(dest.parent)
        self.log("published_to_workspace", size=dest.stat().st_size)

    def recover(self, dest: Path, key: str):
        record = self.folder / "ready.json"
        if not record.exists():
            return False
        data = json.loads(record.read_text(encoding="utf8"))
        if data["name"] != dest.name or data["key"] != key:
            raise RenderError("use the original render request for reconciliation")
        if dest.is_symlink():
            raise RenderError("unsafe output")
        if not dest.exists():
            # A power loss may have happened after verification but before link.
            for candidate in self.folder.glob("work-*/review.mp4"):
                if (
                    not candidate.parent.is_symlink()
                    and candidate.is_file()
                    and not candidate.is_symlink()
                    and checksum(candidate) == data["sha256"]
                ):
                    os.link(candidate, dest)
                    sync(dest.parent)
                    break
        if not dest.exists():
            return False
        if not dest.is_file() or checksum(dest) != data["sha256"]:
            raise RenderError("recovery checksum mismatch")
        self.log("reconciled")
        return True


current: ContextVar[Job | None] = ContextVar("job", default=None)


@contextmanager
def supervise(root: Path, identity: str):
    if (
        not identity
        or Path(identity).name != identity
        or identity in (".", "..")
        or any(p.is_symlink() for p in (root, *root.parents))
    ):
        raise RenderError("unsafe job identity")
    limits = Limits.load(root)
    base = root / ".jobs"
    folder = base / identity
    for directory in (base, folder):
        if directory.is_symlink():
            raise RenderError("unsafe job path")
        directory.mkdir(mode=0o700, exist_ok=True)
    with ExitStack() as stack:
        if not lock(stack, folder / "lock"):
            raise RenderError("job already running")
        if not any(lock(stack, base / f"slot-{i}") for i in range(limits.concurrency)):
            raise RenderError("all render slots busy")
        for name in ("events.jsonl", "ready.json"):
            path = folder / name
            if path.is_symlink() or (
                path.exists() and (not path.is_file() or path.stat().st_nlink != 1)
            ):
                raise RenderError("unsafe job file")
        job = Job(folder, limits, time.monotonic() + limits.timeout)
        token = current.set(job)
        stack.callback(current.reset, token)
        job.log("start", limits=vars(limits))
        try:
            job.check()
            yield job
        except BaseException as exc:
            job.log("failed", error=type(exc).__name__)
            raise
        else:
            job.log("finish")


unsupervised: ContextVar[Limits | None] = ContextVar("unsupervised", default=None)


def limits():
    job = current.get()
    return job.limits if job else unsupervised.get() or Limits()


def run(args: list[str], timeout: float, progress: Path | None = None, frames: int = 0) -> str:
    return capture(args, timeout, progress, frames).decode("utf8")


def capture(
    args: list[str], timeout: float, progress: Path | None = None, frames: int = 0
) -> bytes:
    job = current.get()
    policy = limits()
    command = [
        sys.executable,
        "-I",
        "-S",
        str(Path(__file__).with_name("_limits.py")),
        str(os.getpid()),
        str(policy.memory_mb),
        str(policy.cpus),
        str(policy.cpu_seconds),
        str(policy.temp_mb),
        *args,
    ]
    start = time.monotonic()
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    last = 0
    with subprocess.Popen(
        command,
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    ) as proc:
        try:
            while True:
                if job:
                    job.check()
                if time.monotonic() - start >= timeout:
                    raise RenderError("media process timed out")
                try:
                    output, _ = proc.communicate(timeout=0.25)
                    break
                except subprocess.TimeoutExpired:
                    if progress and progress.exists():
                        with progress.open("rb") as stream:
                            stream.seek(max(0, progress.stat().st_size - 2048))
                            for line in stream.read().splitlines():
                                if line.startswith(b"frame=") and line[6:].isdigit():
                                    pct = min(99, int(line[6:]) * 100 // frames)
                                    if pct > last:
                                        print(f"Encoding {pct}%", file=sys.stderr, flush=True)
                                        if job:
                                            job.log("progress", percent=pct)
                                        last = pct
                        if (
                            sum(f.stat().st_size for f in progress.parent.iterdir())
                            > policy.temp_mb << 20
                        ):
                            raise RenderError("temporary file budget exceeded") from None
        finally:
            if proc.poll() is None:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.wait()
            after = resource.getrusage(resource.RUSAGE_CHILDREN)
            if job:
                job.log(
                    "encode" if progress else Path(args[0]).name,
                    seconds=time.monotonic() - start,
                    cpu=after.ru_utime + after.ru_stime - usage.ru_utime - usage.ru_stime,
                    peak_child_kib=after.ru_maxrss,
                    code=proc.returncode,
                )
        if job:
            job.check()
        if proc.returncode:
            raise RenderError("native media command failed, inspect worker log")
        return output
