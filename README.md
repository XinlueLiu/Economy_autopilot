# Economy Autopilot

A Victoria 3 mod (game 1.15) that runs the economy for you, so you can spend
your time on diplomacy and war:

- **Smart upgrades:** moves a state's buildings to newer production methods
  only where their inputs are available, and back if they run short.
- **Auto-build:** queues new building levels where goods are short and the
  building would pay, so you don't have to seed one building per state for
  auto-expand.
- **Settings:** choose which parts run, which building groups it manages and
  how much construction it may use.

It only manages player countries and works for any country.

Status: design. See [docs/design.md](docs/design.md) for what the game's
script allows, the plan, and how to produce the game tables on your computer.

## Development

- `tools/gen_tables.py` builds `data/tables.json` (and `data/script_names.json`)
  from the game's files. Standard library only.
- Tests: `python3 -m unittest discover -s tests`
