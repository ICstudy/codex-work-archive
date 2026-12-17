"""Local file safeguards. No network transport and no implicit account discovery."""

from __future__ import annotations

import contextlib
import hashlib
import os
import stat
import tempfile
from pathlib import Path

MAX_NOTE = 32 * 1024 * 1024
PROJECT_BYTES = 256 * 1024


class Problem(Exception):
    """Only short, non-sensitive issue codes may be displayed."""


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def inspect(path: Path):
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
        raise Problem("link")
    return info


def present(path: Path) -> bool:
    try:
        inspect(path)
        return True
    except FileNotFoundError:
        return False


def regular(path: Path):
    info = inspect(path)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise Problem("unsafe_file")
    return info


def stamp(path: Path):
    s = regular(path)
    return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns


def folder(path: Path, create=False):
    if create:
        path.mkdir(mode=0o700, exist_ok=True)
    if not stat.S_ISDIR(inspect(path).st_mode):
        raise Problem("not_folder")
    return path


def absolute(path: Path):
    # Resolve the platform temporary directory's built-in aliases (e.g. macOS).
    path = Path(os.path.abspath(path.expanduser()))
    if os.name == "nt" and path.drive.startswith("\\\\"):
        raise Problem("network_path")
    return path


def guarded(path: Path, *, output=False):
    p = absolute(path)
    for base in reversed([p, *p.parents]):
        # These aliases are provided by macOS itself. No project link is followed.
        if os.sys.platform == "darwin" and str(base) in ("/var", "/tmp", "/etc"):  # noqa: S108
            continue
        if present(base):
            folder(base)
            if output and present(base / ".git"):
                raise Problem("git_folder")
        if output and base.name.casefold() in (
            ".git",
            ".codex",
            "ai-memory",
            "chat-archive",
        ):
            raise Problem("private_root")
    return p.resolve()


def validate_root(path: Path, source: Path | None = None):
    p = guarded(path, output=True)
    repo = Path(__file__).resolve().parents[1]
    if p == repo or repo in p.parents or p == p.parent:
        raise Problem("private_root")
    if source is not None:
        dest = p / "Chat-Archive"
        if (
            p == source
            or source in p.parents
            or source == dest
            or dest in source.parents
        ):
            raise Problem("source_overlap")
    return p


def make_root(path: Path):
    for base in reversed([path, *path.parents]):
        if not present(base):
            folder(base, create=True)
    return folder(path)


def child(base: Path, name: str, create=True):
    path = folder(base) / name
    folder(path, create=create)
    if present(path / ".git"):
        raise Problem("git_folder")
    return path


def read(path: Path, limit=MAX_NOTE) -> bytes:
    info = regular(path)
    if info.st_size > limit:
        raise Problem("too_large")
    with path.open("rb") as file:
        if not os.path.samestat(info, os.fstat(file.fileno())):
            raise Problem("changed")
        data = file.read(limit + 1)
    if len(data) > limit:
        raise Problem("too_large")
    return data


def atomic(path: Path, data: bytes, previous: str | None = None):
    """Create exclusively, or replace only the last verified version."""
    folder(path.parent)
    if len(data) > MAX_NOTE:
        raise Problem("too_large")
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".writing-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if previous is not None:
            if sha(read(path)) != previous:
                raise Problem("edited")
            os.replace(tmp, path)
        else:
            # Local APFS, NTFS and Linux filesystems support atomic no-clobber.
            try:
                os.link(tmp, path)
            except FileExistsError as exc:
                raise Problem("exists") from exc
            except (NotImplementedError, OSError):
                # Some volumes lack hard links. Exclusive creation still cannot
                # overwrite an existing file. An interrupted write fails verify.
                with path.open("xb") as f:
                    f.write(data)
                    f.flush()
                    os.fsync(f.fileno())
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp)
    if read(path) != data:
        raise Problem("readback")


@contextlib.contextmanager
def locked(path: Path):
    if present(path):
        regular(path)
    with path.open("a+b") as file:
        try:
            if os.name == "nt":
                import msvcrt

                if not file.tell():
                    file.write(b"0")
                    file.flush()
                file.seek(0)
                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise Problem("busy") from exc
        yield
