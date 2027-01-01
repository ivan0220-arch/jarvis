import errno
import os

from pathlib import Path
from threading import RLock


class RuntimeLockBusy(RuntimeError):
    pass


class RuntimeInstanceLock:
    """Cooperative single-instance lock on a local filesystem."""

    def __init__(self, path):
        self._path = Path(path).resolve()
        self._file = None
        self._guard = RLock()

    @property
    def acquired(self):
        with self._guard:
            return self._file is not None

    def acquire(self):
        with self._guard:
            if self._file is not None:
                raise RuntimeError("Lock already acquired")

            file = self._path.open("a+b")

            try:
                file.seek(0)

                if os.name == "nt":
                    import msvcrt

                    msvcrt.locking(
                        file.fileno(),
                        msvcrt.LK_NBLCK,
                        1,
                    )

                elif os.name == "posix":
                    import fcntl

                    fcntl.flock(
                        file.fileno(),
                        fcntl.LOCK_EX | fcntl.LOCK_NB,
                    )

                else:
                    raise RuntimeError("Unsupported operating system")

            except OSError as exc:
                file.close()

                if exc.errno in (
                    errno.EACCES,
                    errno.EAGAIN,
                    errno.EDEADLK,
                ):
                    raise RuntimeLockBusy(
                        "Runtime already locked"
                    ) from None

                raise

            except BaseException:
                file.close()
                raise

            self._file = file

    def release(self):
        with self._guard:
            if self._file is None:
                return

            file = self._file
            self._file = None

            try:
                file.seek(0)

                if os.name == "nt":
                    import msvcrt

                    msvcrt.locking(
                        file.fileno(),
                        msvcrt.LK_UNLCK,
                        1,
                    )

                elif os.name == "posix":
                    import fcntl

                    fcntl.flock(
                        file.fileno(),
                        fcntl.LOCK_UN,
                    )

            finally:
                file.close()

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.release()
