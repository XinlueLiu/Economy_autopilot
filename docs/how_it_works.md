# How Economy Autopilot works

The details behind the [README](../README.md): every setting, the monthly
rules, how to test a build in game and what to check. For the feasibility
findings see [design.md](design.md); for every building's upgrade order see
[upgrade_rules.md](upgrade_rules.md).

## Settings in detail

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
| Building speed, queue limit, who pays | Cheaper government goods: off, Mild (down to 10% below base) or Strong (down to 25% below base) | off |
| Building speed, queue limit, who pays | University pace: Normal (one in the queue at a time) or Mild (also at most one every 3 months, and no more levels than about millions of people times literacy) | Normal |

A production method you change by hand is always left alone from then on.

Release builds write nothing to the game's logs. For a test build that writes
every change and a "monthly pass" line to the debug log, set `DEBUG_LOG = True`
at the top of `tools/gen_mod.py`, run `py tools\gen_mod.py` and recopy the mod.
Set it back to `False` before a release. The log lines this page mentions
appear only in a test build.

Auto-build also pauses while money is short: while you are taking loans or
in default, or while you lose money each week and your gold reserves would
cover that loss for less than about a year. Smart upgrades and the bureaucracy top-up keep running.
Barracks, naval bases, trade centers and monuments are never touched.
Universities get one new level a month (government paid), with only one
waiting in the queue or being built at a time, while paper is
available at most 35% above base, money is fine, the queue is under the
limit and weekly research is below a limit set by literacy (under 100 below
20% literacy, 150 below 40%, 250 below 60%, 450 above), most populous states
first. The construction sector gets up to two new levels a month (government
paid) while the government queue has been full at the limit on two monthly
checks in a row (what the mod wants to build no longer fits in about six months
of work), money is fine, the inputs of the best construction method you've
researched aren't short or over 40% above base, and the country is under a cap
for its size: 2 levels under 2 million people, 4 under 5 million, 8 under 10
million, 15 under 20 million, 30 under 40 million, 50 under 80 million and no
cap above that. Levels the mod queued count toward the cap until 180 days after
its last one, since they may still be under construction. It is queued before anything else that month, since it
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
   method), then leaves that building alone for a year. Every method it moves
   to, up or down, must have its technologies researched and none of its
   banning laws in force; the mod checks both itself rather than relying on
   `can_activate_production_method`.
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
   four months. Every building needs its technology researched (the game's
   `can_construct_building` doesn't check it). A new building, rather than a
   new level of a staffed, profitable one, also needs every input of its
   first method not to be short or more than 40% above base, goes only to a
   state with no other building for the same good (so a state with a wheat
   farm gets no maize farm, and one with a dye plantation no synthetics
   plant), and, for ammunition, small arms and artillery, waits while you're
   at war. Hardwood, which arms factories and artillery foundries use, isn't
   built by the mod, so a hardwood shortage stops new ones.
   Then, if Cheaper government goods is on (Mild or Strong in the construction
   menu; off by default), one more level a month for the first government good,
   most spent on first, whose price is above the target (10% or 25% below base)
   and that has a producer at least 90% staffed and profitable. The goods are
   every traded input of the construction sector, government administration,
   universities, railways, ports and power plants that the mod has a producer
   for, each only once you've researched a method that uses it. It never starts
   a new building, waits while the queue it pays into is over half its limit,
   and stops by itself once oversupply takes the producers' profit.
4. **Bureaucracy.** While bureaucracy is below 20 or the game warns it is
   running short, government administration levels in incorporated states
   with over 2 million people first (then 1 million, 300,000, any), within
   the queue limit. Per month: 2, or 5 below -100, 10 below -500, 20 below
   -2,000, 40 below -5,000. Below -500 a state can take several levels at
   once; otherwise each state waits four months between levels.

"Better" means later in the game's list and, for groups that make goods, more
value at base prices after a rough wage bill. Groups that choose a product
(distillery, hardwood, luxury goods, secondary crops) or follow laws
(ownership, slavery) are left alone. [docs/upgrade_rules.md](upgrade_rules.md)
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
up. The third shows what the mod did; it finds lines only in a test build
(`DEBUG_LOG = True`).

**Did the monthly pass run?** In a test build every managed country writes
`Economy Autopilot: monthly pass` once a month, even when nothing changes, so
after three months you should see about three such lines. In a release build,
or without those lines, look in game: levels you didn't queue appear in the construction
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
12. **University limit.** One at a time reads a university's
    `is_under_construction` (still to confirm: whether a level that is queued
    but not started counts); the mod also keeps its own note for 180 days
    after queuing one, cleared once it has seen that university built. The
    Mild cap uses the same building-level count as the construction sector
    cap. The research limit: Victoria 3's research cap isn't readable from
    script, so the literacy tiers above stand in for it, reading
    `literacy_rate` as a fraction (0.2 = 20%) and `country_innovation` as
    weekly research. If universities stop far too early or never stop, these
    numbers are the ones to tune.
13. **Construction sector cap and cheaper goods.** The cap reads
   `country_has_building_type_levels = { target = bt:building_construction_sector value < N }`
   and `total_population`; the price target reads `market_goods_cheaper` as the
   fraction below base (0.1 = 10% below; at or above base it should read 0 or
   less). error.log names a wrong syntax; if the cap never stops the mod or
   always does, check these first.
14. **Bureaucracy reading.** The top-up treats the `bureaucracy` trigger as
   your balance (what the top bar shows) and also reacts to
   `approaching_bureaucracy_shortage`. If it builds while your balance is
   clearly positive, or never builds while it's negative, this is why.
15. **The game changing a method itself** (for example a new law bans one).
   If the method the mod set is no longer active and can no longer be used,
   the mod drops its record and manages the group again; otherwise a group
   whose method differs from the record counts as changed by hand and is left
   alone for good. Still to confirm in game: which method the game switches
   a building to when a law bans its active one.
16. **The debug log file.** `debug_log` lines may land in `game.log` or
   `debug.log`, and may need the game started with `-debug_mode`; the search
   above looks in every log.

## Tools

- `tools/gen_tables.py` builds `data/tables.json` and `data/script_names.json`
  from the game's files (see [docs/design.md](design.md)); with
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
  `data/tables.json`, method/building pairs, that every `can_construct_building`
  sits beside a `has_technology_researched` for each technology the building
  needs (the game's check doesn't test technology), that every
  `can_activate_production_method` sits beside the method's technologies and
  a `NOT = { has_law = ... }` for each banning law, decision and event fields (as
  vic3-tiger accepts them), event ids, UTF-8 BOMs and that every decision,
  event title and option has text in all eleven languages.
- Tests: `python3 -m unittest discover -s tests` (includes the lint and a
  check that the generated files are up to date).
