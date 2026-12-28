"""Keeps the preseason test the player is running: its clock, the orders so far, and the result until it's in the save.

The clock only moves while somebody is looking. Each time a screen asks how things stand, the test is moved on by the
time since it last asked, so leaving the page is the same as pausing.

Only what the test started with and the orders are written down. After a restart the test is worked out again from those
and ends up exactly where it was.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Callable

from .. import preseason

SPEEDS = (1, 20, 60, 240)  # seconds of testing for every real second
USUAL, LONGEST_WAIT, WRITE_EVERY = 60, 3.0, 5.0


class LiveTests:
    def __init__(self, path: Path, now: Callable[[], float] = time.monotonic):
        self.path, self.lock, self.now = path, threading.RLock(), now
        self.looked: dict[str, int] = {}  # which version of each career's save was last checked against its test
        self._tests: dict[str, preseason.Test] = {}
        self._clocks: dict[str, dict] = {}

    # ---- the file ----

    def _load(self) -> dict:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            return {}

    def _write(self, career: str, entry: dict | None) -> None:
        data = self._load()
        if entry is None:
            data.pop(career, None)
        else:
            data[career] = entry
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
        os.replace(tmp, self.path)

    def _note(self, career: str) -> None:
        test, clock = self._tests[career], self._clocks[career]
        self._write(career, {"season": test.start["season"], "version": preseason.VERSION, "start": test.start, "orders": test.orders,
                             "day": test.number, "at": test.at, "closed": test.closed, "speed": clock["speed"], "halt": clock["halt"]})
        clock["written"] = self.now()

    # ---- what there is ----

    def entry(self, career: str) -> dict | None:
        """The test of a career, going on or finished. One worked out by an older version of the tool doesn't count."""
        with self.lock:
            found = self._load().get(career)
            return found if found and found.get("version") == preseason.VERSION and ("result" in found or "start" in found) else None

    def result(self, career: str) -> dict | None:
        """A finished test that isn't in the save yet."""
        return (self.entry(career) or {}).get("result")

    def going(self, career: str) -> bool:
        entry = self.entry(career)
        return bool(entry and "start" in entry)

    def keep(self, career: str, result: dict) -> None:
        with self.lock:
            self._write(career, {"season": result["season"], "version": preseason.VERSION, "result": result})
            self._tests.pop(career, None)
            self._clocks.pop(career, None)

    def forget(self, career: str) -> None:
        with self.lock:
            self._tests.pop(career, None)
            self._clocks.pop(career, None)
            if career in self._load():
                self._write(career, None)

    # ---- running it ----

    def start(self, career: str, start: dict) -> None:
        with self.lock:
            self._tests[career] = preseason.Test(start)
            self._clocks[career] = {"playing": False, "speed": USUAL, "halt": True, "last": self.now(), "written": 0.0}
            self._note(career)

    def _test(self, career: str) -> preseason.Test | None:
        if career not in self._tests:
            entry = self.entry(career)
            if not entry or "start" not in entry:
                return None
            self._tests[career] = preseason.Test.again(entry["start"], entry["orders"], entry["day"], entry["at"], entry["closed"])
            self._clocks[career] = {"playing": False, "speed": entry["speed"], "halt": entry["halt"], "last": self.now(), "written": self.now()}
        return self._tests[career]

    def _tick(self, career: str, test: preseason.Test) -> None:
        clock, now = self._clocks[career], self.now()
        passed, clock["last"] = min(now - clock["last"], LONGEST_WAIT), now
        if not clock["playing"] or test.closed:
            return
        if test.advance(min(2 * preseason.HALF, test.at + max(0.0, passed) * clock["speed"]), clock["halt"] and test.hands_on):
            clock["playing"] = False
        if test.at >= 2 * preseason.HALF:
            test.close_day()
            clock["playing"] = False
        if not clock["playing"] or now - clock["written"] > WRITE_EVERY:
            self._note(career)

    def look(self, career: str) -> dict | None:
        """How the test stands now, moved on to this moment. None if there isn't one going on."""
        with self.lock:
            test = self._test(career)
            if not test:
                return None
            self._tick(career, test)
            clock = self._clocks[career]
            named = lambda options: [{"key": k, "name": v[0]} for k, v in options.items()]
            return {**test.look(), "playing": clock["playing"], "speed": clock["speed"], "halt": clock["halt"], "speeds": SPEEDS, "lengths": (3, 5, 10, 15, 20, 25),  # for a page in the game from before the fuel could be set
                    "fuel": {"most": preseason.MOST_LAPS, "spare": preseason.SPARE, "kg": preseason.FUEL_KG},
                    "power": named(preseason.POWER), "push": named(preseason.PUSH), "focus": named(preseason.FOCUS)}

    def do(self, career: str, raw: dict) -> None:
        """Something the player pressed. Raises ValueError, with the reason, if it can't be done."""
        with self.lock:
            test = self._test(career)
            if not test:
                raise ValueError("there's no test going on")
            self._tick(career, test)
            clock, what = self._clocks[career], raw.get("do")
            if what in ("play", "pause"):
                clock["playing"] = what == "play" and not test.closed
            elif what == "speed":
                if type(raw.get("speed")) is not int or raw["speed"] not in SPEEDS:
                    raise ValueError("that isn't a speed you can pick")
                clock["speed"] = raw["speed"]
            elif what == "halt":
                clock["halt"] = raw.get("on") is True
            elif what == "day":  # the team runs the rest of today
                test.order({"do": "rest"})
                test.close_day()
                clock["playing"] = False
            elif what == "next":
                if not test.closed or test.over:
                    raise ValueError("there's no next day to go to yet")
                test.next_day()
                clock["playing"] = False
            elif what == "results":
                if not test.over:
                    raise ValueError("the test isn't over yet")
                return self.keep(career, test.result())
            elif what == "all":  # the team runs everything that's left
                return self.finish(career)
            else:
                test.order(raw)
                if what == "send":
                    clock["playing"] = True
            self._note(career)

    def finish(self, career: str) -> None:
        with self.lock:
            test = self._test(career)
            if test:
                self.keep(career, test.finish().result())
