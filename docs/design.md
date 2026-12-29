# Economy Autopilot: feasibility and design

Status: version 0.2.0 built (2026-12-29; 0.1.0 on 2026-12-21); see the README for what it does and
what to check in game. This file keeps the feasibility findings. Target game
version: Victoria 3 1.15.x. Written 2026-12-20.

## Goal

The player sets the direction and the mod runs the factory floor:

1. **Smart upgrades.** When a better production method is unlocked, switch a
   state's building to it only where its inputs are actually available, and
   switch back if they run short. State by state, so nobody picks "10% of
   buildings" by hand.
2. **Auto-build.** Start new buildings where a good is short and the building
   would pay, instead of the player seeding one building per state so that the
   game's auto-expand (自动扩建) has something to grow.
3. **Settings.** A few switches: which parts run, which building groups it
   manages, how much construction it may use, and who pays.

It is a standalone mod. It has nothing country-specific in it, so it works for
any country and runs beside other mods (for example tianminghegui).

## What the 1.15 script supports

Confidence: **high** means the mechanism is in the 1.15.3 engine docs
(`script_docs`) and a released 1.15.3 mod uses it; **medium** means documented
but not yet seen working for the player; **low** means inferred.

### Production methods

| Need | Mechanism | Confidence |
|---|---|---|
| Switch one state's building | `activate_production_method = { building_type = building_food_industry production_method = pm_sweeteners }` in state scope | high |
| Switch every state at once | the same effect in country scope | high |
| Can this state run it (tech, laws)? | `can_activate_production_method = { building_type = X production_method = Y }` (state) | high |
| Which method runs now | `is_production_method_active = { ... }` (state), `has_active_production_method = pm_x` (building) | high |
| React to a switch | on_action `on_production_method_changed` | medium |
| React to a new technology | on_action `on_acquired_technology` | high |

The unit of control is the state: a state holds at most one building of a
type, and the method belongs to that building. Choosing which states switch is
exactly the "percentage" the player sets by hand today.

### Reading shortages, prices and building health

| Need | Mechanism | Confidence |
|---|---|---|
| Good short in a state | `sg:sugar = { state_goods_has_local_goods_shortage = yes }`, `state_goods_delta`, `state_goods_pricier` / `state_goods_cheaper` | high |
| Good short in the market | `market = { mg:sugar = { market_goods_shortage_ratio > 0.1 } }`, `market_goods_pricier`, `market_goods_delta` | high |
| Building missing any input | `building_has_goods_shortage = yes` (building scope) | high |
| Building health | `occupancy`, `weekly_profit`, `earnings`, `cash_reserves_ratio`, `has_employee_slots_filled` | high |
| Iterate | `every_scope_state`, `every_scope_building` with `limit = { is_building_type = X }` | high |

### Construction

| Need | Mechanism | Confidence |
|---|---|---|
| Queue a level, government pays | `start_building_construction = building_x` (state scope). Uses the country's construction points; queued, not instant | high |
| Queue a level, investment pool pays | `start_privately_funded_building_construction = building_x` (state scope). Investors own the result | high |
| Can this state take one more level? | `can_construct_building = building_x` (state), `can_queue_building_levels >= 1` (building) | high |
| Has the owner the building's technology? | `owner = { has_technology_researched = tech_x }`, for each of the building's `unlocking_technologies`. `can_construct_building` doesn't check technology: a Workshop player saw a synthetics plant queued six months into an 1836 game, so every build check asks for it and the lint enforces it | high |
| How full is the queue | `construction_queue_num_queued_levels`, `..._government_levels`, `..._private_levels`, `construction_queue_government_duration` (weeks) | high |
| Is construction being wasted | `has_wasted_construction` | high |
| Instant building (cheat-like) | `create_building = { building = X level = N activate_production_methods = { ... } }` | high, not used |

### Player only, timing

| Need | Mechanism | Confidence |
|---|---|---|
| Run only for humans | `is_player = yes` in the country pulse | high |
| Monthly pass | `on_monthly_pulse_country` | high |
| Settings at game start | a game rule (`common/game_rules`) | high |
| Settings in game | decisions, or buttons on a journal entry | high |

### What needs workarounds

- **Keys must be written literally.** `start_building_construction` and
  `activate_production_method` take a literal building or method key, not a
  variable. So the per-building logic is generated: one branch per building
  type, from a table of the game's buildings and methods
  (`tools/gen_tables.py`).
- **A method's inputs can't be read from script.** The generator reads them
  from `common/production_methods` and writes them into the generated
  triggers ("does pm_sweeteners need sugar? check `sg:sugar`").
- **Profit of a method you aren't running can't be read.** Two ways round it:
  a price-based estimate from the table (inputs at state prices against outputs
  at state prices), and a trial: switch, watch `weekly_profit` / `occupancy`
  for two months, switch back if it got worse.
- **Buildings can't hold variables.** Anything the mod remembers ("switched by
  us on this date", "trial running") lives in state variables keyed by
  building type.
- **Auto-expand.** No effect turns the auto-expand switch on in 1.15.3. The mod
  queues levels itself instead. Optional: `INJECT:` into a building's
  `should_auto_expand` (building scope) to make vanilla auto-expand stop on
  input shortages for the player's buildings. That touches vanilla building
  definitions, so it is off by default.

### What can't be done

- **Cancel a queued level.** No effect removes a construction from the queue;
  only the player's own clicks do. The build side must be conservative and
  capped.
- **Read the AI's own method choice for the player.** The player's buildings
  don't get the AI's method management, and script can't call it.

## Design sketch

All logic runs for player countries only, once a month, spread over the month
(a random delay per country) so it doesn't land on one day.

### 1. Smart upgrades

For each managed building type, for each state that has it:

1. Find the next method up in each method group the state can activate
   (`can_activate_production_method`).
2. Switch only if every *new* input of that method is available: not short in
   the state and not priced more than a set margin (default +35%) above base.
   Goods the old method already used don't count against it.
3. If the building is short of an input (`building_has_goods_shortage`) for two
   checks in a row on a method the mod chose, step back one method.
4. After any switch, leave that building alone for six months, so it can't flip
   back and forth.
5. Never touch a building whose method the player changed by hand (detected with
   `on_production_method_changed` when the mod didn't make the switch), unless
   the player turns that protection off.

New technology triggers a pass at once (`on_acquired_technology`).

### 2. Auto-build

1. Every month, list goods the player's market is short of
   (`market_goods_shortage_ratio`, or price above base by the margin) for two
   checks running.
2. For each such good, take the building types that make it (from the table),
   and the states where one more level can go (`can_construct_building`).
3. Rank states: an existing building that is profitable and well staffed first,
   then states with unemployment and peasants, then states with the resource.
4. Queue one level in the best state. At most N levels a month (default 3), and
   nothing while the queue is longer than the cap (default 26 weeks).
5. **Seed** (optional): one level in each state that has none of a managed type
   and can take one, so every state has something to grow.

Funding is a setting: government (`start_building_construction`, uses your
construction and treasury) or investment pool
(`start_privately_funded_building_construction`).

### 3. Settings

A journal entry "Economy Autopilot" with buttons (or decisions, if buttons
prove awkward):

- Smart upgrades on/off, Auto-build on/off, Seed on/off.
- Managed groups: factories, farms and plantations, mines and resources,
  infrastructure. Military and government buildings are never managed.
- Queue cap: 13 / 26 / 52 weeks. Levels per month: 1 / 3 / 5.
- Funding: government or investment pool.
- Protect methods I set by hand: on/off.

Defaults come from a game rule, so a new game starts the way the player likes.

## Files (as built in 0.1.0)

```
mod/economy_autopilot/                       the folder that goes in the game's mod folder
  .metadata/metadata.json
  thumbnail.png                              Steam Workshop and launcher picture (512x512)
  common/on_actions/ea_on_actions.txt        monthly pulse, tech hook
  common/scripted_effects/ea_effects.txt     the monthly pass
  common/scripted_triggers/ea_triggers.txt   settings, build limits
  common/scripted_effects/ea_generated_effects.txt    per-building branches (generated)
  common/scripted_triggers/ea_generated_triggers.txt  per-method input checks (generated)
  common/decisions/ea_settings_decisions.txt          settings (generated)
  localization/<language>/                            window text in 11 languages (generated)
tools/gen_tables.py                          reads the game's files, writes the tables
tools/gen_mod.py                             writes the generated files and docs/upgrade_rules.md
tools/lint_mod.py                            checks names and keys against data/
data/tables.json, data/script_names.json     generator output (committed)
data/translations/<language>.json            machine-assisted text for 9 languages
```

Changes from the sketch (the build is what [how_it_works.md](how_it_works.md)
describes):

- Settings are decisions setting country variables (the AI setting is a
  global variable), not a journal entry and game rule, because decisions are
  the simplest settings UI 1.15 is known to have. Defaults are fixed in script.
- The "seed" option is folded into auto-build, which starts a building in a
  state without one when no existing building can grow.
- The two-month profit trial is not in 0.1.0; upgrades use the base-price
  value instead.
- A method changed by hand is found by the group no longer running the method
  the mod last set, not by `on_production_method_changed`, and there is no
  switch to turn that protection off.
- Upgrades allow new inputs up to 35% above base. Stepping back happens when
  an input the mod's method added is short or over 40% above base on two
  checks in a row, and goes to the best lower method whose inputs are fine.
- Auto-build builds for goods in shortage or over 25% above base, those over
  50% first, without waiting for two checks.
- Speeds are 1, 3 or 6 levels a month (not 5). The queue limit counts only
  the queue being paid into, with a 60-level backstop on the government queue.
- Six building categories (factories; farms; mines and resources; railways,
  ports and power; construction sector; universities). Government
  administration is built by the bureaucracy top-up, and school funding was
  added.
- The monthly pass runs on each country's own monthly pulse; there is no extra
  random delay.

Prefix `ea_` on everything to avoid clashes with other mods.

## What's needed from the game install

This repo is public, so Paradox's own files (the game's `common` folders and
the `script_docs` logs) stay out of it. Instead the generator runs on the
computer that has the game and only its output is committed:

- `data/tables.json`: for each building, its method groups; for each method,
  its inputs, outputs, employment and unlocks; each good's base price.
- `data/script_names.json`: the effect, trigger, on_action and event target
  names the installed patch defines, so the mod's script can be checked
  against the exact patch.

The generator reads `game/common/buildings`, `building_groups`,
`production_methods`, `production_method_groups` and `goods`, and the logs
that the console command `script_docs` writes.

### Steps on Windows (once per game patch)

1. In Steam, right-click Victoria 3, Properties, and add `-debug_mode` to
   Launch Options.
2. Start the game with no mods, load or start any game, open the console with
   the `~` key (the key left of `1`) and type `script_docs`. Then quit.
3. In PowerShell, from the folder where you cloned this repo (Python 3.9 or
   newer, `py` launcher):

```powershell
cd $HOME\Economy_autopilot
git pull
$game = "C:\Program Files (x86)\Steam\steamapps\common\Victoria 3\game"
$docs = Join-Path ([Environment]::GetFolderPath('MyDocuments')) "Paradox Interactive\Victoria 3"
Test-Path "$game\common\buildings"
Get-ChildItem $docs -Recurse -Filter effects.log | Select-Object FullName
py tools\gen_tables.py --common "$game\common" --docs "$docs" --out data\tables.json
git add data
git commit -m "Tables from Victoria 3 1.15"
git push
```

If `Test-Path` prints `False`, the game is installed elsewhere: in Steam,
right-click Victoria 3, Manage, Browse local files, and set `$game` to the
`game` folder there. If `Get-ChildItem` prints nothing, `script_docs` didn't
run (check `-debug_mode`); the generator then warns that no logs were found.
`[Environment]::GetFolderPath('MyDocuments')` follows a Documents folder that
OneDrive has moved.

Remove `-debug_mode` from Launch Options afterwards for normal play.

## Evidence

- Victoria 3 1.15.3 `script_docs` output, as reproduced in the public mod
  Vic3TimelineExtended (`docs/engine/vic3_triggers_effects_reference.md`,
  `supported_game_version` 1.15.3). That mod switches methods with
  `activate_production_method`, queues government levels with
  `start_building_construction` (including from a player's button, "build in
  every state where missing"), and queued 3,060 private levels in one test with
  `start_privately_funded_building_construction`; a building at its resource
  cap was refused.
- vic3-tiger (the script linter) effect and trigger tables, last updated for
  1.12.2: same effect and trigger names.
- 1.15 changelog: no script changes to construction, methods or auto-expand;
  adds `has_building_levels_in_state_region`.
- Workshop auto-expand mods (Improved Auto-Expand, Competent Auto Expand):
  auto-expand only grows existing buildings, and its rule is the building's
  `should_auto_expand` trigger.

## Open questions, to settle in game

1. Does `start_building_construction` respect `can_build_government` and the
   player's laws, or must the mod check them itself?
2. How long does the game take to move workers after a method switch, and does
   the trial window (two months) see a fair result?
3. Cost of the monthly pass in a late game with 300+ states; measure before
   adding more checks.
