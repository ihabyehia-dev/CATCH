"""Private Windows directory-handle helpers for race-resistant filesystem work.

Only the Windows backend uses these helpers. Handles opened by
``open_pinned_directory`` intentionally omit ``FILE_SHARE_DELETE`` so the
directory cannot be renamed, replaced or removed while the handle is open.
"""

from __future__ import annotations

import ctypes
import errno
import os
import stat
from pathlib import Path
from typing import Any

_FileIdentity = tuple[int, int, int]

_FILE_LIST_DIRECTORY = 0x0001
_FILE_READ_ATTRIBUTES = 0x0080
_GENERIC_READ = 0x80000000
_FILE_SHARE_READ = 0x00000001
_FILE_SHARE_WRITE = 0x00000002
_FILE_SHARE_DELETE = 0x00000004
_OPEN_EXISTING = 3
_FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
_FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000
_FILE_ATTRIBUTE_DIRECTORY = 0x00000010
_FILE_ATTRIBUTE_REPARSE_POINT = 0x00000400
_ERROR_FILE_NOT_FOUND = 2
_ERROR_PATH_NOT_FOUND = 3
_ERROR_ACCESS_DENIED = 5
_ERROR_SHARING_VIOLATION = 32
_INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

_kernel32: Any = None


class _FileTime(ctypes.Structure):
    _fields_ = [
        ("dwLowDateTime", ctypes.c_uint32),
        ("dwHighDateTime", ctypes.c_uint32),
    ]


class _ByHandleFileInformation(ctypes.Structure):
    _fields_ = [
        ("dwFileAttributes", ctypes.c_uint32),
        ("ftCreationTime", _FileTime),
        ("ftLastAccessTime", _FileTime),
        ("ftLastWriteTime", _FileTime),
        ("dwVolumeSerialNumber", ctypes.c_uint32),
        ("nFileSizeHigh", ctypes.c_uint32),
        ("nFileSizeLow", ctypes.c_uint32),
        ("nNumberOfLinks", ctypes.c_uint32),
        ("nFileIndexHigh", ctypes.c_uint32),
        ("nFileIndexLow", ctypes.c_uint32),
    ]


def _api() -> Any:
    global _kernel32
    if os.name != "nt":
        raise OSError("Windows directory helpers are unavailable on this platform")
    if _kernel32 is None:
        kernel32 = vars(ctypes)["WinDLL"]("kernel32", use_last_error=True)
        kernel32.CreateFileW.argtypes = [
            ctypes.c_wchar_p,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_void_p,
        ]
        kernel32.CreateFileW.restype = ctypes.c_void_p
        kernel32.GetFileInformationByHandle.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(_ByHandleFileInformation),
        ]
        kernel32.GetFileInformationByHandle.restype = ctypes.c_int
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.restype = ctypes.c_int
        _kernel32 = kernel32
    return _kernel32


def _raise_windows_error(error: int, path: Path) -> None:
    if error in (_ERROR_FILE_NOT_FOUND, _ERROR_PATH_NOT_FOUND):
        raise FileNotFoundError(error, os.strerror(error), str(path))
    if error == _ERROR_ACCESS_DENIED:
        raise PermissionError(error, os.strerror(error), str(path))
    if error == _ERROR_SHARING_VIOLATION:
        raise PermissionError(error, os.strerror(error), str(path))
    raise OSError(error, vars(ctypes)["FormatError"](error).strip(), str(path))


def _information(handle: int, path: Path) -> _ByHandleFileInformation:
    api = _api()
    info = _ByHandleFileInformation()
    if not api.GetFileInformationByHandle(handle, ctypes.byref(info)):
        error = vars(ctypes)["get_last_error"]()
        _raise_windows_error(error or errno.EIO, path)
    return info


def _identity(info: _ByHandleFileInformation) -> _FileIdentity:
    return (
        int(info.dwVolumeSerialNumber),
        int(info.nFileIndexHigh),
        int(info.nFileIndexLow),
    )


def identity_from_stat(info: os.stat_result) -> _FileIdentity:
    """Convert Python's Windows stat identity into handle identity fields.

    CPython exposes the volume serial in the low 32 bits of ``st_dev`` and the
    64-bit file index in ``st_ino`` (high and low 32-bit halves).
    """
    inode = int(info.st_ino)
    return (
        int(info.st_dev) & 0xFFFFFFFF,
        (inode >> 32) & 0xFFFFFFFF,
        inode & 0xFFFFFFFF,
    )


def _close(handle: int) -> None:
    api = _api()
    if handle not in (0, _INVALID_HANDLE_VALUE):
        api.CloseHandle(handle)


def _open_directory(path: Path, *, pinned: bool) -> tuple[int, _FileIdentity]:
    api = _api()
    if pinned:
        access = _FILE_LIST_DIRECTORY | _FILE_READ_ATTRIBUTES
        share = _FILE_SHARE_READ | _FILE_SHARE_WRITE
    else:
        access = _FILE_READ_ATTRIBUTES
        share = _FILE_SHARE_READ | _FILE_SHARE_WRITE | _FILE_SHARE_DELETE
    handle = api.CreateFileW(
        str(path),
        access,
        share,
        None,
        _OPEN_EXISTING,
        _FILE_FLAG_BACKUP_SEMANTICS | _FILE_FLAG_OPEN_REPARSE_POINT,
        None,
    )
    if handle is None or handle == _INVALID_HANDLE_VALUE:
        error = vars(ctypes)["get_last_error"]()
        _raise_windows_error(error or errno.EIO, path)
    try:
        info = _information(handle, path)
        if info.dwFileAttributes & _FILE_ATTRIBUTE_REPARSE_POINT:
            raise OSError(
                errno.ELOOP,
                "Directory is a symbolic link, junction or reparse point",
                str(path),
            )
        if not info.dwFileAttributes & _FILE_ATTRIBUTE_DIRECTORY:
            raise NotADirectoryError(
                errno.ENOTDIR, os.strerror(errno.ENOTDIR), str(path)
            )
        identity = _identity(info)
    except BaseException:
        _close(handle)
        raise
    return int(handle), identity


def open_pinned_directory(path: Path) -> tuple[int, _FileIdentity]:
    """Open a real directory and prevent rename/removal while held."""
    return _open_directory(path, pinned=True)


def probe_directory_identity(path: Path) -> _FileIdentity:
    """Return the current identity of a real directory without pinning it."""
    handle, identity = _open_directory(path, pinned=False)
    try:
        return identity
    finally:
        _close(handle)


def _open_file(path: Path, *, pinned: bool) -> tuple[int, _FileIdentity]:
    api = _api()
    if pinned:
        access = _GENERIC_READ
        share = _FILE_SHARE_READ | _FILE_SHARE_WRITE
    else:
        access = _FILE_READ_ATTRIBUTES
        share = _FILE_SHARE_READ | _FILE_SHARE_WRITE | _FILE_SHARE_DELETE
    handle = api.CreateFileW(
        str(path),
        access,
        share,
        None,
        _OPEN_EXISTING,
        _FILE_FLAG_OPEN_REPARSE_POINT,
        None,
    )
    if handle is None or handle == _INVALID_HANDLE_VALUE:
        error = vars(ctypes)["get_last_error"]()
        _raise_windows_error(error or errno.EIO, path)
    try:
        info = _information(handle, path)
        if info.dwFileAttributes & _FILE_ATTRIBUTE_REPARSE_POINT:
            raise OSError(
                errno.ELOOP,
                "File is a symbolic link or reparse point",
                str(path),
            )
        if info.dwFileAttributes & _FILE_ATTRIBUTE_DIRECTORY:
            raise IsADirectoryError(errno.EISDIR, os.strerror(errno.EISDIR), str(path))
        identity = _identity(info)
    except BaseException:
        _close(handle)
        raise
    return int(handle), identity


def open_pinned_file(path: Path) -> tuple[int, _FileIdentity]:
    """Open a real regular file for reading and prevent replacement while held.

    The returned Windows handle must be closed with :func:`close_handle` or
    wrapped into an OS file descriptor by the caller.
    """
    return _open_file(path, pinned=True)


def probe_file_identity(path: Path) -> _FileIdentity:
    """Return the current identity of a real regular file without pinning it."""
    handle, identity = _open_file(path, pinned=False)
    try:
        return identity
    finally:
        _close(handle)


def close_handle(handle: int) -> None:
    _close(handle)


def is_reparse_stat(info: os.stat_result) -> bool:
    flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", _FILE_ATTRIBUTE_REPARSE_POINT)
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & flag
    )
