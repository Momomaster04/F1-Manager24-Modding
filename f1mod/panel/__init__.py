"""The control panel: a local web app for viewing and editing a career save."""
from __future__ import annotations

import secrets
import tempfile
from pathlib import Path
from typing import Callable

from flask import Flask, abort, redirect, render_template, request, url_for

from .. import edits, queries
from ..diff import diff_databases
from ..safety import GameRunningError, game_running, install_save
from ..savefile import Save

NOT_CAREERS = {"player", "customisation", "scenario"}  # the game's settings files, not careers
DEFAULT_BACKUP_DIR = Path(__file__).resolve().parents[2] / "work" / "backups"


def list_saves(save_dir: Path, cache: dict) -> tuple[list[dict], list[dict]]:
    """Career saves in the folder, newest first, plus any .sav that couldn't be read and why."""
    saves, unreadable = [], []
    for path in save_dir.glob("*.sav"):
        if path.stem in NOT_CAREERS:
            continue
        mtime = path.stat().st_mtime
        key = (path.name, mtime)
        if key not in cache:
            try:
                with Save.load(path).read() as con:
                    cache[key] = queries.summary(con)
            except Exception as e:
                cache[key] = str(e) or type(e).__name__
        if isinstance(cache[key], dict):
            saves.append({"slot": path.stem, "mtime": mtime, **cache[key]})
        else:
            unreadable.append({"slot": path.stem, "reason": cache[key]})
    return sorted(saves, key=lambda s: s["mtime"], reverse=True), sorted(unreadable, key=lambda s: s["slot"])


def apply_changes(save_dir: Path, slot: str, backup_dir: Path, change: Callable, check_game: bool = True) -> dict:
    """Edit a save in place, safely, and report what happened.

    `change(con)` makes the edits and returns a plain-English summary. Nothing is
    written unless the game is closed, the edit succeeds and the database checks out.
    The slot's current file is backed up first.
    """
    if check_game and game_running():
        raise GameRunningError("F1 Manager 24 is running. Close the game, then press Save again.")
    path = save_dir / f"{slot}.sav"
    before = Save.load(path)
    after = Save(before.header, list(before.dbs))
    with after.edit() as con:
        summary = change(con)
        if con.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError("the edited database failed its integrity check; nothing was saved")
    with before.read() as a, after.read() as b:
        diffs = diff_databases(a, b)
    if not diffs:
        return {"summary": summary, "diffs": [], "backup": None}
    backup_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=backup_dir) as tmp:
        new_file = Path(tmp) / f"{slot}.sav"
        after.write(new_file)
        backup = install_save(new_file, slot, save_dir, backup_dir, check_game=check_game, whole_folder=False)
    return {"summary": summary, "diffs": diffs, "backup": backup}


def create_app(save_dir: Path | str, labels: dict[str, str] | None = None,
               backup_dir: Path | str = DEFAULT_BACKUP_DIR, check_game: bool = True) -> Flask:
    save_dir, backup_dir = Path(save_dir), Path(backup_dir)
    labels = labels or {}
    summaries: dict = {}
    results: dict[str, dict] = {}
    form_token = secrets.token_urlsafe(16)  # stops other web pages from submitting changes
    app = Flask(__name__)
    app.jinja_env.filters["money"] = queries.money
    app.jinja_env.filters["pct"] = lambda v: f"{v * 100:.1f}%"

    def open_save(slot: str) -> tuple[Save, dict]:
        saves = {s["slot"]: s for s in list_saves(save_dir, summaries)[0]}
        if slot not in saves:
            abort(404)
        return Save.load(save_dir / f"{slot}.sav"), saves[slot]

    def page(template: str, slot: str, view, **extra):
        save, info = open_save(slot)
        with save.read() as con:
            data = view(con)
        return render_template(template, slot=slot, info=info, label=labels.get(slot), data=data,
                               token=form_token, **extra)

    def save_and_report(slot: str, change: Callable, back: str):
        if request.form.get("token") != form_token:
            abort(403)
        open_save(slot)
        try:
            result = apply_changes(save_dir, slot, backup_dir, change, check_game)
        except (GameRunningError, ValueError, RuntimeError) as e:
            result = {"error": str(e)}
        key = secrets.token_urlsafe(8)
        results[key] = {**result, "back": back}
        return redirect(url_for("saved", slot=slot, key=key))

    @app.route("/")
    def index():
        saves, unreadable = list_saves(save_dir, summaries)
        return render_template("saves.html", saves=saves, unreadable=unreadable, labels=labels,
                               save_dir=save_dir)

    @app.route("/s/<slot>/")
    def save_home(slot):
        return redirect(url_for("engines", slot=slot))

    @app.route("/s/<slot>/engines")
    def engines(slot):
        return page("engines.html", slot, queries.engines)

    @app.route("/s/<slot>/suppliers", methods=["GET", "POST"])
    def suppliers(slot):
        if request.method == "GET":
            return page("suppliers.html", slot, queries.engines)
        choices = {}
        for key, value in request.form.items():
            if key.startswith("team-") and value:
                choices[int(key[5:])] = int(value)

        def change(con):
            data = {t["team_id"]: t for t in queries.engines(con)["teams"]}
            summary = []
            for team_id, maker_id in sorted(choices.items()):
                team = data.get(team_id)
                if team is None or team["works"]:
                    continue
                if team["official_id"] == maker_id and team["on_car_id"] == maker_id:
                    continue
                summary.append({"team": team["team"], "changes": edits.set_supplier(con, team_id, maker_id)})
            return summary

        return save_and_report(slot, change, "suppliers")

    @app.route("/s/<slot>/saved/<key>")
    def saved(slot, key):
        if key not in results:
            return redirect(url_for("engines", slot=slot))
        return page("saved.html", slot, lambda con: None, result=results[key])

    @app.route("/s/<slot>/regulations")
    def regulations(slot):
        return page("regulations.html", slot, queries.regulations)

    @app.route("/s/<slot>/money")
    def money(slot):
        return page("money.html", slot, queries.finances)

    return app
