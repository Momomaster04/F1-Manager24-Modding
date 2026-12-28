"""The control panel: a local web app for viewing and editing a career save."""
from __future__ import annotations

import json
import secrets
import tempfile
from contextlib import nullcontext
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

from flask import Flask, abort, jsonify, redirect, render_template, request, url_for

from .. import carrules, cars, changelog, contracts, development, edits, facilities, future, ingame, people, preseason, programme, projects, queries, report, rnd, schedule, sponsors, supply, teams, transfers
from .. import history as career
from .. import home
from .. import rating, stats
from .. import results as race_results
from ..archive import Archive
from ..diff import diff_databases
from ..safety import GameRunningError, bin_save, binned_saves, game_running, install_save, restore_save
from ..savefile import Save
from .autopilot import Choices, note_test, preview
from .look import TABS, shades, tabs

NOT_CAREERS = {"player", "customisation", "scenario"}  # the game's settings files, not careers
REPORT_LIMIT = 200_000  # bytes, for a report from our page inside the game
SCREEN_LIMIT, MOST_SCREENS = 3_000_000, 200  # what the screen recorder may send, and how many screens are kept
CHOICES_FILE = "engine-choices.json"
CHOICE_LIMIT = 2_000  # bytes, for one choice made on our page inside the game
ENGINE_KINDS = (projects.PROGRAMME, projects.STOP, projects.NAME, projects.PRICES, projects.DEAL, projects.LEAVE, projects.FUTURE, projects.SUPPLY)  # what the Your engine page changes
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
                    cache[key]["phase"] = preseason.phase(con)
                    cache[key]["colour"] = queries.team_colours(con).get(cache[key]["team_id"])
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
    app.jinja_env.filters["shades"] = shades
    def spoiler(info: dict) -> bool:
        """Whether the page being opened would give away how good the other cars are."""
        if request.endpoint not in ("cars_page", "balance_page", "car_page", "rnd_page") or not preseason.secret(info["phase"], choices.secrecy(info["career"])):
            return False
        return request.endpoint != "car_page" or (request.view_args or {}).get("team_id") != info["team_id"]

    def known(info: dict) -> str:
        """What's known about the other cars, with a test that has been run but isn't in the save yet."""
        return "after" if info["phase"] == "before" and choices.tests.result(info["career"]) else info["phase"]

    app.jinja_env.globals.update(tabs=TABS, open_tab=tabs, spoiler=spoiler, known=known)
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
        choices.meet(saves, save_dir)
        return (saves[0]["slot"], Save.load(save_dir / f"{saves[0]['slot']}.sav")) if saves else None

    def test_kept(slot: str, career: str) -> dict | None:
        """A finished test that isn't in the save yet. Only the save being played has one."""
        saves = list_saves(save_dir, summaries)[0]
        return note_test(choices, save_dir / f"{slot}.sav", career) if saves and saves[0]["slot"] == slot else None

    def test_laps(slot: str, save: Save, season: int | None) -> dict | None:
        with save.read() as con:
            result = preseason.latest(con, test_kept(slot, queries.career_id(con)), season)
        return preseason.replay(result) if result else None

    def ingame_reply(problem: str | None = None):
        found = played_save()
        if not found:
            reply, status = {"error": "No career saves were found."}, 404
        else:
            slot, save = found
            with save.read() as con:
                day, career = queries.game_date(con.execute("SELECT Day FROM Player_State").fetchone()[0]), queries.career_id(con)
            test = note_test(choices, save_dir / f"{slot}.sav", career)
            live = choices.tests.going(career)
            data = preview(save, choices.waiting(career), also=lambda con: {**ingame.engine_page(con), "test": preseason.view(con, test, mode=choices.secrecy(career), live=live)})  # with new names and prices already in
            reply, status = {**data.pop("also"), "slot": slot, "date": f"{day:%d %b %Y}".lstrip("0"), "programme": data}, 200
            data["problems"] += [problem] if problem else choices.problems(career)
        return for_the_game(reply, status)

    def for_the_game(reply: dict, status: int = 200):
        response = jsonify(reply)
        response.headers["Access-Control-Allow-Origin"] = "*"  # the game's menus aren't on this address; it's only game data
        response.headers["Cache-Control"] = "no-store"
        return response, status

    @app.route("/ingame/engines.json")
    def ingame_engines():
        """The numbers for our page inside the game."""
        return ingame_reply()

    @app.route("/ingame/preseason.json")
    def ingame_preseason():
        """Every lap of a preseason test, for the live timing screen inside the game."""
        found = played_save()
        laps = test_laps(*found, request.args.get("season", type=int)) if found else None
        return for_the_game(laps) if laps else for_the_game({"error": "There's no preseason test to show yet."}, 404)

    @app.route("/ingame/live.json")
    def ingame_live():
        """How the test the player is running stands now. Asked about once a second, so no save is opened for it."""
        saves = list_saves(save_dir, summaries)[0]
        shown = choices.tests.look(saves[0]["career"]) if saves else None
        return for_the_game(shown or {"error": "There's no test going on."}, 200 if shown else 404)

    @app.post("/ingame/live")
    def ingame_live_do():
        """A button on the live test, in the game or on the panel's own page."""
        from_the_game(CHOICE_LIMIT)
        raw, found = request.get_json(force=True, silent=True), played_save()
        if not isinstance(raw, dict) or not found:
            abort(400)
        slot, save = found
        with save.read() as con:
            career = queries.career_id(con)
            note_test(choices, save_dir / f"{slot}.sav", career)
            try:
                if raw.get("do") in ("start", "team"):
                    if not preseason.can_run(con):
                        raise ValueError("this season's test can't be run any more")
                    if choices.tests.entry(career):
                        raise ValueError("this season's test has been started already")
                    start = preseason.begin(con, preseason.read_days(con, raw.get("days")), preseason.read_sets(raw.get("sets")), hands=raw["do"] == "start")
                    choices.tests.start(career, start)
                    if raw["do"] == "team":
                        choices.tests.finish(career)
                elif raw.get("do") == "again":
                    if not preseason.can_run(con):
                        raise ValueError("the test is in the save, so it can't be run again")
                    choices.tests.forget(career)
                else:
                    choices.tests.do(career, raw)
            except ValueError as e:
                return for_the_game({"problem": str(e)[0].upper() + str(e)[1:] + "."})
        return for_the_game(choices.tests.look(career) or {"gone": True})

    @app.route("/ingame/secret.json")
    def ingame_secret():
        """Whether the game's own Car Analysis screen may show the other cars. Asked often, so no save is opened for it."""
        saves = list_saves(save_dir, summaries)[0]
        if not saves:
            return for_the_game({"hide": False})
        s = saves[0]
        return for_the_game({"hide": preseason.secret(s["phase"], choices.secrecy(s["career"])), "phase": known(s), "team": s["team"].strip()})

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
                if raw.get("kind") == "secret":  # not something for the save
                    choices.set_secrecy(career, str(raw.get("mode")))
                    return ingame_reply()
                choice = None if raw.get("kind") == "forget" else projects.read_choice(con, raw, secrets.randbelow(2**31))
            except ValueError as e:
                return ingame_reply(str(e))
        if choice is None:
            forget(career, str(raw.get("id")))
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
        if choice["kind"] == projects.FUTURE and choice["what"] == future.KEEP and not planned_in(found[1]):
            choices.discard(career, projects.FUTURE)  # that's what happens anyway
        if choice["kind"] == projects.SUPPLY and choice["years"] is None and not signed_in(found[1], choice["team"]):
            choices.remove(career, {c["id"] for c in choices.waiting(career) if c["kind"] == projects.SUPPLY and c["team"] == choice["team"]})  # it was only waiting
        return ingame_reply()

    def signed_in(save: Save, team: int) -> bool:
        with save.read() as con:
            return team in supply.signed(con)

    def planned_in(save: Save) -> bool:
        with save.read() as con:
            now = future.view(con)
        return bool(now) and now["planned"]["what"] != future.KEEP

    def forget(career: str, number: str) -> None:
        """Take back a waiting choice. Without its engine, there's nothing to name or develop either."""
        kind = next((c["kind"] for c in choices.waiting(career) if c["id"] == number), None)
        choices.remove(career, {number})
        if kind == projects.PROGRAMME:
            choices.discard(career, projects.NAME, projects.START, projects.REDIRECT)

    def supplier_screen(starting: bool, problem: str | None = None):
        """What our cards on the game's engine supplier screen show: for a career that's about to start, or the one being played."""
        if starting:
            new = choices.new_career()
            return for_the_game({**programme.new_career_view(programme.check_prices(new["prices"]), new["name"], new["plan"], new["years"]), "problem": problem})
        found = played_save()
        if not found:
            return for_the_game({"error": "No career saves were found."}, 404)
        with found[1].read() as con:
            waiting, before = choices.waiting(queries.career_id(con)), programme.view(con)
        chosen = next((c for c in waiting if c["kind"] == projects.PROGRAMME), None)
        now = preview(found[1], [c for c in waiting if c["kind"] in (projects.PRICES, projects.NAME)])["own"] if waiting else before
        if waiting:
            now = {**now, "deal": preview(found[1], waiting)["own"]["deal"]}
        return for_the_game({**now, "leaving": any(c["kind"] == projects.LEAVE for c in waiting), "chosen": {"partner": chosen["partner"]} if chosen else None, "name": chosen["name"] if chosen else "", "problem": problem})

    @app.route("/ingame/supplier.json")
    def ingame_supplier():
        return supplier_screen(request.args.get("page") == "start")

    @app.post("/ingame/supplier")
    def ingame_supplier_choose():
        """A card picked on the engine supplier screen, or let go again."""
        from_the_game(CHOICE_LIMIT)
        raw = request.get_json(force=True, silent=True)
        if isinstance(raw, dict) and ("years" in raw or "leave" in raw):
            return supplier_deal(raw)
        if not isinstance(raw, dict) or raw.get("partner") not in (None, *programme.PARTNERS) or type(raw.get("on")) is not bool:
            abort(400)
        if raw.get("page") == "start":
            choices.plan_engine(raw["on"], raw["partner"], list_saves(save_dir, summaries)[0])
            return supplier_screen(True)
        found = played_save()
        if not found:
            abort(400)
        with found[1].read() as con:
            career, choice = queries.career_id(con), projects.read_choice(con, {"kind": projects.PROGRAMME, "partner": raw["partner"]}, 0)
        old = choices.waiting(career)
        for c in old:
            if c["kind"] == projects.PROGRAMME:
                choice["name"] = c["name"]
                forget(career, c["id"])
        if raw["on"]:
            choices.add(career, choice)
            problems = preview(found[1], choices.waiting(career))["problems"]
            if problems:
                choices.restore(career, old)
                return supplier_screen(False, problems[-1])
        return supplier_screen(False)

    def supplier_deal(raw: dict):
        """How long to sign with a supplier for, or leaving one early, from the engine supplier screen."""
        if raw.get("years") not in (None, *contracts.YEARS) or type(raw.get("leave", False)) is not bool:
            abort(400)
        if raw.get("page") == "start":
            choices.set_new_career(years=raw.get("years"))
            return supplier_screen(True)
        found = played_save()
        if not found:
            abort(400)
        with found[1].read() as con:
            career, day, season, coming = queries.career_id(con), projects._today(con), projects._season(con), contracts.coming(con)
        old = choices.waiting(career)
        if raw.get("leave") is False:  # stay after all, which takes back whatever was signed instead
            choices.discard(career, projects.LEAVE, projects.DEAL)
            return supplier_screen(False)
        choice = {"kind": projects.LEAVE, "season": season} if raw.get("leave") else {"kind": projects.DEAL, "years": raw["years"], "season": coming}
        choices.add(career, {**choice, "day": day, "label": projects.describe(None, choice)})
        problems = preview(found[1], choices.waiting(career))["problems"]
        if problems:
            choices.restore(career, old)
        return supplier_screen(False, problems[-1] if problems else None)

    @app.post("/ingame/report")
    def ingame_report():
        """How the game's bottom bar is built, from our page in the game. Kept in one small file, to fix problems with."""
        from_the_game(REPORT_LIMIT)
        backup_dir.parent.mkdir(parents=True, exist_ok=True)
        (backup_dir.parent / ("ingame-analysis.txt" if request.args.get("about") == "analysis" else "ingame-report.txt")).write_text(f"origin: {request.headers.get('Origin', '')}\n{request.get_data(as_text=True)}", encoding="utf-8")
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
        kept = archive.shelf(slot) if archive else None
        return page("home.html", slot, lambda con: home.view(con, kept), stat_fields=ENGINE_FIELDS, ranges=edits.STAT_SCALE)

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
        save, info = open_save(slot)
        everyone = preview(save, choices.waiting(info["career"]))  # as it'll be once the game is closed
        data = everyone["own"]
        mine = next((m for m in everyone["everyone"] if m["yours"]), None) if data["mine"] else None
        about = [c["label"] for c in everyone["waiting"] if c["kind"] in ENGINE_KINDS]
        return render_template("programme.html", slot=slot, info=info, label=labels.get(slot), token=form_token, waiting=about, queued=request.args.get("queued"),
                               data={**data, "overhaul": everyone["overhaul"], "research": mine["research"] if mine else None, "spent": mine["spent"] if mine else 0})

    def change_engine(slot: str, kind: str, heading: str, back: str = "programme_page", **parts):
        """Change something about the player's own engine: in the save, or if the game is open, as soon as it closes."""
        if request.form.get("token") != form_token:
            abort(403)
        save, info = open_save(slot)
        with save.read() as con:
            choice = {"kind": kind, "day": projects._today(con), **parts}
            choice["label"] = projects.describe(con, choice)
        career, old = info["career"], choices.waiting(info["career"])
        if kind == projects.STOP and any(c["kind"] == projects.PROGRAMME for c in old):  # it was never started
            forget(career, next(c["id"] for c in old if c["kind"] == projects.PROGRAMME))
            return redirect(url_for("programme_page", slot=slot))
        if old or (check_game and game_running()):  # after whatever is waiting already
            choices.add(career, choice)
            problems = preview(save, choices.waiting(career))["problems"]
            if not problems:
                return redirect(url_for(back, slot=slot, queued=1))
            choices.restore(career, old)
            return not_saved(slot, ValueError(problems[-1]), back)

        def change(con):
            done, problems = projects.apply_choices(con, [choice])
            if problems:
                raise ValueError(f"{problems[0][0].upper()}{problems[0][1:]}.")
            return [{"heading": heading, "changes": done}] if done else []
        return save_and_report(slot, change, back)

    def prices_sent() -> dict[str, int]:
        new = {}
        for key, (label, _, unit) in programme.PRICES.items():
            raw = request.form.get(f"price-{key}", "").strip()
            if raw:
                new[key] = parse_millions(raw, label) if unit == "$" else parse_number(raw, label)
        return new

    def keep_for_new_careers(new: dict[str, int]) -> None:
        choices.set_new_career(prices={k: v for k, v in programme.check_prices(new).items() if v != programme.PRICES[k][1]})

    def not_saved(slot: str, problem: ValueError, back: str = "programme_page"):
        key = secrets.token_urlsafe(8)
        results[key] = {"error": f"{str(problem)[0].upper()}{str(problem)[1:]}.", "back": back, "back_to": {}}
        return redirect(url_for("saved", slot=slot, key=key))

    @app.route("/new-career", methods=["GET", "POST"])
    def new_career():
        """The engine, name and prices for a career that hasn't started yet."""
        problem = None
        if request.method == "POST":
            if request.form.get("token") != form_token:
                abort(403)
            who, name = request.form.get("engine", ""), request.form.get("name", "").strip()
            try:
                name = programme.tidy_name(name) if name else ""
                keep_for_new_careers(prices_sent())
                years = request.form.get("years", "")
                choices.set_new_career(name=name, years=int(years) if years in {str(y) for y in contracts.YEARS} else None)
                partner = who if who in programme.PARTNERS else None
                was = choices.new_career()["plan"]
                if bool(was) != (who != "") or was and was["partner"] != partner:
                    choices.plan_engine(who != "", partner, list_saves(save_dir, summaries)[0])
                return redirect(url_for("new_career", saved=1))
            except ValueError as e:
                problem = str(e)
        new = choices.new_career()
        return render_template("new_career.html", token=form_token, problem=problem, saved=request.args.get("saved"),
                               data=programme.new_career_view(programme.check_prices(new["prices"]), new["name"], new["plan"], new["years"]))

    @app.post("/s/<slot>/engine/start")
    def programme_start(slot):
        partner, name = request.form.get("partner") or None, request.form.get("name", "").strip()
        return change_engine(slot, projects.PROGRAMME, "Your engine", partner=partner, name=name)

    @app.post("/s/<slot>/engine/stop")
    def programme_stop(slot):
        return change_engine(slot, projects.STOP, "Your engine")

    @app.post("/s/<slot>/engine/next")
    def next_engine_saved(slot):
        what, _, partner = request.form.get("what", "").partition(":")
        years = request.form.get("years", "")
        with open_save(slot)[0].read() as con:
            season = future.season_for(con)
        if what not in (future.KEEP, future.PARTNER, future.ALONE, future.CUSTOMER, future.RETURN) or years and years not in {str(y) for y in contracts.YEARS}:
            abort(400)
        return change_engine(slot, projects.FUTURE, "Your engine", what=what, partner=partner or None, supplier=request.form.get("supplier"), years=int(years) if years else None, season=season)

    @app.post("/s/<slot>/engine/supply")
    def supply_saved(slot):
        team, years = request.form.get("team", ""), request.form.get("years", "")
        if not team.isdigit() or years and years not in {str(y) for y in contracts.YEARS}:
            abort(400)
        with open_save(slot)[0].read() as con:
            season = future.season_for(con)
        return change_engine(slot, projects.SUPPLY, "Your customers", team=int(team), years=int(years) if years else None, season=season)

    @app.route("/s/<slot>/report")
    def report_page(slot):
        season = request.args.get("season", type=int)
        return page("report.html", slot, lambda con: report.view(con, season) if projects.is_on(con) else None)

    @app.post("/s/<slot>/engine/deal")
    def supplier_deal_saved(slot):
        save, _ = open_save(slot)
        with save.read() as con:
            season, coming = projects._season(con), contracts.coming(con)
        if request.form.get("leave"):
            return change_engine(slot, projects.LEAVE, "Engine supply deal", season=season)
        years = request.form.get("years", "")
        if years not in {str(y) for y in contracts.YEARS}:
            abort(400)
        return change_engine(slot, projects.DEAL, "Engine supply deal", years=int(years), season=coming)

    @app.post("/s/<slot>/engine/name")
    def programme_name(slot):
        return change_engine(slot, projects.NAME, "Your engine", name=request.form.get("name", "").strip())

    @app.post("/s/<slot>/engine/prices")
    def programme_prices(slot):
        if request.form.get("token") != form_token:
            abort(403)
        try:
            new = programme.check_prices(prices_sent())
        except ValueError as e:
            return not_saved(slot, e)
        keep_for_new_careers(new)  # so the next new career starts with them too
        return change_engine(slot, projects.PRICES, "Engine prices", values=new)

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
            data = career.career_history(con, season, kept)
            extras = stats.season_extras(con, data["chosen"]["season"], shelf) if data["chosen"] and data["chosen"]["complete"] else None
            return {**data, "extras": extras, "saved_from": shelf.start() if shelf else None}
        return page("history.html", slot, view)

    def chosen_season():
        """(season, whether it's every season) from the address."""
        return request.args.get("season", type=int), request.args.get("season") == "all"

    @app.route("/s/<slot>/teammates")
    def teammates_page(slot):
        a, b = request.args.get("a", type=int), request.args.get("b", type=int)
        season, everything = chosen_season()
        return page("teammates.html", slot, lambda con: stats.compare(con, a, b, season, everything, archive.shelf(slot) if archive else None, rating_rules()))

    rules_file = archive.path.with_name("rating-weights.json") if archive else None

    def rating_rules():
        """How much each part of the driver rating counts: the user's own choice if they made one."""
        try:
            chosen = json.loads(rules_file.read_text(encoding="utf-8")) if rules_file else {}
            return {"weights": {k: float(chosen["weights"][k]) for k in rating.PARTS}, "mate_share": float(chosen["mate_share"])}
        except (OSError, ValueError, KeyError, TypeError):
            return {"weights": dict(rating.WEIGHTS), "mate_share": rating.MATE_SHARE}

    @app.route("/s/<slot>/ratings", methods=["GET", "POST"])
    def ratings_page(slot):
        if request.method == "POST":
            if rules_file and request.form.get("reset"):
                rules_file.unlink(missing_ok=True)
            elif rules_file:
                percent = lambda key, usual: max(0, min(100, request.form.get(key, usual, type=int)))
                rules = {"weights": {k: percent(k, rating.WEIGHTS[k]) for k in rating.PARTS}, "mate_share": percent("mate_share", rating.MATE_SHARE)}
                if sum(rules["weights"].values()):
                    rules_file.write_text(json.dumps(rules), encoding="utf-8")
            return redirect(url_for("ratings_page", slot=slot, season=request.form.get("season") or None))
        season, everything = chosen_season()
        rules = rating_rules()
        return page("ratings.html", slot, lambda con: stats.driver_ratings(
            con, season, everything, request.args.get("driver", type=int), archive.shelf(slot) if archive else None, rules),
            parts=rating.PARTS, rules=rules, own_rules=bool(rules_file and rules_file.exists()), can_keep=rules_file is not None)

    @app.route("/s/<slot>/analysis")
    def analysis_page(slot):
        season, everything = chosen_season()
        return page("analysis.html", slot, lambda con: stats.analysis(con, season, everything, archive.shelf(slot) if archive else None))

    @app.route("/s/<slot>/records")
    def records_page(slot):
        by, teams = request.args.get("by", "wins"), request.args.get("who") == "teams"
        return page("records.html", slot, lambda con: stats.records(con, by, chosen_season()[0], teams, archive.shelf(slot) if archive else None), records=stats.RECORDS)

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
                contracts.follow(con, team_id, maker_id)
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
            save, info = open_save(slot)
            waiting = [c for c in choices.waiting(info["career"]) if c["kind"] in (projects.CARS, projects.BALLOT)]
            coming = preview(save, waiting)["car_rules"]
            return page("regulations.html", slot, queries.regulations, cars=coming, waiting=waiting)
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

    @app.post("/s/<slot>/regulations/cars")
    def car_rules_saved(slot):
        """Next season's car rules: one of the game's changes with its own numbers, no change, or whatever the teams vote for."""
        form = request.form
        try:
            season, picked, losses = int(form["season"]), form["group"], []
            group = None if picked == "vote" else int(picked)
            for field, raw in form.items():
                bits = field.split("_")
                if bits[0] == "loss" and bits[1] == picked:
                    losses.append([int(bits[2]), int(bits[3]), parse_number(raw, "What's lost", whole=False)])
        except (KeyError, IndexError):
            abort(400)
        except ValueError as e:
            return not_saved(slot, e, "regulations")
        return change_engine(slot, projects.CARS, "Car rules", "regulations", season=season, group=group, losses=losses)

    @app.post("/s/<slot>/regulations/vote")
    def car_vote_saved(slot):
        """The two changes the teams vote on next, or whatever the game comes up with."""
        form = request.form
        try:
            season, losses = int(form["season"]), []
            pair = None if form.get("leave") else [int(form["first"]), int(form["second"])]
            for field, raw in form.items():
                bits = field.split("_")
                if bits[0] == "loss" and pair and int(bits[1]) in pair:
                    losses.append([int(bits[1]), int(bits[2]), int(bits[3]), parse_number(raw, "What's lost", whole=False)])
        except (KeyError, IndexError):
            abort(400)
        except ValueError as e:
            return not_saved(slot, e, "regulations")
        return change_engine(slot, projects.BALLOT, "The teams' vote", "regulations", season=season, pair=pair, losses=losses)

    @app.post("/s/<slot>/preseason/secret")
    def secrecy_saved(slot):
        if request.form.get("token") != form_token:
            abort(403)
        _, info = open_save(slot)
        try:
            choices.set_secrecy(info["career"], request.form.get("mode", ""))
        except ValueError:
            abort(400)
        return redirect(url_for("preseason_page", slot=slot))

    @app.route("/s/<slot>/preseason", methods=["GET", "POST"])
    def preseason_page(slot):
        save, info = open_save(slot)
        if request.method == "GET":
            waiting, kept, season = choices.waiting(info["career"]), test_kept(slot, info["career"]), request.args.get("season", type=int)
            newest = slot == list_saves(save_dir, summaries)[0][0]["slot"]
            live = newest and choices.tests.going(info["career"])
            test = preview(save, waiting, also=lambda con: preseason.view(con, kept, season, choices.secrecy(info["career"]), live))["also"]
            return page("preseason.html", slot, lambda con: None, test=test, laps=test_laps(slot, save, test["result"]["season"]) if test["result"] else None,
                        newest=newest, problems=choices.problems(info["career"]))
        form = request.form
        try:
            with save.read() as con:
                season = projects._season(con)
                raw = []
                for i in range(preseason.DAYS):
                    who = [form.get(f"driver_{i}_{half}", "") for half in (0, 1)]
                    raw.append({"focus": form.get(f"focus_{i}"), "power": form.get(f"power_{i}", preseason.NORMAL), "drivers": [int(w) if w.isdigit() else None for w in who]})
                days = preseason.read_days(con, raw)
            sets = None if form.get("tyres") != "mine" else preseason.read_sets({c: int(form[f"sets_{c}"]) if form.get(f"sets_{c}", "").isdigit() else None for c in preseason.TYRES})
        except ValueError as e:
            return not_saved(slot, e, "preseason_page")
        return change_engine(slot, projects.TEST, f"{season} preseason test", "preseason_page", season=season, days=days, sets=sets)

    @app.route("/s/<slot>/calendar", methods=["GET", "POST"])
    def calendar_page(slot):
        """The order of the races, this season and next, and the weather."""
        if request.method == "GET":
            save, info = open_save(slot)
            waiting = [c for c in choices.waiting(info["career"]) if c["kind"] == projects.CALENDAR]
            coming = preview(save, waiting, schedule.view)
            return page("calendar.html", slot, lambda con: None, calendar=coming["also"], waiting=[c["season"] for c in waiting], problems=choices.problems(info["career"]))
        form = request.form
        try:
            season = int(form["season"])
            order = None if form.get("leave") else [int(t) for t in form["order"].split(",")]
            sprints = [int(t) for t in form.getlist("sprint")]
            weather = []
            for field, raw in form.items():
                bits = field.split("_")
                if bits[0] == "sky":
                    weather.append([int(bits[1]), int(bits[2]), int(raw), form[f"degrees_{bits[1]}_{bits[2]}"]])
        except (KeyError, IndexError, ValueError):
            abort(400)
        try:
            weather = [[t, i, kind, int(parse_number(raw, "The temperature"))] for t, i, kind, raw in weather]
        except ValueError as e:
            return not_saved(slot, e, "calendar_page")
        return change_engine(slot, projects.CALENDAR, f"{season} calendar", "calendar_page", season=season, order=order, sprints=sprints, weather=weather)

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
