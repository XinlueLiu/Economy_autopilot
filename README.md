# Economy Autopilot

A Victoria 3 mod (game 1.15) that runs the economy for you, so you can spend
your time on diplomacy and war:

- **Smart upgrades:** moves each state's buildings to better production
  methods once technology unlocks them, but only where the new inputs are
  available (for example sugar for sweeteners), a couple of states per
  building type each month, and steps back if an input runs short.
- **Auto-build:** each month queues new building levels for goods your market
  is short of. It grows a staffed, profitable building first, and otherwise
  starts one in a state that has none, so you don't have to seed one building
  per state and turn on auto-expand.
- **Bureaucracy top-up:** while your bureaucracy is short, adds government
  administration levels in the most populous states first, more per month
  the bigger the shortfall (2 a month when slightly short, up to 40 when
  thousands short), until it is back above zero with a small buffer.
- **School funding:** once you have passed an education law, raises your
  schools' investment one level every six months while bureaucracy is above
  100 and money is fine, and takes its own levels back if bureaucracy runs short.
  It never changes laws.
- **Settings:** one decision opens a window to turn each part on or off and
  choose which kinds of building it manages, how fast it builds and who pays.

It runs for player countries only, unless you turn on the AI setting. It has
nothing country-specific, so it works for any country and beside other mods.

Localized in English and Simplified Chinese, plus machine-assisted Japanese,
Korean, Russian, German, French, Spanish, Brazilian Portuguese, Polish and
Turkish (corrections welcome).

Version 0.1.0, first playable version. Some behaviour depends on game rules
that can only be confirmed in game; see [What to check in game](#what-to-check-in-game).

## Install on Windows

1. Get the repo (once), in PowerShell:

   ```powershell
   cd $HOME
   git clone https://github.com/XinlueLiu/Economy_autopilot.git
   ```

   Later, to update: `cd $HOME\Economy_autopilot` then `git pull`.

2. Copy the mod folder into the game's mod folder. Run this again after every
   `git pull`:

   ```powershell
   $mods = Join-Path ([Environment]::GetFolderPath('MyDocuments')) "Paradox Interactive\Victoria 3\mod"
   New-Item -ItemType Directory -Force $mods | Out-Null
   Remove-Item -Recurse -Force "$mods\economy_autopilot" -ErrorAction SilentlyContinue
   Copy-Item -Recurse "$HOME\Economy_autopilot\mod\economy_autopilot" "$mods\economy_autopilot"
   Get-ChildItem "$mods\economy_autopilot\.metadata"
   ```

   `[Environment]::GetFolderPath('MyDocuments')` follows a Documents folder
   that OneDrive has moved, so this lands in
   `...\OneDrive\Documents\Paradox Interactive\Victoria 3\mod\economy_autopilot`.
   The last line should list `metadata.json`. The folder must hold
   `.metadata`, `common` and `localization` directly, not another
   `economy_autopilot` folder inside.

3. Start the launcher, open your playset, add **Economy Autopilot / 经济托管** (it is
   under local mods) and play.

## Settings

Open the Decisions panel and take **Economy Autopilot settings** (经济托管设置).
A window opens; every line shows how a setting is now and clicking it changes
it (the window reopens so you see the new value).

| Where | Setting | Default |
|---|---|---|
| Main window | Smart upgrades | on |
| Main window | Auto-build | on |
| Main window | Bureaucracy top-up (行政力：自动补足) | on |
| Main window | School funding (学校投入：自动) | on |
| Main window | Also run for AI countries (applies to every country) | off |
| Which buildings it manages | Factories / farms, plantations, ranches / mines, logging, fishing, oil / railways, ports, power plants / construction sector / universities | all managed |
| Building speed, queue limit, who pays | Speed: up to 1, 3 or 6 new levels a month | 3 |
| Building speed, queue limit, who pays | Wait while the queue it pays into (government, or private if the investment pool pays) is over 13, 26 or 52 weeks (or holds 60 government levels); an empty queue always passes. Applies to every government-paid feature | 26 |
| Building speed, queue limit, who pays | Paid by the government or the investment pool | government |

A production method you change by hand is always left alone from then on.

This test build writes every change and a "monthly pass" line to the game's
debug log. To build a release without it, set `DEBUG_LOG = False` at the top
of `tools/gen_mod.py` and run `py tools\gen_mod.py`.

Auto-build also pauses while money is short: while you are taking loans or
in default, or while you lose money each week and your gold reserves would
cover that loss for less than about a year. Smart upgrades and the bureaucracy top-up keep running.
Barracks, naval bases, trade centers and monuments are never touched.
Universities get one new level a month (government paid) while paper is
available at most 35% above base, money is fine, the queue is under the
limit and weekly research is below a limit set by literacy (under 100 below
20% literacy, 150 below 40%, 250 below 60%, 450 above), most populous states
first. The construction sector gets up to two new levels a month (government
paid) while the government queue is full at the limit (what the mod wants to
build no longer fits in about six months of work) and money is fine; it is queued before anything else that month, since it
makes the rest finish sooner (the debug log says why in a month it didn't
build), and its methods (wooden, iron-frame,
steel-frame, arc-welded) are upgraded like any other building. Government administration is built only by
the bureaucracy top-up (always paid by the government), and its paperwork
methods (filing cabinets, switchboards) are upgraded like any other building
when paper is available. Arms, munitions and
artillery factories count as factories.

## How it decides

Monthly, for each country it manages:

1. **Step back.** For each method the mod chose, if an input that method
   added is in shortage or costs more than 40% above base on two checks in a
   row, it moves to the best lower method whose inputs are fine (or the base
   method), then leaves that building alone for a year.
2. **Upgrade.** For each building type, up to two states move to the best
   better method whose new inputs cost at most 35% above base, are not in
   shortage and have some supply in the market (local goods such as
   electricity and transportation are checked in the state). Then that
   building waits six months. A new technology triggers this step at once.
3. **Build.** For goods more than 50% above base first, then goods in
   shortage or more than 25% above base: one level per good, in a state whose
   building of that type is at least 80% staffed and profitable, otherwise in
   a state without one. Then railways and power plants in states short of
   transportation or electricity. One level per building type per state every
   four months.
4. **Bureaucracy.** While bureaucracy is below 20 or the game warns it is
   running short, government administration levels in incorporated states
   with over 2 million people first (then 1 million, 300,000, any), within
   the queue limit. Per month: 2, or 5 below -100, 10 below -500, 20 below
   -2,000, 40 below -5,000. Below -500 a state can take several levels at
   once; otherwise each state waits four months between levels.

"Better" means later in the game's list and, for groups that make goods, more
value at base prices after a rough wage bill. Groups that choose a product
(distillery, hardwood, luxury goods, secondary crops) or follow laws
(ownership, slavery) are left alone. [docs/upgrade_rules.md](docs/upgrade_rules.md)
lists, for every building, which groups it manages and in what order.

If you change a method by hand, the mod leaves that method group in that
state alone from then on.

## Test in game

1. Start a new game with only this mod (any country; Great Britain 1836 has a
   lot to upgrade). It also works on an existing save.
2. Open Decisions: you should see one decision, Economy Autopilot settings
   (经济托管设置 in Chinese). Take it: the window should show a factory
   picture and the settings. Click Done.
3. Unpause and let three months pass.
4. Check: the construction queue gains up to 3 levels a month from the mod
   and stops adding while it is longer than 26 weeks; farms move to tools,
   and buildings move to better methods in states where their inputs are
   cheap.
5. Change one building's method by hand, wait two months: the mod should
   leave it.
6. In the settings window, turn auto-build off: no new levels should appear
   the next month.
7. Save, load the save, and check the settings stayed.
8. Read the logs (below) and paste anything that mentions the mod.

### Reading the logs

The logs are in `Documents\Paradox Interactive\Victoria 3\logs`. Victoria 3
1.15 writes script load errors to `error.log` and also to `debug.log`
(earlier runs are kept as `debug.1.log`, `debug.2.log` and so on). Quit the
game first, then in PowerShell:

```powershell
$logs = Join-Path ([Environment]::GetFolderPath('MyDocuments')) "Paradox Interactive\Victoria 3\logs"
$debug = Get-ChildItem $logs -Filter "debug*.log" | Sort-Object LastWriteTime -Descending | Select-Object -First 1
Get-ChildItem $logs -Filter *.log | Sort-Object LastWriteTime | Select-Object Name, LastWriteTime
Select-String -Path "$logs\error.log", $debug.FullName -Pattern "Error.*(\bea_|economy_autopilot)|\bea_\w+.*(unknown|unexpected|invalid)" | Select-Object -First 60
Select-String -Path "$logs\*.log" -Pattern "Economy Autopilot:" | Select-Object -Last 30
```

The first list shows which files the last session wrote. The second command
shows errors that come from this mod (empty is good); it reads only
`error.log` and the most recently written debug log, so old runs don't show
up. The third
shows what the mod did (test builds log every change).

**Did the monthly pass run?** In a test build every managed country writes `Economy Autopilot: monthly pass` once a month, even when
nothing changes, so after three months you should see about three such lines.
Without it, look in game: levels you didn't queue appear in the construction
queue (up to 3 a month), and buildings switch methods (for example farms to
tools). If neither happens and there's no "monthly pass" line, the hook isn't
running; paste the error search.

## What to check in game

These depend on game behaviour that the engine docs name but that I couldn't
run here. Each shows up as an error.log line or as the mod not doing its job:
1. **Hooking the monthly pulse.** The mod adds itself to
   `on_monthly_pulse_country` and `on_acquired_technology` with an
   `on_actions = { ... }` list, which the engine merges with the game's own.
   If nothing ever happens and error.log mentions `ea_on_monthly_pulse`, this
   is the cause.
2. **The settings window.** Confirmed in game: the decision opens it with
   `trigger_event = { id = ... popup = yes }`. Its picture is chosen from
   `data/event_pictures.json`, the list of pictures your install ships (see
   Development), so the lint can check it exists.
3. **Decision file keys.** Confirmed in the first test: 1.15 takes `ai_chance`
   as a script value (`{ value = 0 }`), not `{ base = 0 }`. `is_shown`,
   `possible` and `when_taken` match the vic3-tiger linter's decision rules.
4. **Timed variables.** Waiting periods use `set_variable` with `days = N`.
5. **Price rule.** `market_goods_pricier` is read as "fraction above base
   price" (0.25 = 25% above). If upgrades never happen, or happen everywhere,
   this is the first thing to check.
6. **Production method triggers in state scope.** `is_production_method_active`
   and `can_activate_production_method` take `building_type` and
   `production_method` in state scope.
7. **Who may build.** Whether `start_building_construction` respects your
   laws and treasury by itself, and which methods a newly built building
   starts with (the upgrade step improves them afterwards).
8. **Buildings owned by foreign companies or investors.** Whether
   `activate_production_method` changes them like your own.
9. **Queue reading.** The first Qing test showed `construction_queue_duration`
   includes the private queue, so the mod now checks
   `construction_queue_government_duration` (or the private one when the
   investment pool pays) and treats an empty queue as fine. Each month the debug log says
   whether the government and private queues are empty, under or over the
   limit.
10. **Money check.** Auto-build reads `net_total_income` (weekly balance),
   `gold_reserves` and `taking_loans`. A weekly loss is fine while gold
   covers 52 weeks of it, checked in bands (loss up to 1,000 needs 52,000
   gold; up to 5,000 needs 260,000; up to 20,000 needs 1.04M; up to 100,000
   needs 5.2M). The log line "auto-build paused for money" and the reason
   under it show when this check stopped it.
11. **School funding.** It uses
    `change_institution_investment_level = { institution = institution_schools investment = 1 }`
    (the wiki's syntax) and `has_institution = institution_schools`. I
    couldn't confirm the key `institution_schools` or what happens past the
    law's maximum; error.log would name either. The mod raises one level at
    most every six months, so at worst it tries once per six months at the
    maximum.
12. **University limit.** Victoria 3's research cap isn't readable from
    script, so the literacy tiers above stand in for it, reading
    `literacy_rate` as a fraction (0.2 = 20%) and `country_innovation` as
    weekly research. If universities stop far too early or never stop, these
    numbers are the ones to tune.
13. **Bureaucracy reading.** The top-up treats the `bureaucracy` trigger as
   your balance (what the top bar shows) and also reacts to
   `approaching_bureaucracy_shortage`. If it builds while your balance is
   clearly positive, or never builds while it's negative, this is why.
14. **The game changing a method itself** (for example a new law bans one).
   The mod then treats that group as changed by hand and leaves it; "Forget my
   manual method changes" resets this.
15. **The debug log file.** `debug_log` lines may land in `game.log` or
   `debug.log`, and may need the game started with `-debug_mode`; the search
   above looks in every log.

## Development

- `tools/gen_tables.py` builds `data/tables.json` and `data/script_names.json`
  from the game's files (see [docs/design.md](docs/design.md)); with
  `--gfx` it also lists the event pictures the game ships in
  `data/event_pictures.json` (file and alias names only). Standard
  library only. Paradox's own files are never committed.
- `tools/gen_mod.py` writes the per-building script, the settings decision
  and window, their text in every language and `docs/upgrade_rules.md` from
  `data/tables.json`. English and Chinese text lives in the script; the other
  nine languages come from `data/translations/<language>.json`, which maps each
  English line to its translation. Change an English line and the generator
  stops until each of those files has the new line. Run it after changing the tables or the rules; the
  constants at its top hold the thresholds.
- `tools/lint_mod.py` checks every effect, trigger, on_action and scope link
  against `data/script_names.json` (effects only in effect blocks, triggers
  only in trigger blocks), every building, method and good against
  `data/tables.json`, method/building pairs, decision and event fields (as
  vic3-tiger accepts them), event ids, UTF-8 BOMs and that every decision,
  event title and option has text in all eleven languages.
- Tests: `python3 -m unittest discover -s tests` (includes the lint and a
  check that the generated files are up to date).
