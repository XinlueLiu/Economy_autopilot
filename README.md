# Economy Autopilot / 经济托管

A Victoria 3 mod (game 1.15) that runs your economy, so you can spend your
time on diplomacy and war. It has nothing country-specific, so it works for
any country and beside other mods. Version 0.2.1 (see [CHANGELOG.md](CHANGELOG.md)).

## What it does

Once a month, for your country:

- **Smart upgrades:** moves buildings to better production methods where every new input costs at most 35% above base and isn't short, and steps back if one goes over 40% or runs short.
- **Auto-build:** adds building levels for goods in shortage or more than 25% above base (over 50% first), growing a staffed, profitable building or starting one in a state that has none. It only starts a building you have the technology for, whose own inputs aren't short, in a state with no other building for that good, and starts no new arms, munitions or artillery factories while you're at war.
- **Construction sector:** adds up to 2 levels a month, before anything else, while the government construction queue has been full two months in a row, up to about one level per million people (no limit for very large countries such as Qing), and only while its inputs aren't short.
- **Cheaper government goods (off by default):** on Mild or Strong, keeps growing staffed, profitable producers of the goods your government buys (wood, fabric, iron, tools, steel, glass, paper and more) until their price is 10% or 25% below base. One level a month at most, after real shortages, while the queue is under half its limit.
- **Universities:** adds a level a month while paper is cheap and research is below a limit set by literacy, with only one in the queue at a time. A Mild pace setting makes it at most one every 3 months, capped at about millions of people times literacy.
- **Bureaucracy top-up:** adds 2 to 40 government administration levels a month while bureaucracy is short, more the bigger the shortfall.
- **School funding:** raises school investment while bureaucracy is above 100 and takes its own levels back below 20 (needs an education law).
- **Settings:** one decision, Economy Autopilot settings, opens a window to turn each part on or off and choose what it manages.

Government-paid building waits while the government queue is over 26 weeks or
60 levels (13 or 52 in settings). Auto-build also waits while you take loans,
are in default, or lose money with less than a year of gold. Methods you change
by hand are left alone. Barracks, naval bases and monuments are never touched.
It runs for player countries only, unless you turn on the AI setting.

## Install

- **Steam Workshop:** subscribe, then add Economy Autopilot / 经济托管 to your playset in the launcher.
- **By hand:** copy `mod/economy_autopilot` to `Documents\Paradox Interactive\Victoria 3\mod\economy_autopilot`, then add it to your playset. In PowerShell, from your clone of this repo:

  ```powershell
  $mods = Join-Path ([Environment]::GetFolderPath('MyDocuments')) "Paradox Interactive\Victoria 3\mod"
  New-Item -ItemType Directory -Force $mods | Out-Null
  Remove-Item -Recurse -Force "$mods\economy_autopilot" -ErrorAction SilentlyContinue
  Copy-Item -Recurse ".\mod\economy_autopilot" "$mods\economy_autopilot"
  ```

  This follows a Documents folder that OneDrive has moved. The copied folder
  must hold `.metadata`, `common` and `localization` directly.

## Languages

Localized in English and Simplified Chinese, plus machine-assisted Japanese,
Korean, Russian, German, French, Spanish, Brazilian Portuguese, Polish and
Turkish (corrections welcome).

## For developers

Most of the mod's script and all of its window text are generated. After
changing a rule, a threshold (the constants at the top of `tools/gen_mod.py`)
or any text, run:

```
python3 tools/gen_mod.py
python3 tools/lint_mod.py
python3 -m unittest discover -s tests
```

Translations for the nine machine-assisted languages live in
`data/translations/<language>.json`. [docs/how_it_works.md](docs/how_it_works.md)
has every setting, the monthly rules, testing in game and the tools;
[docs/upgrade_rules.md](docs/upgrade_rules.md) lists each building's upgrade
order; [docs/design.md](docs/design.md) keeps the feasibility findings.
