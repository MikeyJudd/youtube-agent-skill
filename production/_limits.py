"""Linux child launcher. Invoked with an isolated interpreter before exec."""

import ctypes
import os
import resource
import signal
import sys


def main():
    parent, memory, cpus, seconds, storage = map(int, sys.argv[1:6])
    # PR_SET_PDEATHSIG plus a check for death before prctl.
    if ctypes.CDLL(None).prctl(1, signal.SIGKILL, 0, 0, 0) or os.getppid() != parent:
        sys.exit(125)
    os.sched_setaffinity(0, sorted(os.sched_getaffinity(0))[:cpus])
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
