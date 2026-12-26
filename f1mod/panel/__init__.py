"""The control panel: a local web app for viewing and editing a career save."""
from __future__ import annotations

import secrets
import tempfile
from contextlib import nullcontext
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

from flask import Flask, abort, jsonify, redirect, render_template, request, url_for

from .. import cars, changelog, development, edits, facilities, ingame, people, programme, projects, queries, rnd, sponsors, teams, transfers
from .. import history as career
from .. import results as race_results
from ..archive import Archive
from ..diff import diff_databases
from ..safety import GameRunningError, bin_save, binned_saves, game_running, install_save, restore_save
from ..savefile import Save
from .autopilot import Choices, preview

NOT_CAREERS = {"player", "customisation", "scenario"}  # the game's settings files, not careers
REPORT_LIMIT = 200_000  # bytes, for a report from our page inside the game
SCREEN_LIMIT, MOST_SCREENS = 3_000_000, 200  # what the screen recorder may send, and how many screens are kept
CHOICES_FILE = "engine-choices.json"
CHOICE_LIMIT = 2_000  # bytes, for one choice made on our page inside the game
EDITS_SHOWN = 100  # on the Changes page; older ones are still kept
DEFAULT_BACKUP_DIR = Path(__file__).resolve().parents[2] / "work" / "backups"
DEFAULT_ARCHIVE = Path(__file__).resolve().parents[2] / "work" / "results.sqlite"
DEFAULT_ARCHIVE_BACKUPS = DEFAULT_ARCHIVE.with_name("results-backups")
# (key in queries.engines' manufacturer dict, (part type, stat), label)
ENGINE_FIELDS = [
    ("power", (0, 10), "Power"),
    ("fuel_efficiency", (0, 6), "Fuel efficiency"),
    ("operational_range", (0, 14), "Operational range"),
    ("ers_durability", (1, 15), "ERS durability"),
    ("gearbox_durability", (2, 15), "Gearbox durability"),
]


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
        changes = changelog.row_changes(diffs, a, b)
        game_date = b.execute("SELECT DATE('1899-12-30', '+' || Day || ' days') FROM Player_State").fetchone()[0]
    if not diffs:
        return {"summary": summary, "diffs": [], "backup": None}
    backup_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=backup_dir) as tmp:
        new_file = Path(tmp) / f"{slot}.sav"
        after.write(new_file)
        backup = install_save(new_file, slot, save_dir, backup_dir, check_game=check_game, whole_folder=False)
    return {"summary": summary, "diffs": diffs, "backup": backup, "changes": changes, "game_date": game_date}


def create_app(save_dir: Path | str, labels: dict[str, str] | None = None,
               backup_dir: Path | str = DEFAULT_BACKUP_DIR, check_game: bool = True,
               archive: Archive | None = None, notice: str | None = None, choices: Choices | None = None) -> Flask:
    save_dir, backup_dir = Path(save_dir), Path(backup_dir)
    choices = choices or Choices(backup_dir.parent / CHOICES_FILE)
    labels = labels or {}
    bin_dir = backup_dir.parent / "deleted-saves"
    summaries: dict = {}
    results: dict[str, dict] = {}
    form_token = secrets.token_urlsafe(16)  # stops other web pages from submitting changes
    app = Flask(__name__)
    app.jinja_env.filters["money"] = queries.money
    app.jinja_env.filters["pct"] = lambda v: f"{v * 100:.1f}%"
    # Exact values for form boxes: millions (508.728294) and percentages (13.0)
    app.jinja_env.filters["millions"] = lambda v: f"{v / 1_000_000:.6f}".rstrip("0").rstrip(".")
    app.jinja_env.filters["percent"] = lambda v: f"{v * 100:.4f}".rstrip("0").rstrip(".")

    def open_save(slot: str) -> tuple[Save, dict]:
        saves = {s["slot"]: s for s in list_saves(save_dir, summaries)[0]}
        if slot not in saves:
            abort(404)
        if archive:
            try:
                archive.capture_file(save_dir / f"{slot}.sav")
            except Exception:  # the page still works without it
                app.logger.exception("Couldn't record results from %s", slot)
        return Save.load(save_dir / f"{slot}.sav"), saves[slot]

    def page(template: str, slot: str, view, **extra):
        save, info = open_save(slot)
        with save.read() as con:
            data = view(con)
        return render_template(template, slot=slot, info=info, label=labels.get(slot), data=data,
                               token=form_token, **extra)

    def save_and_report(slot: str, change: Callable, back: str, undo_of: str | None = None, **back_to):
        if request.form.get("token") != form_token:
            abort(403)
        open_save(slot)
        try:
            with archive.lock if archive else nullcontext():  # don't read a save while it's being replaced
                result = apply_changes(save_dir, slot, backup_dir, change, check_game)
                if archive and result["diffs"]:
                    try:
                        archive.record_edit(slot, result["game_date"], result["summary"] or [], result["changes"], undo_of)
                        result["logged"] = True
                    except Exception:  # the save itself went fine
                        app.logger.exception("Couldn't record an edit to %s", slot)
                        result["logged"] = False
                choices.mark_seen(slot, (save_dir / f"{slot}.sav").stat().st_mtime_ns)
        except (GameRunningError, ValueError, RuntimeError) as e:
            result = {"error": str(e)}
        key = secrets.token_urlsafe(8)
        results[key] = {**result, "back": back, "back_to": back_to}
        return redirect(url_for("saved", slot=slot, key=key))

    @app.route("/")
    def index():
        saves, unreadable = list_saves(save_dir, summaries)
        return render_template("saves.html", saves=saves, unreadable=unreadable, labels=labels, token=form_token,
                               binned=binned_saves(bin_dir), bin_dir=bin_dir, moved=results.pop(request.args.get("key", ""), None),
                               save_dir=save_dir, archive=archive, notice=notice, archive_backups=archive.backups() if archive else [])

    def move_save(move: Callable[[], str]):
        """Delete or restore a save, then say how it went on the front page."""
        if request.form.get("token") != form_token:
            abort(403)
        key = secrets.token_urlsafe(8)
        try:
            with archive.lock if archive else nullcontext():  # don't move a save while it's being read
                results[key] = {"done": move()}
        except (GameRunningError, ValueError, OSError) as e:
            results[key] = {"error": str(e)}
        return redirect(url_for("index", key=key))

    @app.post("/s/<slot>/delete")
    def delete_save(slot):
        if slot not in {s["slot"] for found in list_saves(save_dir, summaries) for s in found}:
            abort(404)

        def move():
            bin_save(slot, save_dir, bin_dir, check_game)
            return f"{slot} was deleted. It's in the bin below if you want it back."
        return move_save(move)

    @app.post("/bin/restore")
    def restore_deleted():
        return move_save(lambda: f"{restore_save(request.form.get('name', ''), save_dir, bin_dir, check_game)} is back in the game.")

    def from_the_game(limit: int) -> None:
        """Refuse websites: only the game's own menus (and this PC) may send us anything."""
        origin = request.headers.get("Origin", "")
        if origin.startswith("http") and urlsplit(origin).hostname not in ("127.0.0.1", "localhost"):
            abort(403)
        if (request.content_length or 0) > limit:
            abort(413)

    def played_save() -> tuple[str, Save] | None:
        """The save written last is the career being played: the game autosaves as soon as a career is loaded."""
        saves = list_saves(save_dir, summaries)[0]
        return (saves[0]["slot"], Save.load(save_dir / f"{saves[0]['slot']}.sav")) if saves else None

    def ingame_reply(problem: str | None = None):
        found = played_save()
        if not found:
            reply, status = {"error": "No career saves were found."}, 404
        else:
            slot, save = found
            with save.read() as con:
                day, career = queries.game_date(con.execute("SELECT Day FROM Player_State").fetchone()[0]), queries.career_id(con)
                reply, status = {**ingame.engine_page(con), "slot": slot, "date": f"{day:%d %b %Y}".lstrip("0")}, 200
            reply["programme"] = preview(save, choices.waiting(career))
            reply["programme"]["problems"] += [problem] if problem else choices.problems(career)
        response = jsonify(reply)
        response.headers["Access-Control-Allow-Origin"] = "*"  # the game's menus aren't on this address; it's only game data
        response.headers["Cache-Control"] = "no-store"
        return response, status

    @app.route("/ingame/engines.json")
    def ingame_engines():
        """The numbers for our page inside the game."""
        return ingame_reply()

    @app.post("/ingame/choose")
    def ingame_choose():
        """Something chosen on our page inside the game. It waits until the game is closed."""
        from_the_game(CHOICE_LIMIT)
        raw, found = request.get_json(force=True, silent=True), played_save()
        if not isinstance(raw, dict) or not found:
            abort(400)
        with found[1].read() as con:
            career = queries.career_id(con)
            try:
                choice = None if raw.get("kind") == "forget" else projects.read_choice(con, raw, secrets.randbelow(2**31))
            except ValueError as e:
                return ingame_reply(str(e))
        if choice is None:
            choices.remove(career, {str(raw.get("id"))})
            return ingame_reply()
        old = choices.waiting(career)
        try:
            choices.add(career, choice)
        except ValueError as e:
            return ingame_reply(str(e))
        problems = preview(found[1], choices.waiting(career))["problems"]
        if problems and not preview(found[1], old)["problems"]:  # it can't be done, so go back to what was waiting before
            choices.restore(career, old)
            return ingame_reply(problems[-1])
        return ingame_reply()

    @app.post("/ingame/report")
    def ingame_report():
        """How the game's bottom bar is built, from our page in the game. Kept in one small file, to fix problems with."""
        from_the_game(REPORT_LIMIT)
        backup_dir.parent.mkdir(parents=True, exist_ok=True)
        (backup_dir.parent / "ingame-report.txt").write_text(f"origin: {request.headers.get('Origin', '')}\n{request.get_data(as_text=True)}", encoding="utf-8")
        return "", 204

    @app.post("/ingame/screen")
    def ingame_screen():
        """How one of the game's screens is built, from the screen recorder. Kept on this PC only."""
        from_the_game(SCREEN_LIMIT)
        folder = backup_dir.parent / "screens"
        folder.mkdir(parents=True, exist_ok=True)
        count = len(list(folder.glob("*.json")))
        if count < MOST_SCREENS:
            (folder / f"{count + 1:03}.json").write_text(request.get_data(as_text=True), encoding="utf-8")
        return "", 204

    @app.route("/s/<slot>/changes")
    def changes_page(slot):
        def view(con):
            every = archive.edits(slot) if archive else []
            shown = every[:EDITS_SHOWN]
            for e in shown:
                e["total"] = len(e["changes"] or [])
                e["stuck"] = 0 if e["undone"] or e["changes"] is None else changelog.conflicts(con, e["changes"])
                e["lines"] = [line for group in e["summary"] for line in group["changes"]]
            return {"on": archive is not None, "edits": shown, "older": len(every) - len(shown)}
        return page("changes.html", slot, view)

    @app.route("/s/<slot>/changes/<code>/undo", methods=["POST"])
    def undo_edit(slot, code):
        edit = next((e for e in (archive.edits(slot) if archive else []) if e["code"] == code), None) or abort(404)

        def change(con):
            if edit["undone"]:
                raise ValueError("this edit has already been undone")
            changelog.undo(con, edit["changes"])
            return [{"heading": f"Undid: {g['heading']}", "changes": [f"{line} (put back)" for line in g["changes"]]} for g in edit["summary"]]

        return save_and_report(slot, change, "changes_page", undo_of=code)

    @app.route("/s/<slot>/")
    def save_home(slot):
        return redirect(url_for("engines", slot=slot))

    @app.route("/s/<slot>/engines", methods=["GET", "POST"])
    def engines(slot):
        if request.method == "GET":
            return page("engines.html", slot, queries.engines, stat_fields=ENGINE_FIELDS, ranges=edits.STAT_SCALE)
        form = request.form

        def change(con):
            groups = []
            for maker in queries.engines(con)["manufacturers"]:
                stats = {}
                for key, (part_type, stat), label in ENGINE_FIELDS:
                    raw = form.get(f"stat-{maker['id']}-{part_type}-{stat}", "").strip()
                    if raw:
                        stats[(part_type, stat)] = parse_number(raw, f"{maker['name']} {label}", whole=False)
                changes = edits.set_engine_stats(con, maker["id"], stats)
                if changes:
                    groups.append({"heading": maker["name"], "changes": changes})
            return groups

        return save_and_report(slot, change, "engines")

    @app.route("/s/<slot>/development", methods=["GET", "POST"])
    def development_page(slot):
        if request.method == "GET":
            seed = secrets.randbelow(2**31)

            def view(con):
                races, last_day = development.races_since_last_run(con)
                reset_due = development.reset_due(con)
                return {"traits": development.get_traits(con), "makers": development.makers(con),
                        "preview": None if reset_due else development.plan_run(con, seed),
                        "reset": development.plan_reset(con, seed) if reset_due else None,
                        "behind": development.customers_behind(con), "races": races,
                        "has_run": last_day is not None, "history": development.history(con),
                        "era": development.current_era(con), "timeline": development.timeline(con),
                        "random": development.random_mode(con), "projects": projects.view(con),
                        "waiting": choices.waiting(queries.career_id(con)), "problems": choices.problems(queries.career_id(con)),
                        "regs": {r["season"]: development.regs_options(con, r["season"])
                                 for r in development.timeline(con)}}
            return page("development.html", slot, view, seed=seed, trait_names=development.TRAITS,
                        trait_labels=development.TRAIT_LABELS, trait_help=development.TRAIT_HELP,
                        eras=development.ERAS, focus_choices=development.REGS_FOCUS,
                        shake_choices=development.REGS_SHAKE_UP, reliability_choices=development.REGS_RELIABILITY)
        form = request.form

        def change(con):
            groups = []
            era_changes = []
            for row in development.timeline(con):
                raw = form.get(f"era-{row['season']}")
                if raw is None or raw == "secret":
                    continue
                era_changes += development.set_era(con, row["season"], raw or None)
            for row in development.timeline(con):
                season = row["season"]
                if row["set"] != "newregs" or f"regs-{season}-focus" not in form:
                    continue
                prepared = [int(p) for p in form.getlist(f"regs-{season}-prepared") if p.isdigit()]
                era_changes += development.set_regs_options(
                    con, season, form[f"regs-{season}-focus"], form.get(f"regs-{season}-shake", ""),
                    form.get(f"regs-{season}-reliability", ""), form.get(f"regs-{season}-favoured", ""), prepared)
            if "random" in form:
                era_changes += development.set_random_mode(con, form["random"] == "1", secrets.randbelow(2**31))
            if era_changes:
                groups.append({"heading": "Regulation eras", "changes": era_changes})
            for maker_id, name, _ in development.makers(con):
                values = {}
                for trait in development.TRAITS:
                    raw = form.get(f"trait-{maker_id}-{trait}", "").strip()
                    if raw:
                        values[trait] = parse_number(raw, f"{name} {development.TRAIT_LABELS[trait]}")
                changes = development.set_traits(con, maker_id, values)
                if changes:
                    groups.append({"heading": f"{name} traits", "changes": changes})
            return groups

        return save_and_report(slot, change, "development_page")

    @app.route("/s/<slot>/engine")
    def programme_page(slot):
        def view(con):
            data, everyone = programme.view(con), projects.view(con)
            mine = next((m for m in everyone["everyone"] if m["yours"]), None) if data["mine"] else None
            return {**data, "overhaul": everyone["overhaul"], "research": mine["research"] if mine else None, "spent": mine["spent"] if mine else 0}
        return page("programme.html", slot, view)

    @app.post("/s/<slot>/engine/start")
    def programme_start(slot):
        partner, name = request.form.get("partner") or None, request.form.get("name", "").strip()
        return save_and_report(slot, lambda con: [{"heading": "Your engine", "changes": projects.start_programme(con, partner, name)}], "programme_page")

    @app.post("/s/<slot>/engine/stop")
    def programme_stop(slot):
        return save_and_report(slot, lambda con: [{"heading": "Your engine", "changes": projects.stop_programme(con)}], "programme_page")

    @app.post("/s/<slot>/engine/prices")
    def programme_prices(slot):
        def change(con):
            new = {}
            for key, (label, _, unit) in programme.PRICES.items():
                raw = request.form.get(f"price-{key}", "").strip()
                if raw:
                    new[key] = parse_millions(raw, label) if unit == "$" else parse_number(raw, label)
            changes = programme.set_prices(con, new)
            return [{"heading": "Engine prices", "changes": changes}] if changes else []
        return save_and_report(slot, change, "programme_page")

    @app.route("/s/<slot>/development/projects/off", methods=["POST"])
    def projects_off(slot):
        return save_and_report(slot, lambda con: [{"heading": "Engine projects", "changes": projects.turn_off(con)}], "development_page")

    @app.route("/s/<slot>/development/run", methods=["POST"])
    def development_run(slot):
        try:
            seed = int(request.form.get("seed", ""))
        except ValueError:
            abort(400)
        return save_and_report(slot, lambda con: development.apply_run(con, seed), "development_page")

    @app.route("/s/<slot>/development/reset", methods=["POST"])
    def development_reset(slot):
        try:
            seed = int(request.form.get("seed", ""))
        except ValueError:
            abort(400)
        return save_and_report(slot, lambda con: development.apply_reset(con, seed), "development_page")

    @app.route("/s/<slot>/results")
    def results_page(slot):
        race_id, season = request.args.get("race", type=int), request.args.get("season", type=int)
        session, kept = request.args.get("session"), archive.shelf(slot) if archive else None
        return page("results.html", slot,
                    lambda con: race_results.season_results(con, race_id, season, session, kept))

    @app.route("/s/<slot>/history")
    def history_page(slot):
        season = request.args.get("season", type=int)

        def view(con):
            shelf = archive.shelf(slot) if archive else None
            kept = {s: d["history"] for s, d in shelf.seasons().items()} if shelf else {}
            return {**career.career_history(con, season, kept), "saved_from": shelf.start() if shelf else None}
        return page("history.html", slot, view)

    @app.route("/s/<slot>/rnd")
    def rnd_page(slot):
        chosen = {k: request.args.get(k, type=int) for k in ("team", "part", "stat", "season", "old", "new", "cteam", "cpart")}
        return page("rnd.html", slot, lambda con: rnd.overview(
            con, **chosen, gap=request.args.get("view") == "gap", engine_stat=request.args.get("engine_stat"),
            kept=archive.shelf(slot) if archive else None))

    @app.route("/s/<slot>/people")
    def people_page(slot):
        chosen = {k: request.args.get(k, type=int) for k in ("job", "team", "a", "b")}
        return page("people.html", slot, lambda con: people.overview(
            con, request.args.get("view"), request.args.get("group"), **chosen))

    @app.route("/s/<slot>/people/<int:staff_id>", methods=["GET", "POST"])
    def person_page(slot, staff_id):
        if request.method == "GET":
            return page("person.html", slot, lambda con: people.person(con, staff_id) or abort(404),
                        all_skills=people.SKILLS, weights=people.OVERALL_WEIGHTS, extras=people.EXTRAS,
                        limits=people.LIMITS)
        form = request.form

        def change(con):
            who = people.person(con, staff_id) or abort(404)
            skills = {s: parse_number(form[f"skill-{s}"], label) for s, label in people.SKILLS[who["job"]].items()
                      if form.get(f"skill-{s}", "").strip()}
            extras = {k: parse_number(form[f"extra-{k}"], label) for k, label in people.EXTRAS.items()
                      if form.get(f"extra-{k}", "").strip()}
            changes = people.set_ratings(con, staff_id, skills, extras)
            return [{"heading": who["name"], "changes": changes}] if changes else []

        return save_and_report(slot, change, "person_page", staff_id=staff_id)

    @app.route("/s/<slot>/people/<int:staff_id>/contract", methods=["GET", "POST"])
    def contract_page(slot, staff_id):
        if request.method == "GET":
            def view(con):
                who = people.contract_person(con, staff_id) or abort(404)
                years = people.contract_years(con)
                return {**who, "season": years[0], "years": sorted({who["contract"]["end"], *years})}
            return page("contract.html", slot, view, limits=people.CONTRACT_LIMITS)
        labels = {"end": "End year", "salary": "Salary a year", "race_bonus": "Race bonus", "bonus_place": "Race bonus place"}
        form = request.form

        def change(con):
            who = people.contract_person(con, staff_id) or abort(404)
            terms = {t: parse_number(form[t], label) for t, label in labels.items() if form.get(t, "").strip()}
            changes = people.set_contract(con, staff_id, **terms)
            return [{"heading": f"{who['name']}'s contract", "changes": changes}] if changes else []

        return save_and_report(slot, change, "contract_page", staff_id=staff_id)

    @app.route("/s/<slot>/people/swap", methods=["GET", "POST"])
    def swap_page(slot):
        a, b = request.values.get("a", type=int), request.values.get("b", type=int)
        if request.method == "GET":
            def view(con):
                data = {"a": a, "b": b, "drivers": transfers.swappable(con)}
                try:
                    return {**data, **(transfers.plan_swap(con, a, b) if a and b else {})}
                except ValueError as e:
                    return {**data, "error": str(e)}
            return page("swap.html", slot, view, seat=transfers.seat)
        return save_and_report(slot, lambda con: transfers.swap_drivers(con, a, b), "swap_page")

    @app.route("/s/<slot>/people/sign", methods=["GET", "POST"])
    def sign_page(slot):
        driver = request.values.get("driver", type=int)
        team, _, pos = request.values.get("seat", "").partition("-")
        team, pos = (int(team), int(pos)) if team.isdigit() and pos.isdigit() else (None, None)
        if request.method == "GET":
            def view(con):
                data = {"driver": driver, "team": team, "pos": pos, **transfers.signings(con)}
                try:
                    return {**data, "plan": transfers.plan_signing(con, driver, team, pos) if driver and team else None}
                except ValueError as e:
                    return {**data, "error": str(e)}
            return page("signing.html", slot, view, limits=people.CONTRACT_LIMITS)
        form = request.form

        def change(con):
            terms = {t: parse_number(form.get(t, ""), label) for t, label in [
                ("end", "End year"), ("salary", "Salary a year"), ("signing_bonus", "Signing bonus"),
                ("race_bonus", "Race bonus"), ("bonus_place", "Race bonus place")]}
            return transfers.sign_driver(con, driver, team, pos, **terms)

        return save_and_report(slot, change, "sign_page")

    @app.route("/s/<slot>/people/sign/cancel", methods=["POST"])
    def cancel_signing(slot):
        driver = request.form.get("driver", type=int)
        return save_and_report(slot, lambda con: transfers.cancel_signing(con, driver), "sign_page")

    @app.route("/s/<slot>/teams")
    def teams_page(slot):
        return page("teams.html", slot, facilities.overview)

    @app.route("/s/<slot>/teams/<int:team_id>/facilities", methods=["GET", "POST"])
    def facilities_page(slot, team_id):
        if request.method == "GET":
            return page("facilities.html", slot, lambda con: facilities.team(con, team_id) or abort(404))
        form = request.form

        def change(con):
            data = facilities.team(con, team_id) or abort(404)
            changes = {}
            for kind, now in data["team"]["buildings"].items():
                name = facilities.BUILDINGS[kind][0]
                level, condition = form.get(f"level-{kind}", "").strip(), form.get(f"condition-{kind}", "").strip()
                changes[kind] = (parse_number(level, f"{name} level") if level else now["level"],
                                 parse_number(condition, f"{name} condition") if condition else now["condition"])
            lines = facilities.set_buildings(con, team_id, changes)
            return [{"heading": f"{data['team']['name']} facilities", "changes": lines}] if lines else []

        return save_and_report(slot, change, "facilities_page", team_id=team_id)

    @app.route("/s/<slot>/teams/pit-crews", methods=["GET", "POST"])
    def pit_crews_page(slot):
        if request.method == "GET":
            return page("pitcrews.html", slot, teams.pit_crews)
        form = request.form

        def change(con):
            groups = []
            for row in teams.pit_crews(con)["teams"]:
                skills = {s: parse_number(form[f"pit-{row['id']}-{s}"], f"{row['name']} {label.lower()}")
                          for s, label in teams.PIT_SKILLS.items() if form.get(f"pit-{row['id']}-{s}", "").strip()}
                changes = teams.set_pit_crew(con, row["id"], skills)
                if changes:
                    groups.append({"heading": f"{row['name']} pit crew", "changes": changes})
            return groups

        return save_and_report(slot, change, "pit_crews_page")

    @app.route("/s/<slot>/teams/board", methods=["GET", "POST"])
    def board_page(slot):
        if request.method == "GET":
            return page("board.html", slot, teams.board)
        form = request.form

        def change(con):
            groups = []
            if form.get("confidence", "").strip():
                changes = teams.set_confidence(con, parse_number(form["confidence"], "Board confidence"))
                if changes:
                    groups.append({"heading": "Your board", "changes": changes})
            for row in teams.board(con)["teams"]:
                chosen = {key: parse_number(form[f"{field}-{row['id']}"], f"{row['name']} {label}")
                          for key, field, label in [("target", "target", "target"), ("goal", "goal", "goal"), ("end", "end", "deadline")]
                          if form.get(f"{field}-{row['id']}", "").strip()}
                changes = teams.set_targets(con, row["id"], **chosen)
                if changes:
                    groups.append({"heading": row["name"], "changes": changes})
            return groups

        return save_and_report(slot, change, "board_page")

    @app.route("/s/<slot>/teams/cars")
    def cars_page(slot):
        return page("cars.html", slot, lambda con: cars.overview(con, request.args.get("part", type=int)))

    @app.route("/s/<slot>/teams/cars/balance", methods=["GET", "POST"])
    def balance_page(slot):
        if request.method == "GET":
            return page("balance.html", slot, cars.balance_view)
        form = request.form

        def change(con):
            adjust = {t["id"]: parse_number(form[f"adjust-{t['id']}"], f"{t['name']} boost or penalty", whole=False)
                      for t in cars.balance_view(con)["teams"] if form.get(f"adjust-{t['id']}", "").strip()}
            lines = cars.balance(con, parse_number(form.get("closer", "0"), "Bring the grid closer"), adjust, "lasting" in form)
            return [{"heading": "Grid balance", "changes": lines}] if lines else []

        return save_and_report(slot, change, "balance_page")

    @app.route("/s/<slot>/teams/<int:team_id>/car", methods=["GET", "POST"])
    def car_page(slot, team_id):
        if request.method == "GET":
            return page("car.html", slot, lambda con: cars.car(con, team_id) or abort(404))
        form = request.form

        def change(con):
            data = cars.car(con, team_id) or abort(404)
            scores = {}
            for field, raw in form.items():
                bits = field.split("-")
                if bits[0] == "stat" and len(bits) == 3 and bits[1].isdigit() and bits[2].isdigit() and raw.strip():
                    stat = int(bits[2])
                    scores[int(bits[1]), stat] = parse_number(raw, cars.CAR_STATS.get(stat, "Stat"), whole=False)
            lines = cars.set_stats(con, team_id, scores)
            return [{"heading": f"{data['team']['name']} car", "changes": lines}] if lines else []

        return save_and_report(slot, change, "car_page", team_id=team_id)

    @app.route("/s/<slot>/teams/sponsors")
    def sponsors_page(slot):
        return page("sponsors.html", slot, sponsors.overview)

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
                summary.append({"heading": team["team"], "changes": edits.set_supplier(con, team_id, maker_id)})
            return summary

        return save_and_report(slot, change, "suppliers")

    @app.route("/s/<slot>/saved/<key>")
    def saved(slot, key):
        if key not in results:
            return redirect(url_for("engines", slot=slot))
        return page("saved.html", slot, lambda con: None, result=results[key])

    @app.route("/s/<slot>/regulations", methods=["GET", "POST"])
    def regulations(slot):
        if request.method == "GET":
            return page("regulations.html", slot, queries.regulations)
        form = request.form

        def change(con):
            data = queries.regulations(con)
            rules = []
            for rule in data["rules"]:
                raw = form.get(f"rule-{rule['key']}", "").strip()
                if not raw:
                    continue
                value = parse_millions(raw, rule["name"]) if rule["money"] else parse_number(raw, rule["name"])
                rules += edits.set_rule(con, rule["key"], value)
            hours = []
            for package, rows in data["resources"].items():
                for pos, wind_tunnel, cfd in rows:
                    wt_raw = form.get(f"res-{package}-{pos}-wt", "").strip()
                    cfd_raw = form.get(f"res-{package}-{pos}-cfd", "").strip()
                    if wt_raw or cfd_raw:
                        hours += edits.set_part_resources(
                            con, package, pos,
                            parse_number(wt_raw, f"Wind tunnel P{pos}") if wt_raw else wind_tunnel,
                            parse_number(cfd_raw, f"CFD P{pos}") if cfd_raw else cfd)
            return [g for g in ({"heading": "Rules", "changes": rules},
                                {"heading": "Wind tunnel and CFD", "changes": hours}) if g["changes"]]

        return save_and_report(slot, change, "regulations")

    @app.route("/s/<slot>/money", methods=["GET", "POST"])
    def money(slot):
        if request.method == "GET":
            return page("money.html", slot, queries.finances)
        form = request.form

        def optional(name, label, parse):
            raw = form.get(name, "").strip()
            return parse(raw, label) if raw else None

        def change(con):
            data = queries.finances(con)
            groups = []
            season = edits.set_season_money(
                con,
                prize_pool=optional("prize_pool", "Prize pot", parse_millions),
                entry_base=optional("entry_base", "Entry fee", parse_number),
                entry_per_point_first=optional("entry_first", "Entry fee per point", parse_number),
                entry_per_point_other=optional("entry_other", "Entry fee per point", parse_number))
            shares = {}
            for p in data["prize_split"]:
                raw = form.get(f"share-{p['position']}", "").strip()
                if raw:
                    shares[p["position"]] = parse_number(raw, f"P{p['position']} share", whole=False) / 100
            season += edits.set_prize_split(con, shares) if shares else []
            groups.append({"heading": "Prize money and entry fees", "changes": season})
            board = []
            for pos, _ in data["board_payments"]:
                value = optional(f"board-{pos}", f"Board payment P{pos}", parse_millions)
                if value is not None:
                    board += edits.set_board_payment(con, pos, value)
            groups.append({"heading": "Board payments", "changes": board})
            for b in data["balances"]:
                value = optional(f"balance-{b['team_id']}", f"{b['team']} balance", parse_millions)
                if value is not None:
                    groups.append({"heading": b["team"], "changes": edits.set_balance(con, b["team_id"], value)})
            return [g for g in groups if g["changes"]]

        return save_and_report(slot, change, "money")

    return app


def parse_number(raw: str, label: str, whole: bool = True) -> float:
    """A number typed in a form. Commas and $ are allowed."""
    try:
        value = float(raw.replace(",", "").replace("$", "").strip())
    except ValueError:
        raise ValueError(f"{label}: '{raw}' isn't a number") from None
    if whole:
        if not value.is_integer():
            raise ValueError(f"{label} must be a whole number")
        return int(value)
    return value


def parse_millions(raw: str, label: str) -> int:
    """An amount typed in millions of dollars (508.7 means $508,700,000)."""
    return round(parse_number(raw.upper().rstrip("M"), label, whole=False) * 1_000_000)
