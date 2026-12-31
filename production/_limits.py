"""Linux child launcher. Invoked with an isolated interpreter before exec."""

import ctypes
import os
import resource
import signal
import sys


def siblings(cpu):
    """Hardware threads sharing a core, or None where Linux does not say."""
    try:
        path = f"/sys/devices/system/cpu/cpu{cpu}/topology/thread_siblings_list"
        with open(path, encoding="ascii") as stream:
            text = stream.read().strip()
        found: list = []
        for part in text.split(","):
            first, _, last = part.partition("-")
            found.extend(range(int(first), int(last or first) + 1))
        return tuple(found)
    except (OSError, ValueError):
        return None


def choose(allowed, count, topology=siblings):
    """Prefer separate physical cores. Two threads of one core are not two CPUs of work."""

    def rank(cpu):
        shared = [other for other in topology(cpu) or (cpu,) if other in allowed]
        return (sorted(shared).index(cpu) if cpu in shared else 0, cpu)

    return sorted(sorted(allowed, key=rank)[:count])


def main():
    parent, memory, cpus, seconds, storage = map(int, sys.argv[1:6])
    # PR_SET_PDEATHSIG plus a check for death before prctl.
    if ctypes.CDLL(None).prctl(1, signal.SIGKILL, 0, 0, 0) or os.getppid() != parent:
        sys.exit(125)
    os.sched_setaffinity(0, choose(os.sched_getaffinity(0), cpus))
    os.nice(8)
    for key, value in [
        (resource.RLIMIT_AS, memory << 20),
        (resource.RLIMIT_CPU, seconds),
        (resource.RLIMIT_FSIZE, storage << 20),
        (resource.RLIMIT_CORE, 0),
    ]:
        resource.setrlimit(key, (value, value))
    os.execv(sys.argv[6], sys.argv[6:])


if __name__ == "__main__":
    main()
