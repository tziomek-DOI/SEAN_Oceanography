"""
fileio.py
OC Station Metadata Form - small, safe file helpers (standard library only).

atomic_write_text() writes to "<name>.tmp", flushes it to disk, then swaps it
over the real file with os.replace(). A crash or power loss therefore leaves
either the old file or the new file, never a half-written one.
"""

import os


def read_text(path) -> str:
    """Read a text file. Accepts a UTF-8 byte-order mark and falls back to
    the Windows code page if the file is not valid UTF-8. Line endings are
    returned as plain "\\n"."""
    with open(path, "rb") as f:
        raw = f.read()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252", errors="replace")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def atomic_write_text(path, text: str, newline: str | None = None, encoding: str = "utf-8") -> None:
    """Write text to path atomically. Line endings in text are normalised to
    "\\n" and then written as `newline` (default: the platform's os.linesep),
    so a file is never given doubled carriage returns. Raises OSError."""
    path = os.fspath(path)
    folder = os.path.dirname(path) or "."
    os.makedirs(folder, exist_ok=True)

    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\n", newline if newline is not None else os.linesep)
    data = text.encode(encoding)

    tmp = path + ".tmp"
    try:
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except OSError:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
        raise
