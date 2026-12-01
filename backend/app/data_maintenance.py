"""Cross-worker admission barrier for destructive dataset maintenance."""

import hashlib
import logging
import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import wraps
from pathlib import Path
from time import monotonic, sleep
from typing import BinaryIO, ParamSpec, TypeVar
from uuid import uuid4

from fastapi import HTTPException

from app.config import settings
from app.processing_activity import file_lock

logger = logging.getLogger(__name__)


def maintenance_root() -> Path:
    storage = Path(settings.UPLOAD_STORAGE_DIR).resolve()
    key = hashlib.sha256(str(storage).encode()).hexdigest()[:20]
    root = storage.parent / ".runtime" / "maintenance" / key
    root.mkdir(parents=True, exist_ok=True)
    return root


def data_revision() -> str:
    root = maintenance_root()
    if (root / "revision-invalid").exists():
        raise HTTPException(
            503,
            "Perubahan data belum dapat diverifikasi. Coba tinjau ulang setelah penyimpanan server pulih.",
        )
    path = root / "revision"
    try:
        return path.read_text(encoding="ascii")
    except FileNotFoundError:
        return "initial"


def advance_data_revision() -> None:
    root = maintenance_root()
    temporary = root / f"revision-{uuid4().hex}.tmp"
    try:
        temporary.write_text(uuid4().hex, encoding="ascii")
        for attempt in range(5):
            try:
                os.replace(temporary, root / "revision")
                break
            except PermissionError:
                if attempt == 4:
                    raise
                sleep(0.01)
        (root / "revision-invalid").unlink(missing_ok=True)
    except OSError:
        try:
            (root / "revision-invalid").touch(exist_ok=True)
        except OSError:
            pass
        logger.warning(
            "Revisi data belum dapat dicatat; tinjauan reset perlu diperiksa ulang"
        )
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass


@contextmanager
def locked_file(path: Path, *, wait: bool = False) -> Iterator[tuple[BinaryIO, bool]]:
    with path.open("a+b") as stream:
        if not path.stat().st_size:
            stream.write(b"\0")
            stream.flush()
        acquired = file_lock(stream)
        deadline = monotonic() + 0.5
        while wait and not acquired and monotonic() < deadline:
            sleep(0.005)
            acquired = file_lock(stream)
        try:
            yield stream, acquired
        finally:
            if acquired:
                file_lock(stream, release=True)


@contextmanager
def data_operation() -> Iterator[None]:
    """Permit concurrent mutations, but reject arrivals during a full reset."""
    root = maintenance_root()
    lease = root / f"request-{uuid4().hex}.lock"
    with locked_file(root / "admission.lock", wait=True) as (_, admitted):
        if not admitted:
            raise HTTPException(503, "Pengelolaan data sedang disiapkan. Coba lagi.")
        with locked_file(root / "reset.lock") as (_, available):
            if not available:
                raise HTTPException(
                    409, "Reset data sedang berlangsung. Tunggu hingga selesai."
                )
        stream = lease.open("w+b")
        stream.write(b"\0")
        stream.flush()
        if not file_lock(stream):
            stream.close()
            raise HTTPException(503, "Aktivitas data belum dapat dicatat. Coba lagi.")
    try:
        yield
    finally:
        file_lock(stream, release=True)
        stream.close()
        try:
            lease.unlink(missing_ok=True)
        except OSError:
            pass  # An unlocked stale lease cannot block the next reset.


@contextmanager
def exclusive_reset() -> Iterator[None]:
    """Hold the reset lock only after every admitted mutation has stopped."""
    root = maintenance_root()
    with locked_file(root / "reset.lock") as (_, acquired):
        if not acquired:
            raise HTTPException(409, "Reset lain sedang berlangsung.")
        with locked_file(root / "admission.lock") as (_, admitted):
            if not admitted:
                raise HTTPException(
                    409, "Ada aktivitas data baru. Tunggu, lalu tinjau ulang reset."
                )
            for lease in root.glob("request-*.lock"):
                try:
                    with locked_file(lease) as (_, available):
                        if not available:
                            raise HTTPException(
                                409,
                                "Masih ada perubahan, unggahan, atau pemeriksaan yang berjalan. Tunggu hingga selesai sebelum reset.",
                            )
                except FileNotFoundError:
                    continue
        yield


P = ParamSpec("P")
R = TypeVar("R")


def guard_data_operation(operation: Callable[P, R]) -> Callable[P, R]:
    @wraps(operation)
    def guarded(*args: P.args, **kwargs: P.kwargs) -> R:
        with data_operation():
            result = operation(*args, **kwargs)
            advance_data_revision()
            return result

    return guarded
