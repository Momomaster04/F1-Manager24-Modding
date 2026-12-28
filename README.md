# F1 Manager 24 â€“ Engine Development Mod

A Python tool that adds a living engine system to F1 Manager 24 career mode. Engines develop over time, regulation changes reshuffle the pecking order, and manufacturers come and go.

The game can't run new logic, so the tool works on the save file between sessions. You save in game, the tool edits the save's database, and you reload.

## Status

**Working and tested in game:**
- Unpacking a `.sav` into its SQLite databases
- Repacking them into a save the game loads. A round trip with no edits gives a byte-identical file.
- Editing engine stats. Raising Renault's power rating from 80 to 90 showed up as 90 in game.
- A map of the save's engine and supplier tables: [docs/db-map.md](docs/db-map.md)
- A safe pipeline: automatic backups, a refusal to write while the game runs, and a table-by-table change report for every edit
- A local control panel in the browser showing engines, regulations and money for any career save, styled like F1's TV graphics in your team's colour. Each save has a home page with the standings, the next race and its weather, and your engine
- Engine supplier changes from the panel with one-click save. The supplier record, the engine payments and the car's engine, ERS and gearbox stats change together, so they never disagree. The game closed check, a backup and a change report are automatic.

- The real 2026 engine makers in every new career that starts in 2024: Red Bull make their own engine with Ford, Honda move to Aston Martin and Audi arrive with Sauber. Honda and Audi start a year later than the rest, so they usually begin behind, but they run their own projects under the same rules and can catch up
- Deleting saves from the panel: a deleted save goes to a bin (`work/deleted-saves`) and can be restored with one click
- Next season's car rules: overrule the teams' vote with any of the game's 28 technical changes or none at all, and set how much of its knowledge every team loses, part by part. Or choose the two changes the teams vote on and let them decide. On the panel and in the game. Parts already being designed for next season are worked out again to match
- Set the race calendar: the order of the races, which are sprint weekends, the weather for practice, qualifying and the race, and a plan for next season
- A preseason test you run live, in the panel or inside the game: three days of eight hours with one car per team, 35 tyre sets each, red flags and breakdowns. The other teams plan each day from how the last one went, and no driver does more than a day and a half. Pick your tyre sets, who drives each half day, what each day is for and how hard the engine runs, watch it back on a live timing screen, and what your team learned goes into the save
- Your car waits for your orders: who drives, which tyres (each set shows how much life it has left), how much fuel, what to work on, engine power and how hard to push. Call it in or change its settings while it's out, pause, or play at up to 240 times real speed. Or let the team run it.
- The other teams' cars can stay secret until race 1 is over, or all season. The game's Car Analysis screen and the panel's Cars and R&D pages hide them, and all there is to go on is how they looked at the test, where a team can run low power.
- Money and regulation editing from the panel, within the game's own limits: prize money, board payments, cost cap, wind tunnel and CFD hours, points and more

**Built, still being tested in game:**
- Engine stat editing from the panel. A change reaches the works team and every customer team.
- A development model: traits for each manufacturer (R&D strength, budget, consistency, risk-taking), gains with some luck, and diminishing returns so the field converges. Works teams get upgrades first, and a risky big jump can cost reliability.
- Manual regulation eras, for careers with engine projects turned off: new regs reshuffle the order, development years bring steady gains, freezes allow reliability fixes only, and a catch-up allowance helps manufacturers far behind
- An Engines page inside the game itself, opened from the game's own bottom bar: every manufacturer's engine side by side, with live numbers from the panel
- Engine projects, run from that page: develop this season's engine, next season's, or an all-new one for a coming overhaul, choosing how hard to push. Test bench hours follow the real 2026 rules: a huge allowance, unlimited designs and a lower cost cap for the two years before an overhaul, then few hours, few upgrades and a higher cap. An engine cost cap limits every manufacturer, engines further behind get more upgrades (like the real ADUO rules), and rivals run their own projects, picking what should improve their engine most but not always getting it right. Choices wait until the game is closed, then go into the newest save with a backup and an undo
- Your own engine: any team without one can start an engine programme, alone or with Porsche, BMW, Bentley or Lamborghini. It can only race when the next overhaul comes, so a late start leaves less time to develop it. You pay for the factory race by race, run the projects yourself and can change every price from the panel
- Two cards on the game's own engine supplier screen, when you create a team: create your own engine, or build it with a partner. They work as one choice with the game's own suppliers, picking your own engine asks who to race with until it's ready, and the new career starts with whatever was picked. Names and prices come from the panel, so changing one there changes it in the game's menus within seconds, even while the game is open; the save itself is only changed once the game is closed
- Engine supply deals for 2, 3, 4 or 5 seasons, picked on the same screen or on the panel. The game asks for a supplier every winter, so a deal holds in two ways: the other suppliers can't be clicked, and if the save still ends up with another one, the right one is put back. Leaving early costs money. The other teams have deals too, so they stop swapping every year
- Choices for your own engine once it's racing, on the game's Engines page or the panel: bring in, change or drop a partner, or go back to buying engines. An engine you stop using is kept on hold and can come back later, but it loses ground every season it's away. Changes only happen between seasons.
- Selling your engine: other teams sign for 2 to 5 seasons and pay for every race, but only if your engine is better than the one they have. A team with a deal can be bought out of it
- Engine makers that come and go: when an overhaul after 2026 is announced, a carmaker may take over the maker that keeps ending up last, or start a new engine with a customer team. As the FIA you allow or block each one
- A season report, on the panel and in the game: where every engine started and ended, what it gained, failures, money spent, points and wins, and who supplies whom next season. Old seasons are kept
- Giving up on an engine you're building sells the factory: half of what you paid in the first year, a quarter after that
- Engine makers have a heritage rating from their real racing record (Formula 1, Le Mans and other racing), because an engine isn't built in the team's factory. It counts towards every project
- Facilities, staff and expertise count for engines: the works team's design centre, factory, test centre and technical chief decide how much a project gains and how often it fails, and give every maker a head start on a new engine. Research can go in the wrong direction, and it takes testing to notice
- Expertise carries over the winter: the more a maker knows about a stat, the better next season's engine starts, and less so the closer the stat already is to the best possible. There's none while engines are frozen
- Engines shape the car, which the game alone doesn't do: power reaches top speed through drag reduction, scaled to real power gaps, and an engine that runs hot costs cooling and drag on the body and sidepods. It can all be taken off again exactly
- An engine rules calendar: frozen in 2024 and 2025, an ERS overhaul in 2026, then no change, minor changes or a freeze each year, chosen by the end of April. Overhauls need four years between them and two years' notice, and each one has a focus. Reliability changes most in every overhaul, then the focus. In 2026 that's power and the ERS, with fuel efficiency last

**Read-only views:**
- Season results for every career season: standings, a season grid, and every practice, qualifying, sprint and race session
- A permanent record: the game deletes old results and car designs, so the panel keeps its own copy of each career's results, R&D and engine changes in `work/results.sqlite` without touching the saves. That file is backed up daily and restored by itself if it goes missing or gets damaged (`--results-backup-dir` puts the backups on another drive)
- Career history: past champions, final standings with each team's engine, and all-time driver and team records
- R&D charts: every team's car and part development through the season as an overall score, a single stat or a gap to the leader, plus upgrade lists and every engine change
- People: every driver's and staff member's skills and contracts, sortable, with a side-by-side driver comparison and a list of contracts about to end. Ratings and contracts can be edited, two drivers can swap seats, and a driver can be signed for next season
- Teams: every F1 team's buildings, with their level, condition and running cost, plus pit crew skills, board targets and confidence, all editable, and team ratings and sponsor income to view
- Cars: every team's fitted parts side by side, with a score for each part and every stat behind it, all editable
- Teammates: any two drivers side by side over a season or the whole career, with head to heads, average pace, places and qualifying gaps, and graphs of form, points and the gaps to the winner and to pole
- Driver ratings: a mark out of 10 for every driver and every race with the car taken out of it, judged on how far the driver got above the baseline of the car (where an average driver would finish in it) and of the teammate (adjusted for how strong the teammate is), using lap times from qualifying and races, with the likely cause of every retirement and weights you can change
- Season analysis and records: poles, front rows, Q2 and Q3, wins, podiums and driver of the day for drivers and teams, every pair of teammates head to head, and records for all time or any season of the career with win rates and first and last wins
- Changes: a permanent list of every edit made in the panel, each with its own undo
- Balance tools: bring the whole grid closer together, or give a team a boost or a penalty, with a live preview
- Season comparison: what changed in each team's car, stats, engines and engine supplier from one season to the next

**Planned:**
- A file watcher that runs the tool automatically on each save

## How a save is built

```
[Unreal GVAS header]
u32 compressed size
u32 database sizes Ã—3
[zlib data: three SQLite databases back to back]
```

Database 1 is the live career; 2 and 3 are older snapshots. Engine stats live in `Parts_Designs_StatValues`. Each manufacturer has a master design, and customer teams carry copies of it. The full breakdown is in [docs/db-map.md](docs/db-map.md).

## Usage

Requires Python 3.10+. The command-line tools use only the standard library; the control panel needs Flask (`pip install -r requirements.txt`). **Always work on a copy of your save.** Saves live in `%LOCALAPPDATA%\F1Manager24\Saved\SaveGames\`.

```bash
# Split a save into save_db1.sqlite, save_db2.sqlite and save_db3.sqlite
python tools/unpack.py work/save.sav work

# Set a stat: design 10 (Renault engine), stat 10 (Power), rating 90, score 500
python tools/set_stat.py work/save_db1.sqlite 10 10 90 500

# Build a new save from the databases (never overwrites an existing file)
python tools/repack.py work/save.sav work/save_db1.sqlite work/save_db2.sqlite work/save_db3.sqlite work/save_edited.sav

# See exactly what changed between two saves
python tools/diff.py work/save.sav work/save_edited.sav

# Put a save into a game slot: refuses while the game runs, and backs up the save folder first
python tools/install.py work/save_edited.sav save12 work/backups
```

### Control panel

```bash
python -m f1mod.panel --label save12="Test save"
```

Then open http://127.0.0.1:5000. It lists the career saves in your save folder and shows each one's results, history, R&D, engines, engine development, suppliers, regulations and money. It only runs on your own machine.

Pages that change a save have a **Save** button. Saving refuses while the game is running, keeps a copy of the save first (in `work/backups`, or `--backup-dir`), checks the edited database, writes it back into the same slot and shows exactly what changed. Then you load that save in game. Use `--save-dir` to point the panel at another folder.

### Engines page inside the game

```bash
python -m f1mod.ingame install   # or: remove
```

The game's menus are web pages, so this adds one of our own as a small mod file. It needs the panel running for its numbers, and a UI mod that includes the driver ratings script (the mentality mod's UI file does), because it builds on that script. None of the game's files are kept in this repository. Close the game first.

### Package

The tools are thin wrappers around the `f1mod` package, which handles the save format, edits, change reports and safety checks.

Run the tests (they use a small fake save, so no game files are needed):

```bash
python -m unittest discover tests
```

Turn off Steam Cloud for the game while testing edited saves.

Everything in a save that affects money or performance, and how safe it is to change: [docs/control-map.md](docs/control-map.md).

## Disclaimer

A fan project, not affiliated with Frontier Developments, Formula 1 or any team. Back up your saves before using it.
