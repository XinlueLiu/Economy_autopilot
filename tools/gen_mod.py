"""Generate Economy Autopilot's per-building script from data/tables.json.

Victoria 3's effects take building and production method keys literally, so
the mod needs one branch per building type and method. This script writes
those branches, plus the settings decisions and their text, so nothing is
typed by hand twice:

    mod/economy_autopilot/common/scripted_triggers/ea_generated_triggers.txt
    mod/economy_autopilot/common/scripted_effects/ea_generated_effects.txt
    mod/economy_autopilot/common/decisions/ea_settings_decisions.txt
    mod/economy_autopilot/localization/english/ea_generated_l_english.yml
    mod/economy_autopilot/localization/simp_chinese/ea_generated_l_simp_chinese.yml
    docs/upgrade_rules.md

Usage:
    python3 tools/gen_mod.py            write the files
    python3 tools/gen_mod.py --check    exit 1 if any file is out of date

Standard library only.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TABLES = ROOT / "data" / "tables.json"
MOD = ROOT / "mod" / "economy_autopilot"

BOM = "\ufeff"

# Price rules, as a fraction above the good's base price.
UPGRADE_MAX_PRICIER = 0.10  # a new input may cost at most this much above base
REVERT_PRICIER = 0.40  # an input this much above base counts as running short
BUILD_PRICIER = 0.25  # a good this much above base is short enough to build for
SEVERE_PRICIER = 0.50  # these goods are built for first

UPGRADE_COOLDOWN_DAYS = 180  # leave a building alone this long after a switch
REVERT_COOLDOWN_DAYS = 360  # and this long after stepping back
STRIKE_DAYS = 75  # an input must be short on two checks within this window
BUILD_STATE_COOLDOWN_DAYS = 120  # one queued level per building type and state
GOOD_DONE_DAYS = 25  # one queued level per good per monthly pass
UPGRADES_PER_TYPE_PER_PASS = 2  # states switched per building type per pass
STAFFED_OCCUPANCY = 0.8
WAGE_PER_WORKER = 0.05  # rough weekly wage, so methods that free workers rank higher  # an existing building this full and profitable grows first

# Groups whose methods follow laws or ownership, not technology: never touched.
SKIP_GROUP_WORDS = ("ownership", "exploitation", "dummy", "principle", "slavery")

# Building categories, each with a player setting. A building belongs to the
# first category whose building group it descends from.
CATEGORIES = (
    ("factories", ("bg_manufacturing",)),
    ("farms", ("bg_agriculture", "bg_plantations", "bg_ranching")),
    ("resources", ("bg_extraction",)),
    ("infrastructure", ("bg_power",)),
)
EXTRA_INFRASTRUCTURE = ("building_railway", "building_port")

# Local goods are priced per state; build their producers state by state.
LOCAL_BUILD_GOODS = ("transportation", "electricity")


@dataclass
class Group:
    """One production method group of one building, as the mod treats it."""

    building: str
    index: int  # position in the building's group list
    key: str
    methods: list[str]
    kind: str  # "ladder", "scored" or "skip"
    reason: str = ""
    scores: dict[str, float] = field(default_factory=dict)


def short(building: str) -> str:
    return building.removeprefix("building_")


def load_tables(path: Path = TABLES) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def category_of(building: str, tables: dict) -> str | None:
    """Return the settings category of a building, or None if unmanaged."""
    info = tables["buildings"][building]
    if not info["buildable"] or not info["expandable"] or info["unique"]:
        return None
    if building in EXTRA_INFRASTRUCTURE:
        return "infrastructure"
    chain = []
    group = info["building_group"]
    while group:
        chain.append(group)
        group = tables["building_groups"].get(group, {}).get("parent_group")
    for name, roots in CATEGORIES:
        if any(root in chain for root in roots):
            return name
    return None


def value_added(method: dict, goods: dict) -> float:
    """Outputs minus inputs and a rough wage bill, at base prices, per level per week."""
    out = sum(goods[g]["cost"] * n for g, n in method["outputs"].items() if g in goods)
    inp = sum(goods[g]["cost"] * n for g, n in method["inputs"].items() if g in goods)
    wages = WAGE_PER_WORKER * sum(method.get("employment", {}).values())
    return out - inp - wages


def primary_outputs(building: str, tables: dict) -> set[str]:
    """Goods the building's first (base) group makes."""
    first = tables["buildings"][building]["production_method_groups"][0]
    found: set[str] = set()
    for pm in tables["production_method_groups"][first]["production_methods"]:
        found |= {g for g, n in tables["production_methods"][pm]["outputs"].items() if n > 0}
    return found


def classify_group(building: str, index: int, key: str, tables: dict) -> Group:
    methods = tables["production_method_groups"][key]["production_methods"]
    pms = tables["production_methods"]
    group = Group(building, index, key, methods, "skip")
    if any(word in key for word in SKIP_GROUP_WORDS):
        group.reason = "follows laws or ownership"
        return group
    if len(methods) < 2:
        group.reason = "only one method"
        return group
    if any(pms[m]["unlocking_laws"] for m in methods):
        group.reason = "methods unlocked by laws"
        return group
    primary = primary_outputs(building, tables)
    has_outputs = False
    for m in methods:
        for good, n in pms[m]["outputs"].items():
            if n > 0 and good not in primary:
                group.reason = f"product choice ({m} makes {good})"
                return group
            if n > 0:
                has_outputs = True
    if has_outputs:
        group.kind = "scored"
        group.scores = {m: value_added(pms[m], tables["goods"]) for m in methods}
    else:
        group.kind = "ladder"
    return group


def better(group: Group, new: str, old: str) -> bool:
    """Is `new` an upgrade over `old` in this group?"""
    i, j = group.methods.index(new), group.methods.index(old)
    if i <= j:
        return False
    if group.kind == "ladder":
        return True
    return group.scores[new] > group.scores[old] + 1e-9


def best_first(group: Group, methods: list[str]) -> list[str]:
    if group.kind == "ladder":
        return sorted(methods, key=lambda m: -group.methods.index(m))
    return sorted(methods, key=lambda m: (-group.scores[m], -group.methods.index(m)))


def new_inputs(tables: dict, new: str, old: str | None) -> list[str]:
    """Goods `new` uses more of than `old` (all positive inputs if old is None)."""
    pms = tables["production_methods"]
    old_in = pms[old]["inputs"] if old else {}
    return sorted(
        g
        for g, n in pms[new]["inputs"].items()
        if n > 0 and n > max(old_in.get(g, 0.0), 0.0) and g in tables["goods"] and tables["goods"][g]["tradeable"]
    )


def managed_buildings(tables: dict) -> dict[str, str]:
    """Building key -> category, for every building the mod may touch."""
    return {b: c for b in sorted(tables["buildings"]) if (c := category_of(b, tables))}


def building_groups(building: str, tables: dict) -> list[Group]:
    keys = tables["buildings"][building]["production_method_groups"]
    return [classify_group(building, i, k, tables) for i, k in enumerate(keys)]


def producers(tables: dict, managed: dict[str, str]) -> dict[str, list[str]]:
    """Good -> managed buildings whose base group makes it."""
    found: dict[str, list[str]] = {}
    for b in managed:
        for good in sorted(primary_outputs(b, tables)):
            info = tables["goods"].get(good)
            if info and info["tradeable"]:
                found.setdefault(good, []).append(b)
    return found


# --------------------------------------------------------------------------
# Script writing helpers


class Script:
    """Collects indented Paradox script lines."""

    def __init__(self) -> None:
        self.lines: list[str] = []
        self.depth = 0

    def line(self, text: str = "") -> None:
        self.lines.append(("\t" * self.depth + text) if text else "")

    def open(self, text: str) -> None:
        self.line(text + " = {")
        self.depth += 1

    def close(self) -> None:
        self.depth -= 1
        self.line("}")

    def text(self) -> str:
        return "\n".join(self.lines) + "\n"


def pm_active(building: str, method: str) -> str:
    return f"is_production_method_active = {{ building_type = {building} production_method = {method} }}"


def pm_can(building: str, method: str) -> str:
    return f"can_activate_production_method = {{ building_type = {building} production_method = {method} }}"


def pm_set(building: str, method: str) -> str:
    return f"activate_production_method = {{ building_type = {building} production_method = {method} }}"


def record_var(group: Group) -> str:
    return f"ea_r_{short(group.building)}_{group.index}"


def strike_var(group: Group) -> str:
    return f"ea_s_{short(group.building)}_{group.index}"


def hands_off(group: Group) -> str:
    return f"ea_hands_off_{short(group.building)}_{group.index}"


HEADER = "# Generated by tools/gen_mod.py from data/tables.json. Do not edit by hand.\n"


# --------------------------------------------------------------------------
# Triggers


def write_triggers(tables: dict, managed: dict[str, str], prods: dict[str, list[str]]) -> str:
    s = Script()
    goods = tables["goods"]
    used_goods: set[str] = set()
    for b in managed:
        for group in building_groups(b, tables):
            if group.kind == "skip":
                continue
            for m in group.methods:
                used_goods.update(new_inputs(tables, m, None))

    s.line("# Goods. State scope: ea_ok_X (fine to start using more), ea_bad_X (running short).")
    s.line("# Country or state scope: ea_short_X (worth building more of).")
    for g in sorted(used_goods | set(prods)):
        if goods[g]["local"]:
            ok = (
                f"sg:{g} = {{ state_goods_has_local_goods_shortage = no "
                f"state_goods_pricier < {UPGRADE_MAX_PRICIER} state_goods_production > 0 }}"
            )
            bad = (
                f"sg:{g} = {{ OR = {{ state_goods_has_local_goods_shortage = yes "
                f"state_goods_pricier > {REVERT_PRICIER} }} }}"
            )
        else:
            ok = (
                f"market = {{ mg:{g} = {{ market_goods_has_goods_shortage = no "
                f"market_goods_pricier < {UPGRADE_MAX_PRICIER} market_goods_sell_orders > 0 }} }}"
            )
            bad = (
                f"market = {{ mg:{g} = {{ OR = {{ market_goods_has_goods_shortage = yes "
                f"market_goods_pricier > {REVERT_PRICIER} }} }} }}"
            )
        s.open(f"ea_ok_{g}")
        s.line(ok)
        s.close()
        s.open(f"ea_bad_{g}")
        s.line(bad)
        s.close()
        if g in prods and not goods[g]["local"]:
            s.open(f"ea_short_{g}")
            s.line(
                f"market = {{ mg:{g} = {{ OR = {{ market_goods_has_goods_shortage = yes "
                f"market_goods_pricier > {BUILD_PRICIER} }} }} }}"
            )
            s.close()
            s.open(f"ea_severe_{g}")
            s.line(f"market = {{ mg:{g} = {{ market_goods_pricier > {SEVERE_PRICIER} }} }}")
            s.close()
    s.line()

    s.line("# Production method records and upgrade checks. State scope.")
    for b, cat in managed.items():
        groups = [g for g in building_groups(b, tables) if g.kind != "skip"]
        for group in groups:
            # The player changed this group by hand if it no longer runs the
            # method the mod last set.
            s.open(hands_off(group))
            s.line("owner = { NOT = { has_variable = ea_protect_off } }")
            s.line(f"has_variable = {record_var(group)}")
            s.open("NOT")
            s.open("OR")
            for i, m in enumerate(group.methods):
                s.line(f"AND = {{ var:{record_var(group)} = {i} {pm_active(b, m)} }}")
            s.close()
            s.close()
            s.close()
        if not groups:
            continue
        s.open(f"ea_can_upgrade_{short(b)}")
        s.line(f"has_building = {b}")
        s.line(f"NOT = {{ has_variable = ea_cd_{short(b)} }}")
        s.line(f"owner = {{ ea_manage_{cat} = yes }}")
        s.open("OR")
        for group in groups:
            options = _upgrade_options(tables, group)
            if not options:
                continue
            s.open("AND")
            s.line(f"NOT = {{ {hands_off(group)} = yes }}")
            s.open("OR")
            for current, targets in options:
                s.open("AND")
                s.line(pm_active(b, current))
                s.open("OR")
                for target, needs in targets:
                    checks = " ".join([pm_can(b, target)] + [f"ea_ok_{g} = yes" for g in needs])
                    s.line(f"AND = {{ {checks} }}")
                s.close()
                s.close()
            s.close()
            s.close()
        s.close()
        s.close()
    s.line()

    s.line("# Auto-build: where one more level of a building can go. State scope.")
    builders = sorted({b for bs in prods.values() for b in bs})
    for b in builders:
        sb = short(b)
        s.open(f"ea_build_grow_{sb}")
        s.line("is_incorporated = yes")
        s.line(f"has_building = {b}")
        s.line(f"NOT = {{ has_variable = ea_bcd_{sb} }}")
        s.line(f"can_construct_building = {b}")
        s.line(
            f"any_scope_building = {{ is_building_type = {b} occupancy >= {STAFFED_OCCUPANCY} weekly_profit > 0 }}"
        )
        s.close()
        s.open(f"ea_build_new_{sb}")
        s.line("is_incorporated = yes")
        s.line(f"NOT = {{ has_building = {b} }}")
        s.line(f"NOT = {{ has_variable = ea_bcd_{sb} }}")
        s.line(f"can_construct_building = {b}")
        s.close()
    for g in LOCAL_BUILD_GOODS:
        for b in prods.get(g, []):
            sb = short(b)
            s.open(f"ea_build_local_{sb}")
            s.line("is_incorporated = yes")
            s.line(f"NOT = {{ has_variable = ea_bcd_{sb} }}")
            s.line(f"can_construct_building = {b}")
            s.line(
                f"sg:{g} = {{ OR = {{ state_goods_has_local_goods_shortage = yes "
                f"state_goods_pricier > {BUILD_PRICIER} }} }}"
            )
            s.close()
    return HEADER + s.text()


def _upgrade_options(tables: dict, group: Group) -> list[tuple[str, list[tuple[str, list[str]]]]]:
    """For each current method, the better methods best first, with the goods to check."""
    found = []
    for current in group.methods:
        targets = [m for m in group.methods if better(group, m, current)]
        if targets:
            found.append((current, [(t, new_inputs(tables, t, current)) for t in best_first(group, targets)]))
    return found


# --------------------------------------------------------------------------
# Effects


def _log(s: Script, message: str) -> None:
    s.line(f'if = {{ limit = {{ owner = {{ has_variable = ea_verbose }} }} debug_log = "{message}" }}')


def write_effects(tables: dict, managed: dict[str, str], prods: dict[str, list[str]]) -> str:
    s = Script()
    upgradable = []

    s.line("# Per building: step back where an input the mod brought in runs short,")
    s.line("# and upgrade where better methods' inputs are available. State scope.")
    for b, cat in managed.items():
        sb = short(b)
        groups = [g for g in building_groups(b, tables) if g.kind != "skip"]
        if not groups:
            continue
        # Step back.
        s.open(f"ea_revert_{sb}")
        for group in groups:
            base = group.methods[0]
            first_current = True  # one block per current method, chained: only one runs
            for i, current in enumerate(group.methods):
                culprits = new_inputs(tables, current, base)
                if i == 0 or not culprits:
                    continue
                s.open("if" if first_current else "else_if")
                first_current = False
                s.open("limit")
                s.line(f"NOT = {{ {hands_off(group)} = yes }}")
                s.line(f"has_variable = {record_var(group)}")
                s.line(f"var:{record_var(group)} = {i}")
                s.line(pm_active(b, current))
                s.line("OR = { " + " ".join(f"ea_bad_{g} = yes" for g in culprits) + " }")
                s.close()
                s.open("if")
                s.line(f"limit = {{ has_variable = {strike_var(group)} }}")
                lower = best_first(group, group.methods[:i])
                if base in lower:
                    lower.remove(base)
                first = True
                for target in lower:
                    needs = new_inputs(tables, target, base)
                    checks = " ".join([pm_can(b, target)] + [f"NOT = {{ ea_bad_{g} = yes }}" for g in needs])
                    s.open("if" if first else "else_if")
                    s.line(f"limit = {{ {checks} }}")
                    s.line(pm_set(b, target))
                    s.line(f"set_variable = {{ name = {record_var(group)} value = {group.methods.index(target)} }}")
                    s.close()
                    first = False
                s.open("if" if first else "else_if")
                s.line(f"limit = {{ {pm_can(b, base)} }}")
                s.line(pm_set(b, base))
                s.line(f"set_variable = {{ name = {record_var(group)} value = 0 }}")
                s.close()
                s.line(f"remove_variable = {strike_var(group)}")
                s.line(f"set_variable = {{ name = ea_cd_{sb} value = 1 days = {REVERT_COOLDOWN_DAYS} }}")
                _log(s, f"Economy Autopilot: stepped back {current} ({b}), an input ran short")
                s.close()
                s.open("else")
                s.line(f"set_variable = {{ name = {strike_var(group)} value = 1 days = {STRIKE_DAYS} }}")
                s.close()
                s.close()
        s.close()

        # Upgrade.
        if not any(_upgrade_options(tables, g) for g in groups):
            continue
        upgradable.append((b, cat))
        s.open(f"ea_upgrade_{sb}")
        for group in groups:
            options = _upgrade_options(tables, group)
            if not options:
                continue
            s.open("if")
            s.line(f"limit = {{ NOT = {{ {hands_off(group)} = yes }} }}")
            first_current = True
            for current, targets in options:
                s.open("if" if first_current else "else_if")
                s.line(f"limit = {{ {pm_active(b, current)} }}")
                first = True
                for target, needs in targets:
                    checks = " ".join([pm_can(b, target)] + [f"ea_ok_{g} = yes" for g in needs])
                    s.open("if" if first else "else_if")
                    s.line(f"limit = {{ {checks} }}")
                    s.line(pm_set(b, target))
                    s.line(f"set_variable = {{ name = {record_var(group)} value = {group.methods.index(target)} }}")
                    _log(s, f"Economy Autopilot: {b} {current} -> {target}")
                    s.close()
                    first = False
                s.close()
                first_current = False
            s.close()
        s.line(f"set_variable = {{ name = ea_cd_{sb} value = 1 days = {UPGRADE_COOLDOWN_DAYS} }}")
        s.close()
    s.line()

    s.line("# Country scope: step back where needed (monthly), then upgrade (monthly and on new tech).")
    s.open("ea_revert_state")
    for b, cat in managed.items():
        if any(g.kind != "skip" for g in building_groups(b, tables)):
            s.line(f"if = {{ limit = {{ has_building = {b} owner = {{ ea_manage_{cat} = yes }} }} ea_revert_{short(b)} = yes }}")
    s.close()
    s.open("ea_revert_pass")
    s.line("every_scope_state = { ea_revert_state = yes }")
    s.close()
    s.open("ea_upgrade_pass")
    for b, _cat in upgradable:
        for _ in range(UPGRADES_PER_TYPE_PER_PASS):
            s.line(
                f"random_scope_state = {{ limit = {{ ea_can_upgrade_{short(b)} = yes }} ea_upgrade_{short(b)} = yes }}"
            )
    s.close()
    s.line()

    s.line("# Auto-build. State scope: queue one level and count it.")
    builders = sorted({b for bs in prods.values() for b in bs})
    for b in builders:
        sb = short(b)
        s.open(f"ea_queue_{sb}")
        s.open("if")
        s.line("limit = { owner = { has_variable = ea_fund_private } }")
        s.line(f"start_privately_funded_building_construction = {b}")
        s.close()
        s.open("else")
        s.line(f"start_building_construction = {b}")
        s.close()
        s.line(f"set_variable = {{ name = ea_bcd_{sb} value = 1 days = {BUILD_STATE_COOLDOWN_DAYS} }}")
        s.line("owner = { change_variable = { name = ea_built add = 1 } }")
        _log(s, f"Economy Autopilot: queued {b}")
        s.close()

    s.line()
    s.line("# Country scope: build for one short good. Grow a staffed, profitable")
    s.line("# building first; otherwise start one in a state that has none.")
    for g, bs in sorted(prods.items()):
        if tables["goods"][g]["local"]:
            continue
        s.open(f"ea_build_{g}")
        s.open("if")
        s.line(f"limit = {{ ea_build_room = yes NOT = {{ has_variable = ea_gdone_{g} }} }}")
        first = True
        for tier in ("grow", "new"):
            for b in bs:
                cat = managed[b]
                s.open("if" if first else "else_if")
                s.line(f"limit = {{ ea_manage_{cat} = yes any_scope_state = {{ ea_build_{tier}_{short(b)} = yes }} }}")
                s.line(f"random_scope_state = {{ limit = {{ ea_build_{tier}_{short(b)} = yes }} ea_queue_{short(b)} = yes }}")
                s.line(f"set_variable = {{ name = ea_gdone_{g} value = 1 days = {GOOD_DONE_DAYS} }}")
                s.close()
                first = False
        s.close()
        s.close()

    s.open("ea_build_pass")
    traded = [g for g in sorted(prods) if not tables["goods"][g]["local"]]
    s.line("# Goods far above base price first, then the rest that are short.")
    for g in traded:
        s.line(f"if = {{ limit = {{ ea_severe_{g} = yes }} ea_build_{g} = yes }}")
    for g in traded:
        s.line(f"if = {{ limit = {{ ea_short_{g} = yes }} ea_build_{g} = yes }}")
    s.line("# Local goods (priced per state): build where the state is short.")
    for g in LOCAL_BUILD_GOODS:
        for b in prods.get(g, []):
            cat = managed[b]
            sb = short(b)
            s.line(
                f"if = {{ limit = {{ ea_build_room = yes ea_manage_{cat} = yes any_scope_state = {{ ea_build_local_{sb} = yes }} }} "
                f"random_scope_state = {{ limit = {{ ea_build_local_{sb} = yes }} ea_queue_{sb} = yes }} }}"
            )
    s.close()

    s.line()
    s.line("# State scope: forget every method record (decision 'release my changes').")
    s.open("ea_clear_records")
    for b in managed:
        for group in building_groups(b, tables):
            if group.kind != "skip":
                s.line(f"remove_variable = {record_var(group)}")
                s.line(f"remove_variable = {strike_var(group)}")
        if any(g.kind != "skip" for g in building_groups(b, tables)):
            s.line(f"remove_variable = ea_cd_{short(b)}")
    s.close()
    return HEADER + s.text()


# --------------------------------------------------------------------------
# Settings decisions


@dataclass
class Choice:
    """One decision: shown when `shown` holds, sets the variables in `then`."""

    key: str
    shown: list[str]
    then: list[str]
    en: tuple[str, str]
    zh: tuple[str, str]
    is_global: bool = False


def _toggle(name: str, var: str, default_on: bool, en: tuple, zh: tuple, is_global: bool = False) -> list[Choice]:
    """Two decisions; the one shown says what taking it does."""
    has = f"has_global_variable = {var}" if is_global else f"has_variable = {var}"
    setv = f"set_global_variable = {{ name = {var} value = 1 }}" if is_global else f"set_variable = {{ name = {var} value = 1 }}"
    remv = f"remove_global_variable = {var}" if is_global else f"remove_variable = {var}"
    # var present means: off (for default-on settings) or on (for default-off).
    turn_off_when, turn_on_when = (f"NOT = {{ {has} }}", has) if default_on else (has, f"NOT = {{ {has} }}")
    off_effect, on_effect = (setv, remv) if default_on else (remv, setv)
    return [
        Choice(f"ea_dec_{name}_off", [turn_off_when], [off_effect], en[0], zh[0], is_global),
        Choice(f"ea_dec_{name}_on", [turn_on_when], [on_effect], en[1], zh[1], is_global),
    ]


def _cycle(name: str, values: list[str], default: str, labels_en: dict, labels_zh: dict, what_en: str, what_zh: str) -> list[Choice]:
    """Decisions that step a three-way setting to its next value."""
    def has(v: str) -> str:
        return "" if v == default else f"has_variable = ea_{name}_{v}"

    def state(v: str) -> list[str]:
        if v == default:
            return [f"NOT = {{ has_variable = ea_{name}_{o} }}" for o in values if o != default]
        return [has(v)]

    out = []
    for i, v in enumerate(values):
        nxt = values[(i + 1) % len(values)]
        then = [f"remove_variable = ea_{name}_{o}" for o in values if o != default]
        if nxt != default:
            then.append(f"set_variable = {{ name = ea_{name}_{nxt} value = 1 }}")
        out.append(
            Choice(
                f"ea_dec_{name}_{v}",
                state(v),
                then,
                (
                    f"Economy Autopilot: {what_en} {labels_en[v]}, change to {labels_en[nxt]}",
                    f"{what_en.capitalize()} is now {labels_en[v]}. Take this to change it to {labels_en[nxt]}.",
                ),
                (
                    f"经济自动驾驶：{what_zh}{labels_zh[v]}，改为{labels_zh[nxt]}",
                    f"当前{what_zh}为{labels_zh[v]}。选择此项改为{labels_zh[nxt]}。",
                ),
            )
        )
    return out


def settings_choices() -> list[Choice]:
    c: list[Choice] = []
    c += _toggle(
        "upgrades", "ea_upgrades_off", True,
        (("Economy Autopilot: turn off smart upgrades",
          "Smart upgrades are on: buildings move to better production methods where the inputs are available, and step back if an input runs short. Take this to stop."),
         ("Economy Autopilot: turn on smart upgrades",
          "Smart upgrades are off. Take this to let the mod move buildings to better production methods where the inputs are available.")),
        (("经济自动驾驶：关闭智能升级", "智能升级已开启：在原料充足的州，建筑会切换到更好的生产方式；原料短缺时会退回。选择此项关闭。"),
         ("经济自动驾驶：开启智能升级", "智能升级已关闭。选择此项后，在原料充足的州，建筑会切换到更好的生产方式。")),
    )
    c += _toggle(
        "build", "ea_build_off", True,
        (("Economy Autopilot: turn off auto-build",
          "Auto-build is on: each month the mod queues new building levels for goods your market is short of. Take this to stop."),
         ("Economy Autopilot: turn on auto-build",
          "Auto-build is off. Take this to let the mod queue new building levels for goods your market is short of.")),
        (("经济自动驾驶：关闭自动建造", "自动建造已开启：每月为市场短缺的商品排队建造新的建筑等级。选择此项关闭。"),
         ("经济自动驾驶：开启自动建造", "自动建造已关闭。选择此项后，每月为市场短缺的商品排队建造新的建筑等级。")),
    )
    names = {
        "factories": ("factories", "工厂"),
        "farms": ("farms, plantations and ranches", "农场、种植园和牧场"),
        "resources": ("mines, logging, fishing and oil", "矿场、伐木场、渔场和油井"),
        "infrastructure": ("railways, ports and power plants", "铁路、港口和发电厂"),
    }
    for cat, (en, zh) in names.items():
        c += _toggle(
            f"skip_{cat}", f"ea_skip_{cat}", True,
            ((f"Economy Autopilot: stop managing {en}", f"The mod manages {en}. Take this to leave them to you."),
             (f"Economy Autopilot: manage {en}", f"The mod leaves {en} to you. Take this to let it manage them.")),
            ((f"经济自动驾驶：停止管理{zh}", f"本模组正在管理{zh}。选择此项交还给你。"),
             (f"经济自动驾驶：管理{zh}", f"本模组不管理{zh}。选择此项让它接管。")),
        )
    c += _cycle(
        "queue", ["13", "26", "52"], "26",
        {"13": "13 weeks", "26": "26 weeks", "52": "52 weeks"},
        {"13": "13周", "26": "26周", "52": "52周"},
        "the construction queue limit is", "建造队列上限",
    )
    c += _cycle(
        "rate", ["1", "3", "6"], "3",
        {"1": "1 level a month", "3": "3 levels a month", "6": "6 levels a month"},
        {"1": "每月1级", "3": "每月3级", "6": "每月6级"},
        "auto-build is limited to", "自动建造速度",
    )
    c += _toggle(
        "fund", "ea_fund_private", False,
        (("Economy Autopilot: pay for auto-build from the government",
          "Auto-build uses the investment pool. Take this to have the government pay instead."),
         ("Economy Autopilot: pay for auto-build from the investment pool",
          "Auto-build is paid by the government. Take this to use the investment pool instead.")),
        (("经济自动驾驶：自动建造改由政府出资", "自动建造目前使用投资池。选择此项改由政府出资。"),
         ("经济自动驾驶：自动建造改由投资池出资", "自动建造目前由政府出资。选择此项改用投资池。")),
    )
    c += _toggle(
        "protect", "ea_protect_off", True,
        (("Economy Autopilot: let it change methods I set by hand",
          "The mod leaves a production method alone once you change it by hand. Take this to let it manage those too."),
         ("Economy Autopilot: protect methods I set by hand",
          "The mod also changes production methods you set by hand. Take this to make it leave them alone.")),
        (("经济自动驾驶：允许修改我手动设置的生产方式", "你手动更改过的生产方式，本模组不会再动。选择此项让它也管理这些。"),
         ("经济自动驾驶：保护我手动设置的生产方式", "本模组目前也会修改你手动设置的生产方式。选择此项让它不再修改。")),
    )
    c += _toggle(
        "verbose", "ea_verbose", False,
        (("Economy Autopilot: stop writing its log",
          "Each change is written to the game's debug log. Take this to stop."),
         ("Economy Autopilot: write each change to the debug log",
          "Take this to write every switch and queued level to the game's debug log, for testing.")),
        (("经济自动驾驶：停止写日志", "每次更改都会写入游戏的调试日志。选择此项停止。"),
         ("经济自动驾驶：把每次更改写入调试日志", "选择此项后，每次切换和排队建造都会写入游戏的调试日志，便于测试。")),
    )
    c += _toggle(
        "ai", "ea_ai_on", False,
        (("Economy Autopilot: stop running for AI countries",
          "The mod also runs for every AI country. Take this to run it for players only."),
         ("Economy Autopilot: also run for AI countries",
          "The mod runs for players only. Take this to run it for every AI country too, with the default settings.")),
        (("经济自动驾驶：不再为AI国家运行", "本模组目前也为所有AI国家运行。选择此项只为玩家运行。"),
         ("经济自动驾驶：也为AI国家运行", "本模组只为玩家运行。选择此项后也会以默认设置为所有AI国家运行。")),
        is_global=True,
    )
    c.append(
        Choice(
            "ea_dec_release",
            [],
            ["every_scope_state = { ea_clear_records = yes }"],
            ("Economy Autopilot: forget my manual method changes",
             "The mod treats every production method as its own again, including ones you set by hand, and clears its waiting periods."),
            ("经济自动驾驶：忘记我手动更改的生产方式",
             "本模组将重新接管所有生产方式（包括你手动设置的），并清除等待期。"),
        )
    )
    return c


def write_decisions(choices: list[Choice]) -> str:
    s = Script()
    for ch in choices:
        s.open(ch.key)
        s.open("is_shown")
        s.line("is_player = yes")
        for cond in ch.shown:
            s.line(cond)
        s.close()
        s.open("possible")
        s.line("always = yes")
        s.close()
        s.open("when_taken")
        for eff in ch.then:
            s.line(eff)
        s.close()
        s.line("ai_chance = { value = 0 }")  # a script value in 1.15, not { base = N }
        s.close()
    return HEADER + s.text()


def _yml_escape(text: str) -> str:
    return text.replace('"', '\\"')


def write_loc(choices: list[Choice], lang: str) -> str:
    head = "l_english:" if lang == "english" else "l_simp_chinese:"
    lines = [BOM + head, " # Generated by tools/gen_mod.py. Do not edit by hand."]
    for ch in choices:
        name, desc = ch.en if lang == "english" else ch.zh
        lines.append(f' {ch.key}: "{_yml_escape(name)}"')
        lines.append(f' {ch.key}_desc: "{_yml_escape(desc)}"')
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------
# Human-readable rules


def write_rules_doc(tables: dict, managed: dict[str, str], prods: dict[str, list[str]]) -> str:
    out = [
        "# Upgrade and build rules (generated)",
        "",
        "Generated by `tools/gen_mod.py` from `data/tables.json`. For each building the",
        "mod manages: which method groups it upgrades, in what order, and why it",
        "leaves the others alone. Value is outputs minus inputs at base prices,",
        f"minus a rough wage bill of {WAGE_PER_WORKER} a worker, per level per week. A",
        "method is an upgrade only if it comes later in the game's list and (for",
        "groups that make goods) adds value. \"Checks\" are the inputs",
        f"that must cost at most {int(UPGRADE_MAX_PRICIER * 100)}% above base, with no shortage and some supply.",
        "",
    ]
    for b, cat in managed.items():
        out.append(f"## {b} ({cat})")
        out.append("")
        for group in building_groups(b, tables):
            if group.kind == "skip":
                out.append(f"- `{group.key}`: left alone, {group.reason}.")
                continue
            parts = []
            for m in group.methods:
                label = f"`{m}`"
                if group.kind == "scored":
                    label += f" ({group.scores[m]:.0f})"
                needs = new_inputs(tables, m, group.methods[0])
                if needs:
                    label += " checks " + ", ".join(needs)
                parts.append(label)
            kind = "ladder (later is better)" if group.kind == "ladder" else "by value"
            out.append(f"- `{group.key}`, {kind}: " + " → ".join(parts))
        out.append("")
    out.append("## Auto-build: which building it builds for each good")
    out.append("")
    for g, bs in sorted(prods.items()):
        where = "per state (local good)" if tables["goods"][g]["local"] else "market-wide"
        if tables["goods"][g]["local"] and g not in LOCAL_BUILD_GOODS:
            where = "not built for"
        out.append(f"- {g} ({where}): " + ", ".join(f"`{b}`" for b in bs))
    return "\n".join(out) + "\n"


# --------------------------------------------------------------------------


def outputs(tables: dict) -> dict[Path, str]:
    managed = managed_buildings(tables)
    prods = producers(tables, managed)
    choices = settings_choices()
    return {
        MOD / "common/scripted_triggers/ea_generated_triggers.txt": BOM + write_triggers(tables, managed, prods),
        MOD / "common/scripted_effects/ea_generated_effects.txt": BOM + write_effects(tables, managed, prods),
        MOD / "common/decisions/ea_settings_decisions.txt": BOM + write_decisions(choices),
        MOD / "localization/english/ea_generated_l_english.yml": write_loc(choices, "english"),
        MOD / "localization/simp_chinese/ea_generated_l_simp_chinese.yml": write_loc(choices, "simp_chinese"),
        ROOT / "docs/upgrade_rules.md": write_rules_doc(tables, managed, prods),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="fail if a generated file is out of date")
    parser.add_argument("--tables", type=Path, default=TABLES)
    args = parser.parse_args(argv)
    stale = []
    for path, text in outputs(load_tables(args.tables)).items():
        old = path.read_text(encoding="utf-8") if path.exists() else None
        if old == text:
            continue
        if args.check:
            stale.append(path)
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        print(f"wrote {path.relative_to(ROOT)}")
    if stale:
        for path in stale:
            print(f"out of date: {path.relative_to(ROOT)} (run python3 tools/gen_mod.py)", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
