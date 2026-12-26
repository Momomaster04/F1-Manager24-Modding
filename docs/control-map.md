# Control map: what the save lets us change

Every value in an F1 Manager 24 career save that affects a team's money or a car's performance, grouped the way the control panel will show it. Table details are in [db-map.md](db-map.md).

Safety levels:
- 🟢 **Rules and settings tables.** The game only reads them, so they're safe to change.
- 🟡 **Live career data.** Safe, but always tested on a test save first.
- 🔴 **Risky.** Adds or removes rows the game may not expect.

## Money

| Control | Table | Safety |
|---|---|---|
| Total prize pot per season | `Seasons.PrizePool` | 🟢 |
| Prize split by finishing position | `Regulations_NonTechnical_PrizeShare` | 🟢 |
| Entry fees (base fee and per point) | `Seasons` | 🟢 |
| Board payments per target position | `Board_Payments` | 🟢 |
| Cost cap | `Regulations_Enum_Changes` (SpendingCap) | 🟢 |
| Team bank balances | `Finance_TeamBalance` | 🟡 |
| Engine supply prices (upfront and monthly) | `Parts_Enum_EngineManufacturers` | 🟢 |
| Part design and build costs | `Parts_Enum_Type` | 🟢 |
| Facility construction, upgrade and upkeep costs, and facility income | `Buildings`, `Buildings_Effects` | 🟢 |
| Staff base salaries, and engineer and scout sub-team costs | `Staff_Enum_StaffType`, `SubTeam_Enum_Types` | 🟢 |
| Sponsor deals | `Sponsorship_*` | 🟡 |
| Staff contracts (salary and bonuses) | `Staff_Contracts` | 🟡 |

## Car performance

| Control | Table | Safety |
|---|---|---|
| Engine, ERS and gearbox stats | `Parts_Designs_StatValues` | 🟡 |
| Aero and chassis part stats | `Parts_Designs_StatValues` (all part types) | 🟡 |
| Team expertise per part and stat | `Parts_TeamExpertise` | 🟡 |
| Part reliability: wear, faults and damage effects | `Parts_Items`, `Parts_Items_Faults`, `Parts_DamageEffects` | 🟡 |
| Development speed and cost presets | `Parts_Enum_DevSpeeds` | 🟢 |
| Engineer speed bonuses | `Parts_EngineerData` | 🟢 |
| Facility levels, condition and effects | `Buildings_HQ`, `Buildings`, `Buildings_Effects` | 🟡 |
| Staff skill stats | `Staff_PerformanceStats` | 🟡 |
| Pit crew stats | `Staff_PitCrew_PerformanceStats` | 🟡 |
| AI race pace and AI development speed | `Difficulty_RaceSim`, `Difficulty_TeamManagement` | 🟢 |
| Driver stats (off by default) | `Staff_PerformanceStats` | 🟡 |

## Regulations

| Control | Table | Safety |
|---|---|---|
| Wind tunnel and CFD hours by position, and which allowance table applies | `Regulations_NonTechnical_PartResources`, `Regulations_Enum_Changes` | 🟢 |
| What each technical rule does to the cars | `Regulations_Technical_*Reductions` | 🟢 |
| Which proposals pass or fail | `Regulations_Proposals`, `Regulations_Proposals_ChangeGroups` | 🟡 |
| Points system, bonus points and double-points finale | `Regulations_NonTechnical_PointSchemes`, `Regulations_Enum_Changes` | 🟢 |
| Engine, ERS and gearbox limits, and grid penalties for exceeding them | `Regulations_Enum_Changes`, `Races_Enum_PenaltyType` | 🟢 |
| Engine supplier deals | `Parts_TeamHistory`, `Parts_EnginePurchase_MonthlyPayments` | 🟡 |
| Calendar | `Races` | 🔴 |

## Harder goals

- **New engine manufacturers.** The game ships with 4 supplier slots in `Parts_Enum_EngineManufacturers`. A 5th needs a new row plus its own engine, ERS and gearbox designs, and whether the game accepts it is untested. If it doesn't, the fallback is to rebrand an existing slot.
- **Engine info in game.** The game's menus are web pages (HTML, CSS and JavaScript), and UI mods replace those files, so a page of our own can be added. `f1mod/ingame` does this: it adds an Engines page to a menu script from an installed UI mod, and the page asks the panel for its numbers. The page can also send choices back. The game holds its save in memory, so the panel keeps them in `work/engine-choices.json` and applies them once the game is closed.
- **Manufacturers entering and leaving, and works versus customer bonuses.** These build on the two points above.
- **The player's own engine programme.** This uses everything above.

## Third-party leftovers

The f1dbeditor.com tool adds `Custom_*` tables (engine lists, season mods, config). The game ignores them, and they can be removed.
