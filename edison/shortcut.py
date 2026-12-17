"""Windows shortcuts of Edison (desktop and Start menu), created by ``installer.bat``.

Edison runs inside Python: the task bar shows the right icon when a shortcut of the Start menu carries
the same identifier as the window. Usage: ``python -m edison.shortcut``
"""

import ctypes
import sys
import uuid
from pathlib import Path

from edison.config import APP_NAME, ICON_PATH, WINDOWS_APP_ID

_DESKTOP, _PROGRAMS = 0x10, 0x02  # folders of SHGetFolderPathW

# Position of the methods in the COM interfaces
_QUERY_INTERFACE, _RELEASE = 0, 2
_SET_DESCRIPTION, _SET_FOLDER, _SET_ARGUMENTS, _SET_ICON, _SET_PATH = 7, 9, 11, 17, 20  # IShellLinkW
_SET_VALUE, _COMMIT = 6, 7  # IPropertyStore
_SAVE = 6  # IPersistFile


class _PropertyKey(ctypes.Structure):
    _fields_ = [("format", ctypes.c_byte * 16), ("number", ctypes.c_uint32)]


class _PropertyText(ctypes.Structure):
    """PROPVARIANT holding a text."""

    _fields_ = [("kind", ctypes.c_ushort), ("reserved", ctypes.c_ushort * 3),
                ("text", ctypes.c_wchar_p), ("unused", ctypes.c_void_p)]


def _guid(text: str):
    return (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID(text).bytes_le)


def _method(pointer, index: int, result, *types):
    """Return a method of a COM object."""
    table = ctypes.cast(pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    return ctypes.WINFUNCTYPE(result, ctypes.c_void_p, *types)(table[index])


def _call(pointer, index: int, *args) -> None:
    """Call a method of a COM object. Raises OSError if it fails."""
    types = [ctypes.c_wchar_p if isinstance(arg, str) else ctypes.c_int if isinstance(arg, int) else ctypes.c_void_p
             for arg in args]
    _method(pointer, index, ctypes.HRESULT, *types)(pointer, *args)


def _interface(pointer, identifier: str):
    result = ctypes.c_void_p()
    _call(pointer, _QUERY_INTERFACE, ctypes.byref(_guid(identifier)), ctypes.byref(result))
    return result


def create_shortcut(path: Path) -> None:
    """Write a shortcut which starts Edison, without a console window."""
    ctypes.windll.ole32.CoInitialize(None)
    link = ctypes.c_void_p()
    ctypes.oledll.ole32.CoCreateInstance(
        ctypes.byref(_guid("00021401-0000-0000-C000-000000000046")), None, 1,
        ctypes.byref(_guid("000214F9-0000-0000-C000-000000000046")), ctypes.byref(link))
    _call(link, _SET_PATH, str(Path(sys.executable).with_name("pythonw.exe")))
    _call(link, _SET_ARGUMENTS, "-m edison")
    _call(link, _SET_FOLDER, str(Path(__file__).parent.parent))
    _call(link, _SET_DESCRIPTION, "Logiciel de montage vidéo")
    _call(link, _SET_ICON, str(ICON_PATH), 0)

    store = _interface(link, "886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99")
    key = _PropertyKey(_guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"), 5)  # System.AppUserModel.ID
    value = _PropertyText(kind=31, text=WINDOWS_APP_ID)  # 31: VT_LPWSTR
    _call(store, _SET_VALUE, ctypes.byref(key), ctypes.byref(value))
    _call(store, _COMMIT)
    file = _interface(link, "0000010B-0000-0000-C000-000000000046")
    _call(file, _SAVE, str(path), 1)
    for pointer in (file, store, link):
        _method(pointer, _RELEASE, ctypes.c_ulong)(pointer)


def main() -> int:
    """Create the shortcuts of the desktop and of the Start menu."""
    if sys.platform != "win32":
        print("Les raccourcis ne concernent que Windows.")
        return 1
    for folder in (_DESKTOP, _PROGRAMS):
        path = ctypes.create_unicode_buffer(260)
        ctypes.oledll.shell32.SHGetFolderPathW(None, folder, None, 0, path)  # the desktop may be in OneDrive
        create_shortcut(Path(path.value) / f"{APP_NAME}.lnk")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
