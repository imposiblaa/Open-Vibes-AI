"""gmsh holds global state and installs a SIGINT handler, so it can only be used
by one thread at a time and can't install signals off the main thread. Every
use goes through ``session()``."""

import contextlib
import threading

_lock = threading.RLock()


@contextlib.contextmanager
def session():
    import gmsh

    with _lock:
        main = threading.current_thread() is threading.main_thread()
        gmsh.initialize(["-noenv"], interruptible=main)
        try:
            gmsh.option.setNumber("General.Terminal", 0)
            gmsh.option.setNumber("General.Verbosity", 0)
            yield gmsh
        finally:
            gmsh.finalize()
