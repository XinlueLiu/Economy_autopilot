"""Check Economy Autopilot's script against the game's own names.

Every effect, trigger, on_action and scope link the mod uses must be one that
Victoria 3 1.15.3 defines (data/script_names.json, from the game's
script_docs), used where it belongs: effects in effect blocks, triggers in
trigger blocks. Every building, production method and good key must exist in
data/tables.json, and a production method must belong to the building it is
paired with. Every decision, event title and option needs text in all eleven
languages the mod ships (English, Simplified Chinese and nine machine-assisted).

Usage:
    python3 tools/lint_mod.py          print problems, exit 1 if any

Standard library only.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import gen_tables  # noqa: E402  (the parser)

MOD = ROOT / "mod" / "economy_autopilot"
LANGS = {lang: f"l_{lang}:" for lang in (
    "english", "simp_chinese", "japanese", "korean", "russian", "german",
    "french", "spanish", "braz_por", "polish", "turkish")}

# Keys that are part of a block's syntax, not effects or triggers.
LOGIC = {"AND", "OR", "NOT", "NOR", "NAND"}
CONTROL_EFFECTS = {"if", "else_if", "else", "hidden_effect", "while"}
# Effects and triggers whose block holds named parameters, with the parameters allowed.
PARAM_BLOCKS = {
    "set_variable": {"name", "value", "days", "weeks", "months", "years"},
    "set_global_variable": {"name", "value", "days", "weeks", "months", "years"},
    "change_variable": {"name", "add", "subtract", "multiply", "divide"},
    "change_global_variable": {"name", "add", "subtract", "multiply", "divide"},
    "activate_production_method": {"building_type", "production_method"},
    "is_production_method_active": {"building_type", "production_method"},
    "can_activate_production_method": {"building_type", "production_method"},
    "trigger_event": {"id", "days", "weeks", "months", "years", "popup"},
    "change_institution_investment_level": {"institution", "investment"},
}
# Keys whose value must be a building, method or good key.
BUILDING_VALUE = {
    "has_building",
    "is_building_type",
    "can_construct_building",
    "start_building_construction",
    "start_privately_funded_building_construction",
    "building_type",
}
METHOD_VALUE = {"production_method", "has_active_production_method"}
GOOD_PREFIXES = {"mg", "sg"}
ON_ACTION_KEYS = {"effect": "effect", "trigger": "trigger"}
# Jomini on_action list fields (per vic3-tiger); definitions with the same name merge their lists.
ON_ACTION_LISTS = {"on_actions", "events", "random_events", "first_valid", "random_on_action", "first_valid_on_action"}
DECISION_KEYS = {"is_shown": "trigger", "possible": "trigger", "when_taken": "effect"}
# ai_chance is a script value (1.15 rejects `base`, the CK3-style key).
AI_CHANCE_KEYS = {"value", "add", "subtract", "multiply", "divide", "min", "max"}
# Event fields Victoria 3 accepts (from vic3-tiger's event validator).
EVENT_TYPES = {"country_event", "state_event", "character_event"}
EVENT_KEYS = {
    "type", "category", "is_popup", "orphan", "hidden", "dlc", "trigger", "weight_multiplier", "immediate",
    "event_image", "gui_window", "on_created_soundeffect", "on_opened_soundeffect", "icon", "duration",
    "cancellation_trigger", "title", "desc", "flavor", "cooldown", "placement", "minor_left_icon",
    "minor_right_icon", "left_icon", "right_icon", "center_icon", "option", "after",
}
EVENT_BLOCKS = {"trigger": "trigger", "cancellation_trigger": "trigger", "immediate": "effect", "after": "effect"}
EVENT_LOC = {"title", "desc", "flavor"}
OPTION_TRIGGERS = {"trigger", "show_as_unavailable"}
OPTION_FLAGS = {"default_option", "highlighted_option", "fallback"}
NUMBER = re.compile(r"^-?\d+(\.\d+)?$")


class Linter:
    def __init__(self, names: dict, tables: dict, mod: Path = MOD, pictures: dict | None = None) -> None:
        self.pictures = pictures
        self.effects = set(names["effects"])
        self.triggers = set(names["triggers"])
        self.game_on_actions = set(names["on_actions"])
        self.targets = set(names["event_targets"])
        self.tables = tables
        self.mod = mod
        self.problems: list[str] = []
        self.where = ""
        self.mod_effects: dict[str, list] = {}
        self.mod_triggers: dict[str, list] = {}
        self.mod_on_actions: dict[str, list] = {}
        self.decisions: dict[str, list] = {}
        self.events: dict[str, tuple] = {}
        self.loc_needed: set[str] = set()
        self.methods_of = {
            b: {m for g in info["production_method_groups"] for m in tables["production_method_groups"][g]["production_methods"]}
            for b, info in tables["buildings"].items()
        }

    # ------------------------------------------------------------------ load

    def _read(self, path: Path) -> list:
        text = path.read_text(encoding="utf-8")
        if not text.startswith("\ufeff"):
            self.problem(f"{self.rel(path)}: missing UTF-8 BOM")
        try:
            return gen_tables.parse(text.lstrip("\ufeff"))
        except gen_tables.ParseError as exc:
            self.problem(f"{self.rel(path)}: {exc}")
            return []

    def rel(self, path: Path) -> str:
        try:
            return str(path.relative_to(self.mod))
        except ValueError:
            return str(path)

    def _collect(self, folder: str, into: dict) -> None:
        for path in sorted((self.mod / "common" / folder).glob("*.txt")):
            for key, value in self._read(path):
                if key in into:
                    self.problem(f"{self.rel(path)}: {key} defined twice")
                into[key] = (path, value)

    def load(self) -> None:
        self._collect("scripted_effects", self.mod_effects)
        self._collect("scripted_triggers", self.mod_triggers)
        self._collect("decisions", self.decisions)
        for path in sorted((self.mod / "common" / "on_actions").glob("*.txt")):
            for key, value in self._read(path):
                self.mod_on_actions.setdefault(key, []).append((path, value))
        for path in sorted((self.mod / "events").glob("*.txt")):
            namespaces = []
            for key, value in self._read(path):
                if key == "namespace":
                    namespaces.append(value)
                    continue
                if not any(key.startswith(f"{ns}.") for ns in namespaces):
                    self.problem(f"{self.rel(path)}: event {key} is not in a namespace declared above it")
                if key in self.events:
                    self.problem(f"{self.rel(path)}: event {key} defined twice")
                self.events[key] = (path, value)

    # ----------------------------------------------------------------- check

    def problem(self, text: str) -> None:
        self.problems.append(text)

    def run(self) -> list[str]:
        self.load()
        for name, (path, body) in self.mod_effects.items():
            self.where = f"{self.rel(path)}: {name}"
            self.block(body, "effect")
        for name, (path, body) in self.mod_triggers.items():
            self.where = f"{self.rel(path)}: {name}"
            self.block(body, "trigger")
        for name, entries in self.mod_on_actions.items():
            for path, body in entries:
                self.where = f"{self.rel(path)}: {name}"
                self.on_action(name, body)
        for name, (path, body) in self.decisions.items():
            self.where = f"{self.rel(path)}: {name}"
            self.loc_needed |= {name, f"{name}_desc"}
            self.decision(body)
        for name, (path, body) in self.events.items():
            self.where = f"{self.rel(path)}: {name}"
            self.event(body)
        self.localization()
        return self.problems

    def on_action(self, name: str, body) -> None:
        if not isinstance(body, list):
            self.problem(f"{self.where}: expected a block")
            return
        hooks_game = name in self.game_on_actions
        for key, value in body:
            if key in ON_ACTION_LISTS:
                for target, _ in value if isinstance(value, list) else []:
                    if target not in self.game_on_actions and target not in self.mod_on_actions:
                        self.problem(f"{self.where}: unknown on_action {target}")
            elif key in ON_ACTION_KEYS:
                if hooks_game:
                    self.problem(f"{self.where}: {key} in a game on_action replaces nothing safely; hook with on_actions")
                self.block(value, ON_ACTION_KEYS[key])
            else:
                self.problem(f"{self.where}: unknown on_action key {key}")

    def decision(self, body) -> None:
        for key, value in body:
            if key in DECISION_KEYS:
                self.block(value, DECISION_KEYS[key])
            elif key == "ai_chance":
                if not isinstance(value, list):
                    if not NUMBER.match(str(value)):
                        self.problem(f"{self.where}: ai_chance should be a number or a script value block")
                    continue
                for k, _ in value:
                    if k not in AI_CHANCE_KEYS:
                        self.problem(f"{self.where}: unknown ai_chance key {k}")
            else:
                self.problem(f"{self.where}: unknown decision key {key}")

    def event(self, body) -> None:
        if not isinstance(body, list):
            self.problem(f"{self.where}: expected a block")
            return
        fields = dict(body)
        if fields.get("type") not in EVENT_TYPES:
            self.problem(f"{self.where}: type must be one of {sorted(EVENT_TYPES)}")
        if fields.get("hidden") != "yes" and "option" not in fields:
            self.problem(f"{self.where}: a visible event needs an option")
        for key, value in body:
            if key not in EVENT_KEYS:
                self.problem(f"{self.where}: unknown event key {key}")
            elif key in EVENT_BLOCKS:
                self.block(value, EVENT_BLOCKS[key])
            elif key in EVENT_LOC and isinstance(value, str):
                self.loc_needed.add(value)
            elif key == "event_image":
                self.event_image(value)
            elif key == "option":
                self.option(value)

    def event_image(self, body) -> None:
        if not isinstance(body, list):
            self.problem(f"{self.where}: event_image should be a block")
            return
        if self.pictures is None:
            self.problem(f"{self.where}: event_image set but data/event_pictures.json is missing, so it can't be checked")
            return
        for key, value in body:
            if key == "video":
                ok = value in self.pictures.get("media_aliases", []) or value in self.pictures.get("videos", [])
            elif key == "texture":
                ok = value in self.pictures.get("textures", [])
            else:
                continue
            if not ok:
                self.problem(f"{self.where}: event picture {value} is not one the game ships")

    def option(self, body) -> None:
        if not isinstance(body, list):
            self.problem(f"{self.where}: option should be a block")
            return
        if not any(k == "name" for k, _ in body):
            self.problem(f"{self.where}: option without name")
        for key, value in body:
            if key == "name":
                if isinstance(value, str):
                    self.loc_needed.add(value)
                else:
                    text = dict(value).get("text")
                    if not text:
                        self.problem(f"{self.where}: option name block needs text")
                    else:
                        self.loc_needed.add(text)
            elif key in OPTION_TRIGGERS:
                self.block(value, "trigger")
            elif key in OPTION_FLAGS:
                if value not in ("yes", "no"):
                    self.problem(f"{self.where}: {key} should be yes or no")
            elif key == "ai_chance":
                for k, _ in value if isinstance(value, list) else []:
                    if k not in AI_CHANCE_KEYS:
                        self.problem(f"{self.where}: unknown ai_chance key {k}")
            else:
                self.entry(key, value, "effect")

    def block(self, body, ctx: str) -> None:
        if not isinstance(body, list):
            self.problem(f"{self.where}: expected a block, got {body!r}")
            return
        for key, value in body:
            self.entry(key, value, ctx)
        self.tech_checked(body)

    def tech_checked(self, body: list) -> None:
        """A block that asks whether a building or method is possible also checks its technology.

        can_construct_building doesn't check technology, so the same block must
        ask has_technology_researched (in the owner's scope, or directly in a
        country block) for every technology the building needs. The mod doesn't
        rely on can_activate_production_method either: the same block must ask
        for the method's technologies and that none of its banning laws is in
        force (owner = { NOT = { has_law = law_type:X } }).
        """
        researched, banned = set(), set()

        def scan(pairs) -> None:
            for key, value in pairs:
                if key == "has_technology_researched":
                    researched.add(value)
                elif key == "NOT" and isinstance(value, list):
                    banned.update(v.removeprefix("law_type:") for k, v in value if k == "has_law" and isinstance(v, str))

        scan(body)
        for key, value in body:
            if key == "owner" and isinstance(value, list):
                scan(value)
        for key, value in body:
            if key == "can_construct_building" and value in self.tables["buildings"]:
                for tech in self.tables["buildings"][value]["unlocking_technologies"]:
                    if tech not in researched:
                        self.problem(f"{self.where}: can_construct_building = {value} without has_technology_researched = {tech}")
            elif key == "can_activate_production_method" and isinstance(value, list):
                method = dict(value).get("production_method")
                info = self.tables["production_methods"].get(method)
                if not info:
                    continue
                for tech in info["unlocking_technologies"]:
                    if tech not in researched:
                        self.problem(f"{self.where}: can_activate_production_method {method} without has_technology_researched = {tech}")
                for law in info["disallowing_laws"]:
                    if law not in banned:
                        self.problem(f"{self.where}: can_activate_production_method {method} without NOT has_law = law_type:{law}")

    def entry(self, key: str, value, ctx: str) -> None:
        if key.startswith("var:"):
            if ctx != "trigger":
                self.problem(f"{self.where}: comparison {key} outside a trigger block")
            return
        if ":" in key:
            prefix, _, rest = key.partition(":")
            if prefix not in self.targets:
                self.problem(f"{self.where}: unknown scope prefix {prefix}:")
            if prefix in GOOD_PREFIXES and rest not in self.tables["goods"]:
                self.problem(f"{self.where}: unknown good {rest}")
            self.block(value, ctx)
            return
        if key in LOGIC:
            if ctx != "trigger":
                self.problem(f"{self.where}: {key} outside a trigger block")
            self.block(value, "trigger")
            return
        if ctx == "effect" and key in CONTROL_EFFECTS:
            self.control(key, value)
            return
        if key in PARAM_BLOCKS:
            self.known(key, ctx)
            self.params(key, value)
            return
        if self.is_iterator(key, ctx):
            self.known(key, ctx)
            for k, v in value:
                if k == "limit":
                    self.block(v, "trigger")
                else:
                    self.entry(k, v, ctx)
            return
        if key in self.mod_effects or key in self.mod_triggers:
            mine = self.mod_effects if ctx == "effect" else self.mod_triggers
            if key not in mine:
                kind, block = ("trigger", "an effect") if ctx == "effect" else ("effect", "a trigger")
                self.problem(f"{self.where}: scripted {kind} {key} used in {block} block")
            if value not in ("yes", "no"):
                self.problem(f"{self.where}: {key} should be called with yes or no")
            return
        if key in self.targets and isinstance(value, list):
            self.block(value, ctx)  # scope change, same kind of block
            return
        self.known(key, ctx)
        self.value(key, value)

    def control(self, key: str, value) -> None:
        if key in ("if", "else_if", "while"):
            if not any(k == "limit" for k, _ in value):
                self.problem(f"{self.where}: {key} without limit")
        for k, v in value:
            if k == "limit":
                self.block(v, "trigger")
            else:
                self.entry(k, v, "effect")

    def is_iterator(self, key: str, ctx: str) -> bool:
        if ctx == "effect":
            return key.startswith(("every_", "random_", "ordered_")) and key in self.effects
        return key.startswith("any_") and key in self.triggers

    def known(self, key: str, ctx: str) -> None:
        names = self.effects if ctx == "effect" else self.triggers
        if key not in names:
            other = self.triggers if ctx == "effect" else self.effects
            hint = f" ({'a trigger' if ctx == 'effect' else 'an effect'})" if key in other else ""
            self.problem(f"{self.where}: unknown {ctx} {key}{hint}")

    def params(self, key: str, value) -> None:
        if not isinstance(value, list):
            return
        allowed = PARAM_BLOCKS[key]
        pairs = dict(value)
        for k, v in value:
            if k not in allowed:
                self.problem(f"{self.where}: {key} has unknown parameter {k}")
            self.value(k, v)
        if key == "trigger_event" and pairs.get("id") not in self.events:
            self.problem(f"{self.where}: trigger_event of unknown event {pairs.get('id')}")
        b, m = pairs.get("building_type"), pairs.get("production_method")
        if b and m and b in self.methods_of and m not in self.methods_of[b]:
            self.problem(f"{self.where}: {m} is not a method of {b}")

    def value(self, key: str, value) -> None:
        if key in BUILDING_VALUE and value not in self.tables["buildings"]:
            self.problem(f"{self.where}: unknown building {value}")
        if key in METHOD_VALUE and value not in self.tables["production_methods"]:
            self.problem(f"{self.where}: unknown production method {value}")

    def localization(self) -> None:
        for lang, header in LANGS.items():
            keys: set[str] = set()
            files = sorted((self.mod / "localization" / lang).glob(f"*_l_{lang}.yml"))
            if not files:
                self.problem(f"localization/{lang}: no files")
            for path in files:
                text = path.read_text(encoding="utf-8")
                if not text.startswith("\ufeff"):
                    self.problem(f"{self.rel(path)}: missing UTF-8 BOM")
                lines = text.lstrip("\ufeff").splitlines()
                if not lines or lines[0].strip() != header:
                    self.problem(f"{self.rel(path)}: first line must be {header}")
                for line in lines[1:]:
                    m = re.match(r'^\s+([\w.]+):\d*\s+"(.*)"\s*$', line)
                    if m:
                        keys.add(m.group(1))
                    elif line.strip() and not line.strip().startswith("#"):
                        self.problem(f"{self.rel(path)}: can't read line {line!r}")
            for k in sorted(self.loc_needed - keys):
                self.problem(f"localization/{lang}: missing {k}")


def main() -> int:
    names = json.loads((ROOT / "data" / "script_names.json").read_text(encoding="utf-8"))
    tables = json.loads((ROOT / "data" / "tables.json").read_text(encoding="utf-8"))
    pics_path = ROOT / "data" / "event_pictures.json"
    pictures = json.loads(pics_path.read_text(encoding="utf-8")) if pics_path.exists() else None
    problems = Linter(names, tables, pictures=pictures).run()
    for p in problems:
        print(p)
    print(f"{len(problems)} problem(s)", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
