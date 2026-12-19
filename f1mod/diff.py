"""Compare two save databases table by table."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass


@dataclass
class TableDiff:
    table: str
    removed: list[tuple]  # rows only in the first database
    added: list[tuple]    # rows only in the second database


def diff_databases(before: sqlite3.Connection, after: sqlite3.Connection) -> list[TableDiff]:
    """Every table whose rows differ, comparing rows as sets."""
    tables = [r[0] for r in before.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    after_tables = {r[0] for r in after.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    diffs = []
    for t in tables:
        a = set(before.execute(f'SELECT * FROM "{t}"').fetchall())
        b = set(after.execute(f'SELECT * FROM "{t}"').fetchall()) if t in after_tables else set()
        if a != b:
            diffs.append(TableDiff(t, sorted(a - b, key=repr), sorted(b - a, key=repr)))
    for t in sorted(after_tables - set(tables)):
        rows = [] if t.startswith("sqlite_") else after.execute(f'SELECT * FROM "{t}"').fetchall()
        if rows:  # a new table that's still empty changes nothing
            diffs.append(TableDiff(t, [], sorted(rows, key=repr)))
    return diffs


def format_diff(diffs: list[TableDiff], limit: int = 10) -> str:
    if not diffs:
        return "No changes."
    lines = [f"{len(diffs)} table(s) changed:"]
    for d in diffs:
        lines.append(f"  {d.table}")
        for label, rows in (("before", d.removed), ("after ", d.added)):
            for row in rows[:limit]:
                lines.append(f"    {label}: {row}")
            if len(rows) > limit:
                lines.append(f"    {label}: ... {len(rows) - limit} more")
    return "\n".join(lines)
