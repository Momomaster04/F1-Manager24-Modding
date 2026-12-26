"""Add our page to the game, or take it out: python -m f1mod.ingame install (or remove)"""
import argparse
import sys
from pathlib import Path

from . import find_game, install, recorded_start_page, remove

SCREENS = Path(__file__).resolve().parents[2] / "work" / "screens"  # where the panel keeps what the recorder sends


def main() -> None:
    parser = argparse.ArgumentParser(description="F1Mod's page inside the game")
    parser.add_argument("action", choices=["install", "remove"])
    parser.add_argument("--game-dir", type=Path, help="the game's folder (found through Steam if not given)")
    parser.add_argument("--record", action="store_true", help="also note how the game's engine choice screens are built")
    args = parser.parse_args()
    try:
        game = args.game_dir or find_game()
        if args.action == "install":
            start_page = recorded_start_page(SCREENS)
            target, source = install(game, record=args.record, start_page=start_page)
            print(f"Installed {target}\n  built on {source.name}")
            print("  also on the start menu" if start_page else "  not on the start menu, so no engine cards when you create a team: install with --record, load a career once, then install again")
        else:
            print("Removed." if remove(game) else "It wasn't installed.")
    except (OSError, RuntimeError) as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()
