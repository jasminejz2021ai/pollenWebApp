"""Gunicorn configuration for Render deployment.

preload_app imports the Flask app ONCE in the master process, then forks
workers. This guarantees every worker has the identical, fully-registered
route table (fixing intermittent 404s from a half-initialized worker) and
halves memory use by loading NumPy/SciPy a single time before forking, which
matters on Render's 512MB free tier.
"""

import ctypes
import os
import sys


def _tune_glibc_malloc():
    """Keep big NumPy temporaries from pinning RSS on glibc (Render runs Linux).

    By default glibc raises its mmap threshold after the first large free, so
    later 600x600 arrays come from the heap and are never returned, and every
    request thread gets its own arena. Fixing the threshold sends full-grid
    arrays (~2.9 MB) straight back to the OS, and two arenas bound the
    per-thread fragmentation. The threshold stays above the plume kernels'
    256 KB chunk temporaries: mmapping each of those costs fresh page faults
    thousands of times per field. Set before the app is preloaded so the
    forked worker inherits it.
    """
    if not sys.platform.startswith("linux"):
        return
    try:
        libc = ctypes.CDLL("libc.so.6")
    except OSError:
        return
    M_TRIM_THRESHOLD, M_MMAP_THRESHOLD, M_ARENA_MAX = -1, -3, -8
    libc.mallopt(M_ARENA_MAX, int(os.environ.get("MALLOC_ARENA_MAX", "2")))
    libc.mallopt(M_MMAP_THRESHOLD, 1024 * 1024)
    libc.mallopt(M_TRIM_THRESHOLD, 8 * 1024 * 1024)


_tune_glibc_malloc()

# The container reports the host's core count, so OpenBLAS (bundled separately
# with NumPy and SciPy) would size a thread pool and buffers per host core.
for _var in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_var, "1")

bind = f"0.0.0.0:{os.environ.get('PORT', '5001')}"

preload_app = True

# One worker: the wind and concentration caches live in process memory, and a
# second worker on a fraction of a CPU would only recompute the same fields.
workers = int(os.environ.get("WEB_CONCURRENCY", "1"))
threads = int(os.environ.get("GUNICORN_THREADS", "4"))
worker_class = "gthread"

timeout = 120
graceful_timeout = 30
keepalive = 5

accesslog = "-"
errorlog = "-"
loglevel = "info"
