"""V1.0 building blocks: clipboard and file transfer.

NOT connected to StreamSession. The team plan requires a security review first.
"""
import hashlib
import uuid
from pathlib import Path

CHUNK_SIZE = 64 * 1024
MAX_FILE_BYTES = 100 * 1024 * 1024
MAX_CLIPBOARD_CHARS = 100_000
_RESERVED = {"CON", "PRN", "AUX", "NUL",
             *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def get_clipboard() -> str:
    import pyperclip
    return pyperclip.paste()[:MAX_CLIPBOARD_CHARS]


def set_clipboard(text: str) -> None:
    import pyperclip
    if not isinstance(text, str) or len(text) > MAX_CLIPBOARD_CHARS:
        raise ValueError("invalid clipboard text")
    pyperclip.copy(text)


def safe_name(name: str) -> str:
    """Accept a plain file name only: no folders, drive letters or device names."""
    if (not isinstance(name, str) or not name or len(name) > 200
            or name in {".", ".."} or name[-1] in ". "
            or any(c in '<>:"/\\|?*' or ord(c) < 32 for c in name)
            or name.split(".")[0].strip().upper() in _RESERVED):
        raise ValueError("unsafe file name")
    return name


class FileReceiver:
    """Phone to PC. Writes to a .part file and renames it only after verification."""

    def __init__(self, folder, max_bytes: int = MAX_FILE_BYTES):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.max_bytes = max_bytes
        self._active = {}

    def begin(self, name: str, size: int, sha256: str) -> str:
        name = safe_name(name)
        if type(size) is not int or not 0 <= size <= self.max_bytes:
            raise ValueError("invalid file size")
        transfer_id = uuid.uuid4().hex
        part = self.folder / f"{transfer_id}.part"
        part.touch()
        self._active[transfer_id] = {"name": name, "size": size, "sha256": sha256.lower(),
                                     "part": part, "done": 0, "hash": hashlib.sha256()}
        return transfer_id

    def write(self, transfer_id: str, chunk: bytes) -> None:
        item = self._active[transfer_id]
        if len(chunk) > CHUNK_SIZE or item["done"] + len(chunk) > item["size"]:
            self.abort(transfer_id)
            raise ValueError("too much data")
        with item["part"].open("ab") as file:
            file.write(chunk)
        item["done"] += len(chunk)
        item["hash"].update(chunk)

    def finish(self, transfer_id: str) -> Path:
        item = self._active[transfer_id]
        if item["done"] != item["size"] or item["hash"].hexdigest() != item["sha256"]:
            self.abort(transfer_id)
            raise ValueError("file is incomplete or corrupted")
        target = self.folder / item["name"]
        number = 1
        while target.exists():  # never overwrite an existing file
            stem, suffix = Path(item["name"]).stem, Path(item["name"]).suffix
            target = self.folder / f"{stem} ({number}){suffix}"
            number += 1
        item["part"].rename(target)
        del self._active[transfer_id]
        return target

    def abort(self, transfer_id: str) -> None:
        item = self._active.pop(transfer_id, None)
        if item:
            item["part"].unlink(missing_ok=True)


def read_chunks(folder, name: str):
    """PC to phone. Reads only files that sit directly inside the shared folder."""
    folder = Path(folder).resolve()
    path = (folder / safe_name(name)).resolve()
    if path.parent != folder or not path.is_file():
        raise ValueError("file is not in the shared folder")
    with path.open("rb") as file:
        while chunk := file.read(CHUNK_SIZE):
            yield chunk
