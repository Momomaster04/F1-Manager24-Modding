"""The panel's look: colours that follow the player's team, and stay readable whatever they are."""
from __future__ import annotations

RED, CARD, WHITE, DARK = "#E10600", "#15171E", "#FFFFFF", "#0B0C10"
READABLE = 4.5  # contrast of small text and thin lines, as in WCAG
ON_COLOUR = 3.2  # white is kept on a team's colour down to this: it's only used for big, bold text

# (name, first page, every page in it). The first page is where the tab goes
TABS = (
    ("Home", (("save_home", "Home"),)),
    ("Season", (("results_page", "Results"), ("calendar_page", "Calendar"), ("preseason_page", "Preseason"), ("teammates_page", "Teammates"), ("ratings_page", "Driver ratings"), ("analysis_page", "Analysis"),
                ("records_page", "Records"), ("history_page", "History"), ("report_page", "Engine report"))),
    ("Teams", (("teams_page", "Teams"), ("people_page", "People"), ("rnd_page", "R&D"))),
    ("Engines", (("engines", "Engines"), ("development_page", "Development"), ("programme_page", "Your engine"), ("suppliers", "Suppliers"))),
    ("Rules", (("regulations", "Regulations"), ("money", "Money"))),
    ("Changes", (("changes_page", "Changes"),)),
)
# Pages reached from another page, and the tab they belong to
INSIDE = {
    **dict.fromkeys(("person_page", "contract_page", "swap_page", "sign_page"), "people_page"),
    **dict.fromkeys(("facilities_page", "pit_crews_page", "board_page", "sponsors_page", "cars_page", "car_page", "balance_page"), "teams_page"),
}


def _rgb(colour: str) -> list[int]:
    return [int(colour[i:i + 2], 16) for i in (1, 3, 5)]


def _mix(a: str, b: str, share: float) -> str:
    """`a` with this share of `b` in it."""
    return "#" + "".join(f"{round(x + (y - x) * share):02X}" for x, y in zip(_rgb(a), _rgb(b)))


def contrast(a: str, b: str) -> float:
    def light(colour: str) -> float:
        r, g, b = (c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in (v / 255 for v in _rgb(colour)))
        return 0.2126 * r + 0.7152 * g + 0.0722 * b
    high, low = sorted((light(a), light(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def shades(colour: str | None) -> str:
    """A team's colour as CSS variables: itself, text that goes on it, a version for thin lines on a dark card, and a dark one."""
    colour = colour or RED
    bright = next(c for c in (_mix(colour, WHITE, i / 20) for i in range(21)) if contrast(c, CARD) >= READABLE)
    on = WHITE if contrast(WHITE, colour) >= ON_COLOUR else DARK
    return f"--team: {colour}; --on-team: {on}; --bright: {bright}; --deep: {_mix(colour, CARD, 0.7)}"


def tabs(endpoint: str, back: str | None) -> tuple[str | None, str]:
    """(open tab, open page in it). The page after saving belongs to the one it came from."""
    here = back if endpoint == "saved" and back else endpoint
    here = INSIDE.get(here, here)
    return next((name for name, pages in TABS if here in [p for p, _ in pages]), None), here
