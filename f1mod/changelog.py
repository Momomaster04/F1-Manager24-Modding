"""What an edit changed, cell by cell, and putting back just that edit.

A change is {"table", "key", "before", "after"}. For a row that was edited, before and after hold only the cells that
differ. A row that was added has no before, and a row that was deleted has no after. Tables without a primary key
have no way to follow a row, so there an edit is one row deleted and one added.
"""
from __future__ import annotations

import sqlite3

from .diff import TableDiff
from .transfers import no_race_weekend


def _columns(con: sqlite3.Connection, table: str) -> tuple[list[str], list[str]]:
    """(every column, the primary key's columns)"""
    info = con.execute(f'PRAGMA table_info("{table}")').fetchall()
    return [c[1] for c in info], [c[1] for c in sorted(info, key=lambda c: c[5]) if c[5]]


def row_changes(diffs: list[TableDiff], before: sqlite3.Connection, after: sqlite3.Connection) -> list[dict] | None:
    """Every change, or None if a table's columns changed too, which can't be undone."""
    changes = []
    for d in diffs:
        names, key = _columns(after, d.table)
        old_names = _columns(before, d.table)[0]
        if old_names and old_names != names:
            return None
        old, new = ([dict(zip(names, row)) for row in rows] for rows in (d.removed, d.added))
        if not key:
            changes += [{"table": d.table, "key": None, "before": r, "after": None} for r in old]
            changes += [{"table": d.table, "key": None, "before": None, "after": r} for r in new]
            continue
        by_key = {tuple(r[k] for k in key): r for r in new}
        for r in old:
            now = by_key.pop(tuple(r[k] for k in key), None)
            cells = [n for n in names if now is None or r[n] != now[n]]
            changes.append({"table": d.table, "key": {k: r[k] for k in key}, "before": {n: r[n] for n in cells},
                            "after": None if now is None else {n: now[n] for n in cells}})
        changes += [{"table": d.table, "key": dict(zip(key, k)), "before": None, "after": r} for k, r in by_key.items()]
    return changes


def _where(cells: dict) -> tuple[str, list]:
    return " AND ".join(f'"{c}" IS ?' for c in cells), list(cells.values())


def _find(con: sqlite3.Connection, table: str, cells: dict) -> dict | None:
    where, values = _where(cells)
    names = _columns(con, table)[0]
    if not names or not set(cells) <= set(names):
        return None  # the table, or a column, isn't in the save any more
    row = con.execute(f'SELECT * FROM "{table}" WHERE {where}', values).fetchone()
    return dict(zip(names, row)) if row else None


def _in_the_way(con: sqlite3.Connection, c: dict) -> bool:
    """Whether this change can't be put back, because the save no longer has what the edit left there."""
    if c["after"] is None:  # the edit deleted this row: it must still be gone
        return c["key"] is not None and _find(con, c["table"], c["key"]) is not None
    row = _find(con, c["table"], c["key"] or c["after"])
    return row is None or any(row.get(n) != v for n, v in c["after"].items())


def conflicts(con: sqlite3.Connection, changes: list[dict]) -> int:
    """How many of an edit's changes have been changed again since, by the game or by another edit."""
    return sum(_in_the_way(con, c) for c in changes)


def undo(con: sqlite3.Connection, changes: list[dict]) -> None:
    """Put back everything an edit changed, or nothing at all."""
    if changes is None:
        raise ValueError("this edit can't be undone")
    stuck = conflicts(con, changes)
    if stuck:
        raise ValueError(f"{stuck} of the {len(changes)} values in this edit {'has' if stuck == 1 else 'have'} changed again since, "
                         "so it can't be undone without losing something newer")
    no_race_weekend(con)
    problems = len(con.execute("PRAGMA foreign_key_check").fetchall())
    back = []
    # Every row comes out before any goes back in, so two rows can trade a value that has to be unique
    for c in changes:
        if c["after"] is None:
            back.append((c["table"], c["before"]))
            continue
        row = _find(con, c["table"], c["key"] or c["after"])
        where, values = _where(c["key"] or c["after"])
        if c["key"]:
            con.execute(f'DELETE FROM "{c["table"]}" WHERE {where}', values)
        else:  # there may be identical rows, so take out only one
            con.execute(f'DELETE FROM "{c["table"]}" WHERE rowid = (SELECT rowid FROM "{c["table"]}" WHERE {where} LIMIT 1)', values)
        if c["before"] is not None:
            back.append((c["table"], {**row, **c["before"]}))
    for table, row in back:
        con.execute(f'INSERT INTO "{table}" ({", ".join(chr(34) + n + chr(34) for n in row)}) VALUES ({", ".join("?" * len(row))})', list(row.values()))
    if len(con.execute("PRAGMA foreign_key_check").fetchall()) > problems:
        raise ValueError("something newer in the save depends on this edit, so it can't be undone")