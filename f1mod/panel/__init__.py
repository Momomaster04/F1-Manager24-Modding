"""The control panel: a local web app for viewing (and later editing) a career save."""
from __future__ import annotations

from pathlib import Path

from flask import Flask, abort, redirect, render_template, url_for

from .. import queries
from ..savefile import Save


def list_saves(save_dir: Path, cache: dict) -> list[dict]:
    """Every career save in the folder, newest first. Files that aren't career saves are skipped."""
    saves = []
    for path in save_dir.glob("*.sav"):
        mtime = path.stat().st_mtime
        key = (path.name, mtime)
        if key not in cache:
            try:
                with Save.load(path).read() as con:
                    cache[key] = queries.summary(con)
            except Exception:
                cache[key] = None
        if cache[key]:
            saves.append({"slot": path.stem, "mtime": mtime, **cache[key]})
    return sorted(saves, key=lambda s: s["mtime"], reverse=True)


def create_app(save_dir: Path | str, labels: dict[str, str] | None = None) -> Flask:
    save_dir = Path(save_dir)
    labels = labels or {}
    summaries: dict = {}
    app = Flask(__name__)
    app.jinja_env.filters["money"] = queries.money
    app.jinja_env.filters["pct"] = lambda v: f"{v * 100:.1f}%"

    def open_save(slot: str) -> tuple[Save, dict]:
        saves = {s["slot"]: s for s in list_saves(save_dir, summaries)}
        if slot not in saves:
            abort(404)
        return Save.load(save_dir / f"{slot}.sav"), saves[slot]

    def page(template: str, slot: str, view):
        save, info = open_save(slot)
        with save.read() as con:
            data = view(con)
        return render_template(template, slot=slot, info=info, label=labels.get(slot), data=data)

    @app.route("/")
    def index():
        return render_template("saves.html", saves=list_saves(save_dir, summaries), labels=labels,
                               save_dir=save_dir)

    @app.route("/s/<slot>/")
    def save_home(slot):
        return redirect(url_for("engines", slot=slot))

    @app.route("/s/<slot>/engines")
    def engines(slot):
        return page("engines.html", slot, queries.engines)

    @app.route("/s/<slot>/regulations")
    def regulations(slot):
        return page("regulations.html", slot, queries.regulations)

    @app.route("/s/<slot>/money")
    def money(slot):
        return page("money.html", slot, queries.finances)

    return app
