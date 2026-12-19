"""Read and write the .sav container.

Layout:
    [GVAS header ...]
    u32 compressed_size   # bytes of zlib data that follow
    u32 db_size[3]        # size of each database after decompression
    [zlib data]           # the three databases, back to back

Database 1 is the live career; 2 and 3 are older snapshots the game keeps.
"""
from __future__ import annotations

import re
import sqlite3
import struct
import tempfile
import zlib
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

SQLITE_MAGIC = b"SQLite format 3\x00"
DB_COUNT = 3
ZLIB_LEVEL = 6  # reproduces the game's own files byte for byte


def find_block(data: bytes) -> int:
    """Return the offset where the zlib data starts."""
    for m in re.finditer(rb"\x78[\x01\x5e\x9c\xda]", data):
        start = m.start()
        if start < 16:
            continue
        (compressed_size,) = struct.unpack_from("<I", data, start - 16)
        if compressed_size != len(data) - start:
            continue
        try:
            head = zlib.decompressobj().decompress(data[start:], len(SQLITE_MAGIC))
        except zlib.error:
            continue
        if head == SQLITE_MAGIC:
            return start
    raise ValueError("no database block found")


class Save:
    """An unpacked save: the GVAS header plus the three SQLite databases as bytes."""

    def __init__(self, header: bytes, dbs: list[bytes]):
        if len(dbs) != DB_COUNT:
            raise ValueError(f"expected {DB_COUNT} databases, got {len(dbs)}")
        if not dbs[0].startswith(SQLITE_MAGIC):
            raise ValueError("database 1 (the live career) is not SQLite")
        for i, db in enumerate(dbs[1:], 2):
            # Older saves can have an empty snapshot slot that the game hasn't filled yet.
            if db and not db.startswith(SQLITE_MAGIC):
                raise ValueError(f"database {i} is not SQLite")
        self.header = header
        self.dbs = list(dbs)

    @classmethod
    def from_bytes(cls, data: bytes) -> Save:
        start = find_block(data)
        sizes = struct.unpack_from(f"<{DB_COUNT}I", data, start - 4 * DB_COUNT)
        raw = zlib.decompress(data[start:])
        if len(raw) != sum(sizes):
            raise ValueError(f"size mismatch: got {len(raw)}, header says {sum(sizes)}")
        dbs, offset = [], 0
        for size in sizes:
            dbs.append(raw[offset:offset + size])
            offset += size
        return cls(data[:start - 4 * (DB_COUNT + 1)], dbs)

    @classmethod
    def load(cls, path: Path | str) -> Save:
        return cls.from_bytes(Path(path).read_bytes())

    def to_bytes(self) -> bytes:
        compressed = zlib.compress(b"".join(self.dbs), ZLIB_LEVEL)
        sizes = struct.pack(f"<{DB_COUNT + 1}I", len(compressed), *(len(db) for db in self.dbs))
        return self.header + sizes + compressed

    def write(self, path: Path | str) -> None:
        """Write a new .sav. Never overwrites an existing file."""
        path = Path(path)
        if path.exists():
            raise FileExistsError(f"{path} already exists, refusing to overwrite")
        path.write_bytes(self.to_bytes())

    def export_dbs(self, out_dir: Path | str, stem: str) -> list[Path]:
        """Write each database to <out_dir>/<stem>_db<n>.sqlite."""
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        paths = []
        for i, db in enumerate(self.dbs, 1):
            if not db:
                continue
            path = out_dir / f"{stem}_db{i}.sqlite"
            path.write_bytes(db)
            paths.append(path)
        return paths

    def _require(self, index: int) -> None:
        if not self.dbs[index - 1]:
            raise ValueError(f"database {index} is empty in this save")

    @contextmanager
    def edit(self, index: int = 1) -> Iterator[sqlite3.Connection]:
        """Open database `index` (1 = live career) for editing.

        Changes are committed and stored back into this Save when the block
        exits cleanly, and thrown away if it raises.
        """
        self._require(index)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "edit.sqlite"
            path.write_bytes(self.dbs[index - 1])
            con = sqlite3.connect(path)
            try:
                yield con
                con.commit()
            except BaseException:
                con.rollback()
                raise
            finally:
                con.close()
            self.dbs[index - 1] = path.read_bytes()

    @contextmanager
    def read(self, index: int = 1) -> Iterator[sqlite3.Connection]:
        """Open database `index` read-only."""
        self._require(index)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "read.sqlite"
            path.write_bytes(self.dbs[index - 1])
            con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
            try:
                yield con
            finally:
                con.close()
