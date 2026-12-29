"""Generate Economy Autopilot's per-building script from data/tables.json.

Victoria 3's effects take building and production method keys literally, so
the mod needs one branch per building type and method. This script writes
those branches, plus the settings decision, its window and their text, so nothing is
typed by hand twice:

    mod/economy_autopilot/common/scripted_triggers/ea_generated_triggers.txt
    mod/economy_autopilot/common/scripted_effects/ea_generated_effects.txt
    mod/economy_autopilot/common/decisions/ea_settings_decisions.txt
    mod/economy_autopilot/events/ea_settings_events.txt
    mod/economy_autopilot/localization/english/ea_generated_l_english.yml
    mod/economy_autopilot/localization/simp_chinese/ea_generated_l_simp_chinese.yml
    mod/economy_autopilot/localization/<language>/ea_generated_l_<language>.yml
        for each language in TRANSLATED_LANGS, from data/translations/<language>.json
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
PICTURES = ROOT / "data" / "event_pictures.json"
TRANSLATIONS = ROOT / "data" / "translations"
MOD = ROOT / "mod" / "economy_autopilot"

BOM = "\ufeff"

# Price rules, as a fraction above the good's base price.
UPGRADE_MAX_PRICIER = 0.35  # a new input may cost at most this much above base
REVERT_PRICIER = 0.40  # an input this much above base counts as running short
BUILD_PRICIER = 0.25  # a good this much above base is short enough to build for
SEVERE_PRICIER = 0.50  # these goods are built for first

UPGRADE_COOLDOWN_DAYS = 180  # leave a building alone this long after a switch
REVERT_COOLDOWN_DAYS = 360  # and this long after stepping back
STRIKE_DAYS = 75  # an input must be short on two checks within this window
BUILD_STATE_COOLDOWN_DAYS = 120  # one queued level per building type and state
GOOD_DONE_DAYS = 25  # one queued level per good per monthly pass
UPGRADES_PER_TYPE_PER_PASS = 2  # states switched per building type per pass
STAFFED_OCCUPANCY = 0.8  # an existing building this full and profitable grows first
DEBUG_LOG = False  # True writes each change to the game's debug log, for test builds; False for releases
WAGE_PER_WORKER = 0.05  # rough weekly wage, so methods that free workers rank higher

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
# Government administration has its own switch (bureaucracy top-up); smart
# upgrades manage its paperwork methods, and ea_build_bureaucracy builds it.
BUREAUCRACY_BUILDING = "building_government_administration"
# The construction sector has its own category; ea_build_construction adds
# levels while the construction queue stays long.
CONSTRUCTION_BUILDING = "building_construction_sector"
# Universities have their own category; ea_build_university adds levels.
UNIVERSITY_BUILDING = "building_university"

# Local goods are priced per state; build their producers state by state.
LOCAL_BUILD_GOODS = ("transportation", "electricity")

# Cheaper government goods (a setting, off by default): keep growing staffed,
# profitable producers of the goods the government buys until the price is
# this far below base. The goods come from these buildings' methods.
GOVERNMENT_BUILDINGS = (
    "building_construction_sector",
    "building_government_administration",
    "building_university",
    "building_railway",
    "building_port",
    "building_power_plant",
)
PUSH_TARGETS = {"mild": 0.10, "strong": 0.25}  # fraction below base to aim for
PUSH_OCCUPANCY = 0.9  # a producer this full and profitable may grow for the push
PUSH_DONE_DAYS = 25  # one push level per monthly pass

# Construction sector: levels allowed for the country's size, about one per
# million people. (population below, levels); no cap from the last bound up.
CS_POP_BANDS = (
    (2_000_000, 2),
    (5_000_000, 4),
    (10_000_000, 8),
    (20_000_000, 15),
    (40_000_000, 30),
    (80_000_000, 50),
)
# Universities on the Mild pace: levels allowed, about millions of people
# times literacy, at least 1. Population and literacy are read in bands; each
# band uses its middle values.
UNI_POP_BANDS_M = (0, 1, 2, 3, 5, 7, 10, 12, 15, 20, 30, 50, 75, 100, 150, 200, 300, 400)
UNI_TOP_POP_M = 500  # middle value used above the last bound
UNI_LITERACY_STEP = 0.1

# The rest of the rule (two monthly checks in a row, recent levels counted for
# 180 days) is hand-written in ea_effects.txt, ea_build_construction.

# Goods whose price jumps in a war. While at war the mod only grows existing,
# staffed, profitable producers of these; it starts no new ones, which would
# be finished after the war and lose money.
MILITARY_GOODS = ("ammunition", "artillery", "small_arms")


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
    if building == BUREAUCRACY_BUILDING:
        return "bureaucracy"
    if building == CONSTRUCTION_BUILDING:
        return "construction"
    if building == UNIVERSITY_BUILDING:
        return "universities"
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
    if not any(pms[m]["unlocking_technologies"] for m in methods):
        group.reason = "no method needs a technology, so it's a choice, not an upgrade"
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


def tech_checks(building: str, tables: dict) -> list[str]:
    """The owner has researched every technology the building needs.

    can_construct_building doesn't check technology, so without these lines
    the mod could queue a building its owner can't build yet.
    """
    return [f"owner = {{ has_technology_researched = {t} }}" for t in tables["buildings"][building]["unlocking_technologies"]]


def pm_allowed(building: str, method: str, tables: dict) -> str:
    """The game's check, plus the method's technologies and banning laws.

    can_construct_building turned out not to check technology, so the mod
    doesn't rely on can_activate_production_method to check technology or laws
    either. The words stay in one line so they land in the same block.
    """
    info = tables["production_methods"][method]
    checks = [pm_can(building, method)]
    checks += [f"owner = {{ has_technology_researched = {t} }}" for t in info["unlocking_technologies"]]
    checks += [f"owner = {{ NOT = {{ has_law = law_type:{law} }} }}" for law in info["disallowing_laws"]]
    return " ".join(checks)


def base_method(building: str, tables: dict) -> str:
    """The first method of the building's first group, which a new building runs."""
    first = tables["buildings"][building]["production_method_groups"][0]
    return tables["production_method_groups"][first]["production_methods"][0]


def base_inputs(building: str, tables: dict) -> list[str]:
    """Traded goods a new building of this type consumes."""
    return new_inputs(tables, base_method(building, tables), None)


def rival_producers(building: str, prods: dict[str, list[str]]) -> list[str]:
    """Other managed buildings that make one of the goods this building is built for."""
    return sorted({b for bs in prods.values() if building in bs for b in bs} - {building})


def government_goods(tables: dict, prods: dict[str, list[str]]) -> dict[str, list[list[str]]]:
    """Traded goods the government's own buildings consume, with the technologies of each use.

    Good -> one technology list per method that uses it (the building's
    technologies plus the method's). Ordered by the most one level of a
    government building spends on the good per week at base prices, most
    first, so construction goods come before the rest. Goods the mod has
    no producer for, and local goods, are left out.
    """
    uses: dict[str, list[list[str]]] = {}
    weight: dict[str, float] = {}
    goods = tables["goods"]
    for b in GOVERNMENT_BUILDINGS:
        btechs = tables["buildings"][b]["unlocking_technologies"]
        for gk in tables["buildings"][b]["production_method_groups"]:
            for m in tables["production_method_groups"][gk]["production_methods"]:
                info = tables["production_methods"][m]
                for g, n in info["inputs"].items():
                    if n <= 0 or g not in goods or goods[g]["local"] or not goods[g]["tradeable"] or g not in prods:
                        continue
                    techs = sorted(set(btechs) | set(info["unlocking_technologies"]))
                    if techs not in uses.setdefault(g, []):
                        uses[g].append(techs)
                    weight[g] = max(weight.get(g, 0.0), goods[g]["cost"] * n)
    return {g: uses[g] for g in sorted(uses, key=lambda g: (-weight[g], g))}


def construction_methods(tables: dict) -> list[tuple[str, list[str], list[str]]]:
    """(method, technologies, traded inputs) of the construction sector's base methods, best last."""
    first = tables["buildings"][CONSTRUCTION_BUILDING]["production_method_groups"][0]
    out = []
    for m in tables["production_method_groups"][first]["production_methods"]:
        info = tables["production_methods"][m]
        ins = [g for g in new_inputs(tables, m, None) if not tables["goods"][g]["local"]]
        out.append((m, info["unlocking_technologies"], ins))
    return out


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
    for bs in prods.values():
        for b in bs:
            used_goods.update(base_inputs(b, tables))
    for _m, _techs, ins in construction_methods(tables):
        used_goods.update(ins)

    s.line("# Goods. State scope: ea_ok_X (fine to start using more), ea_bad_X (running short).")
    s.line("# Country or state scope: ea_short_X (worth building more of).")
    for g in sorted(used_goods | set(prods)):
        if goods[g]["local"]:
            ok = (
                f"sg:{g} = {{ state_goods_has_local_goods_shortage = no "
                f"state_goods_pricier <= {UPGRADE_MAX_PRICIER} state_goods_production > 0 }}"
            )
            bad = (
                f"sg:{g} = {{ OR = {{ state_goods_has_local_goods_shortage = yes "
                f"state_goods_pricier > {REVERT_PRICIER} }} }}"
            )
        else:
            ok = (
                f"market = {{ mg:{g} = {{ market_goods_has_goods_shortage = no "
                f"market_goods_pricier <= {UPGRADE_MAX_PRICIER} market_goods_sell_orders > 0 }} }}"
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
            # method the mod last set; the mod then leaves it alone for good.
            s.open(hands_off(group))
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
                    checks = " ".join([pm_allowed(b, target, tables)] + [f"ea_ok_{g} = yes" for g in needs])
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
        for check in tech_checks(b, tables):
            s.line(check)
        s.line(f"can_construct_building = {b}")
        s.line(
            f"any_scope_building = {{ is_building_type = {b} occupancy >= {STAFFED_OCCUPANCY} weekly_profit > 0 }}"
        )
        s.close()
        s.open(f"ea_build_new_{sb}")
        s.line("is_incorporated = yes")
        s.line(f"NOT = {{ has_building = {b} }}")
        # A state that already has another building for the same good grows
        # that one when it pays; a second kind would split the state's land.
        for rival in rival_producers(b, prods):
            s.line(f"NOT = {{ has_building = {rival} }}")
        # Its own inputs must be available, or it competes for the short input
        # that made the good expensive in the first place.
        for g in base_inputs(b, tables):
            s.line(f"NOT = {{ ea_bad_{g} = yes }}")
        s.line(f"NOT = {{ has_variable = ea_bcd_{sb} }}")
        for check in tech_checks(b, tables):
            s.line(check)
        s.line(f"can_construct_building = {b}")
        s.close()
    for g in LOCAL_BUILD_GOODS:
        for b in prods.get(g, []):
            sb = short(b)
            s.open(f"ea_build_local_{sb}")
            s.line("is_incorporated = yes")
            for g2 in base_inputs(b, tables):
                s.line(f"NOT = {{ ea_bad_{g2} = yes }}")
            s.line(f"NOT = {{ has_variable = ea_bcd_{sb} }}")
            for check in tech_checks(b, tables):
                s.line(check)
            s.line(f"can_construct_building = {b}")
            s.line(
                f"sg:{g} = {{ OR = {{ state_goods_has_local_goods_shortage = yes "
                f"state_goods_pricier > {BUILD_PRICIER} }} }}"
            )
            s.close()
    s.line()
    _write_push_triggers(s, tables, managed, prods)
    s.line()
    _write_construction_triggers(s, tables)
    s.line()
    _write_university_triggers(s)
    return HEADER + s.text()


def university_cap(pop_low_m: float, pop_high_m: float | None, lit_low: float) -> int:
    """Levels allowed for one population and literacy band, from its middle values."""
    pop_mid = UNI_TOP_POP_M if pop_high_m is None else (pop_low_m + pop_high_m) / 2
    lit_mid = lit_low + UNI_LITERACY_STEP / 2
    return max(1, round(pop_mid * lit_mid))


def _write_university_triggers(s: "Script") -> None:
    s.line("# Universities, Mild pace. Country scope: under about millions of people times")
    s.line("# literacy in university levels. Only one can be queued at a time, so finished")
    s.line("# levels are all this needs to count.")
    uni = f"bt:{UNIVERSITY_BUILDING}"
    s.open("ea_uni_under_cap")
    s.open("OR")
    bounds = list(UNI_POP_BANDS_M) + [None]
    steps = round(1 / UNI_LITERACY_STEP)
    for low, high in zip(bounds[:-1], bounds[1:]):
        for i in range(steps):
            lit_low = round(i * UNI_LITERACY_STEP, 2)
            parts = []
            if low:
                parts.append(f"total_population >= {int(low * 1_000_000)}")
            if high is not None:
                parts.append(f"total_population < {int(high * 1_000_000)}")
            if i:
                parts.append(f"literacy_rate >= {lit_low}")
            if i < steps - 1:
                parts.append(f"literacy_rate < {round(lit_low + UNI_LITERACY_STEP, 2)}")
            cap = university_cap(low, high, lit_low)
            parts.append(f"country_has_building_type_levels = {{ target = {uni} value < {cap} }}")
            s.line("AND = { " + " ".join(parts) + " }")
    s.close()
    s.close()


def _write_push_triggers(s: "Script", tables: dict, managed: dict[str, str], prods: dict[str, list[str]]) -> None:
    s.line("# Cheaper government goods. Country scope: ea_push_uses_X (a method the")
    s.line("# government's buildings can run uses X), ea_push_price_X (above the target")
    s.line("# for the current setting). State scope: ea_push_grow_B (a staffed, profitable")
    s.line("# building of type B may take one more level).")
    for g, uses in government_goods(tables, prods).items():
        s.open(f"ea_push_uses_{g}")
        s.open("OR")
        for techs in uses:
            if techs:
                s.line("AND = { " + " ".join(f"has_technology_researched = {t}" for t in techs) + " }")
            else:
                s.line("always = yes")
        s.close()
        s.close()
        s.open(f"ea_push_price_{g}")
        s.line(f"market = {{ mg:{g} = {{ market_goods_has_goods_shortage = no }} }}")
        s.open("OR")
        for name, target in PUSH_TARGETS.items():
            s.line(f"AND = {{ has_variable = ea_push_{name} market = {{ mg:{g} = {{ market_goods_cheaper < {target} }} }} }}")
        s.close()
        s.close()
    for b in sorted({b for g in government_goods(tables, prods) for b in prods[g]}):
        sb = short(b)
        s.open(f"ea_push_grow_{sb}")
        s.line("is_incorporated = yes")
        s.line(f"has_building = {b}")
        s.line(f"NOT = {{ has_variable = ea_bcd_{sb} }}")
        for check in tech_checks(b, tables):
            s.line(check)
        s.line(f"can_construct_building = {b}")
        s.line(f"any_scope_building = {{ is_building_type = {b} occupancy >= {PUSH_OCCUPANCY} weekly_profit > 0 }}")
        s.close()


def _write_construction_triggers(s: "Script", tables: dict) -> None:
    s.line("# Construction sector. Country scope. Under the cap for the country's size,")
    s.line("# counting the levels the mod queued recently (var:ea_cs_recent), which may")
    s.line("# still be under construction.")
    cs = f"bt:{CONSTRUCTION_BUILDING}"
    s.open("ea_cs_under_cap")
    s.open("OR")
    s.line(f"total_population >= {CS_POP_BANDS[-1][0]}")
    lower = 0
    for bound, cap in CS_POP_BANDS:
        s.open("AND")
        if lower:
            s.line(f"total_population >= {lower}")
        s.line(f"total_population < {bound}")
        s.open("OR")
        s.line(f"AND = {{ NOT = {{ has_variable = ea_cs_recent }} "
               f"country_has_building_type_levels = {{ target = {cs} value < {cap} }} }}")
        for recent in range(cap):
            s.line(f"AND = {{ has_variable = ea_cs_recent var:ea_cs_recent = {recent} "
                   f"country_has_building_type_levels = {{ target = {cs} value < {cap - recent} }} }}")
        s.close()
        s.close()
        lower = bound
    s.close()
    s.close()
    s.line("# The inputs of the best construction method researched are not running short.")
    methods = construction_methods(tables)
    s.open("ea_cs_inputs_ok")
    s.open("OR")
    for i, (m, techs, ins) in enumerate(methods):
        better_techs = [t for _m, ts, _i in methods[i + 1:] for t in ts]
        parts = [f"has_technology_researched = {t}" for t in techs]
        if better_techs:
            parts.append("NOT = { OR = { " + " ".join(f"has_technology_researched = {t}" for t in better_techs) + " } }")
        parts += [f"NOT = {{ ea_bad_{g} = yes }}" for g in ins]
        s.line(f"AND = {{ {' '.join(parts) or 'always = yes'} }}  # {m}")
    s.close()
    s.close()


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


LOG_MESSAGES = {
    "money_pause": "auto-build paused for money",
    "money_income": "  money check: weekly balance is negative and gold covers less than a year of it",
    "money_loans": "  money check: taking loans",
    "money_default": "  money check: in default",
    "cs_queue_short": "construction sector: everything fits in the government queue limit, no new level needed",
    "cs_build_off": "construction sector: skipped, auto-build is off or the construction sector is left to you",
    "cs_money": "construction sector: skipped for money",
    "cs_no_state": "construction sector: no state can take another level",
    "cs_queued": "construction sector: queued a level",
    "cs_first_month": "construction sector: queue over the limit, waiting for a second month",
    "cs_cap": "construction sector: at the cap for the country's size",
    "cs_inputs": "construction sector: skipped, its inputs are short or expensive",
    "push_queued": "cheaper government goods: queued a level",
    "admin_queued": "queued government administration",
    "uni_queued": "queued a university level",
    "uni_pending": "universities: one is still waiting or being built",
    "uni_wait": "universities: mild pace, less than 3 months since the last one",
    "uni_cap": "universities: mild pace, at the cap for population and literacy",
    "school_up": "schools: raised investment one level",
    "school_down": "schools: lowered investment one level, bureaucracy is short",
    "uni_enough": "universities: research is at the literacy-based limit, no new level",
    "uni_paper": "universities: skipped, paper is short or expensive",
    "uni_money": "universities: skipped for money",
    "admin_no_state": "government administration: no state can take another level",
    "admin_off": "government administration: skipped, bureaucracy top-up is off",
    "admin_default": "government administration: skipped, in default",
    "admin_queue": "government administration: skipped, government queue over the limit",
    "uni_queue": "universities: skipped, government queue over the limit",
    "build_queue": "auto-build: skipped, the queue it pays into is over the limit",
    "queue_gov_empty": "queue: government queue empty",
    "queue_gov_short": "queue: government queue under the limit",
    "queue_gov_long": "queue: government queue over the limit",
    "queue_private_empty": "queue: private queue empty",
    "queue_private_short": "queue: private queue under the limit",
    "queue_private_long": "queue: private queue over the limit",
}


def _log(s: Script, message: str, scope: str = "state") -> None:
    """A debug log line, written only for players so AI countries don't flood the log."""
    if not DEBUG_LOG:
        return
    player = "is_player = yes" if scope == "country" else "owner = { is_player = yes }"
    s.line(f'if = {{ limit = {{ {player} }} debug_log = "{message}" }}')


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
                    checks = " ".join([pm_allowed(b, target, tables)] + [f"NOT = {{ ea_bad_{g} = yes }}" for g in needs])
                    s.open("if" if first else "else_if")
                    s.line(f"limit = {{ {checks} }}")
                    s.line(pm_set(b, target))
                    s.line(f"set_variable = {{ name = {record_var(group)} value = {group.methods.index(target)} }}")
                    s.close()
                    first = False
                s.open("if" if first else "else_if")
                s.line(f"limit = {{ {pm_allowed(b, base, tables)} }}")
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
                    checks = " ".join([pm_allowed(b, target, tables)] + [f"ea_ok_{g} = yes" for g in needs])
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
        groups = [g for g in building_groups(b, tables) if g.kind != "skip"]
        if not groups:
            continue
        s.line(f"if = {{ limit = {{ has_building = {b} owner = {{ ea_manage_{cat} = yes }} }} ea_revert_{short(b)} = yes }}")
        # A record of a method that is no longer active and can no longer be
        # used (a new law banned it, and the game moved the building off it)
        # would make the group look hand-set for good; drop it so the mod
        # manages the group again. An active method keeps its record, in case
        # the game's check says no for a method that is already running.
        for g in groups:
            for i, m in enumerate(g.methods):
                s.line(
                    f"if = {{ limit = {{ has_building = {b} has_variable = {record_var(g)} var:{record_var(g)} = {i} "
                    f"NOT = {{ {pm_active(b, m)} }} NOT = {{ AND = {{ {pm_allowed(b, m, tables)} }} }} }} "
                    f"remove_variable = {record_var(g)} }}"
                )
        # A record left from a building that is gone (destroyed, or the state
        # changed hands) would make a new building look hand-set; drop it.
        for g in groups:
            s.line(
                f"if = {{ limit = {{ NOT = {{ has_building = {b} }} has_variable = {record_var(g)} }} "
                f"remove_variable = {record_var(g)} }}"
            )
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

    s.line("# Country scope: one log line per monthly pass (empty when DEBUG_LOG is off).")
    s.open("ea_log_monthly_pass")
    _log(s, "Economy Autopilot: monthly pass", "country")
    s.close()
    s.line("# Log lines the hand-written effects call (empty when DEBUG_LOG is off).")
    for name, message in LOG_MESSAGES.items():
        s.open(f"ea_log_{name}")
        _log(s, f"Economy Autopilot: {message}", "country")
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
                war = " is_at_war = no" if tier == "new" and g in MILITARY_GOODS else ""
                s.open("if" if first else "else_if")
                s.line(f"limit = {{ ea_manage_{cat} = yes{war} any_scope_state = {{ ea_build_{tier}_{short(b)} = yes }} }}")
                s.line(f"random_scope_state = {{ limit = {{ ea_build_{tier}_{short(b)} = yes }} ea_queue_{short(b)} = yes }}")
                s.line(f"set_variable = {{ name = ea_gdone_{g} value = 1 days = {GOOD_DONE_DAYS} }}")
                s.close()
                first = False
        s.close()
        s.close()

    s.open("ea_build_pass")
    s.line("if = { limit = { ea_queue_ok = no } ea_log_build_queue = yes }")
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
    s.line("# Cheaper government goods. Country scope: one level a month for the first")
    s.line("# good, in spending order, that is above the target and has a staffed,")
    s.line("# profitable producer that can grow. Never starts a new building.")
    for g in government_goods(tables, prods):
        s.open(f"ea_push_{g}")
        s.open("if")
        s.line(f"limit = {{ ea_push_room = yes ea_push_uses_{g} = yes ea_push_price_{g} = yes }}")
        first = True
        for b in prods[g]:
            sb = short(b)
            s.open("if" if first else "else_if")
            s.line(f"limit = {{ ea_manage_{managed[b]} = yes any_scope_state = {{ ea_push_grow_{sb} = yes }} }}")
            s.line(f"random_scope_state = {{ limit = {{ ea_push_grow_{sb} = yes }} ea_queue_{sb} = yes }}")
            s.line(f"set_variable = {{ name = ea_push_done value = 1 days = {PUSH_DONE_DAYS} }}")
            s.line("ea_log_push_queued = yes")
            s.close()
            first = False
        s.close()
        s.close()
    s.open("ea_push_pass")
    for g in government_goods(tables, prods):
        s.line(f"ea_push_{g} = yes")
    s.close()

    return HEADER + s.text()


# --------------------------------------------------------------------------
# Settings: one decision opens a window (an event) with a few menus.

EVENTS_NS = "ea_settings"

# Picture for the settings window: the first of the game's own event pictures
# whose name has one of these words (Lue picked "factory floor"), skipping
# names with any of the AVOID words. data/event_pictures.json lists what the
# installed game has; without it the window has no picture.
PICTURE_WANT = ("factory", "industr", "assembly", "workshop", "machin", "worker")
PICTURE_AVOID = ("fire", "strike", "riot", "explo", "accident", "child", "protest", "death", "dead", "war", "revolt")


def load_pictures(path: Path = PICTURES) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def pick_picture(pictures: dict) -> tuple[str, str] | None:
    """Return ("video" or "texture", value) for the settings window, or None."""
    def name(item: str) -> str:
        return item.rsplit("/", 1)[-1].lower()

    for word in PICTURE_WANT:
        for kind, key in (("video", "media_aliases"), ("video", "videos"), ("texture", "textures")):
            for item in pictures.get(key, []):
                n = name(item)
                if word in n and not any(bad in n for bad in PICTURE_AVOID):
                    return kind, item
    return None
MAIN, BUILDINGS, CONSTRUCTION = 1, 2, 3


@dataclass
class Option:
    """One line in a settings window. Shown only when every `shown` trigger holds."""

    shown: list[str]
    then: list[str]  # hidden effects
    goto: int | None  # menu to open next; None closes the window
    en: str
    zh: str
    default: bool = False


@dataclass
class Menu:
    number: int
    title: tuple[str, str]
    desc: tuple[str, str]
    options: list[Option]

    @property
    def event(self) -> str:
        return f"{EVENTS_NS}.{self.number}"


def _flag(var: str, is_global: bool) -> tuple[str, str, str]:
    """Trigger, set effect and remove effect for a yes/no variable."""
    if is_global:
        return (f"has_global_variable = {var}", f"set_global_variable = {{ name = {var} value = 1 }}",
                f"remove_global_variable = {var}")
    return f"has_variable = {var}", f"set_variable = {{ name = {var} value = 1 }}", f"remove_variable = {var}"


def _switch(var: str, menu: int, when_set: tuple[str, str], when_unset: tuple[str, str],
            is_global: bool = False) -> list[Option]:
    """Two options for one yes/no setting; only the one matching the current value shows.

    when_set / when_unset are the (English, Chinese) labels shown while the
    variable is set / not set. Taking the option flips the variable.
    """
    has, setv, remv = _flag(var, is_global)
    return [
        Option([has], [remv], menu, *when_set),
        Option([f"NOT = {{ {has} }}"], [setv], menu, *when_unset),
    ]


def _three_way(name: str, values: list[str], default: str, menu: int, en: dict[str, str], zh: dict[str, str]) -> list[Option]:
    """Options for a three-value setting; the shown one steps to the next value."""
    others = [v for v in values if v != default]
    out = []
    for i, v in enumerate(values):
        nxt = values[(i + 1) % len(values)]
        shown = ([f"NOT = {{ has_variable = ea_{name}_{o} }}" for o in others] if v == default
                 else [f"has_variable = ea_{name}_{v}"])
        then = [f"remove_variable = ea_{name}_{o}" for o in others]
        if nxt != default:
            then.append(f"set_variable = {{ name = ea_{name}_{nxt} value = 1 }}")
        out.append(Option(shown, then, menu, en[v].format(next=en[nxt + "_short"]), zh[v].format(next=zh[nxt + "_short"])))
    return out


def settings_menus() -> list[Menu]:
    back_en, back_zh = "Back", "返回"
    main = Menu(
        MAIN,
        ("Economy Autopilot", "经济托管"),
        ("Pick a line to change it. Each line shows how it is set now.\n\n"
         "Smart upgrades move your buildings to better production methods where the inputs are available. "
         "Auto-build adds building levels for goods your market is short of. "
         "Bureaucracy top-up adds government administration when your bureaucracy runs short. "
         "School funding raises your schools' investment when bureaucracy and money allow (needs an education law).",
         "点击任意一行即可更改，每一行都显示当前的设置。\n\n"
         "智能升级：在原料充足的州，把建筑切换到更好的生产方式。自动建造：为市场短缺的商品增建建筑等级。"
         "行政力补足：行政力不足时增建政府行政机构。"
         "学校投入：行政力和资金允许时提高学校投入（需要已通过教育法律）。"),
        _switch("ea_upgrades_off", MAIN,
                ("Smart upgrades: OFF (turn on)", "智能升级：关闭（点击开启）"),
                ("Smart upgrades: ON (turn off)", "智能升级：开启（点击关闭）"))
        + _switch("ea_build_off", MAIN,
                  ("Auto-build: OFF (turn on)", "自动建造：关闭（点击开启）"),
                  ("Auto-build: ON (turn off)", "自动建造：开启（点击关闭）"))
        + [
            Option([], [], BUILDINGS, "Which buildings it manages...", "管理哪些建筑……"),
            Option([], [], CONSTRUCTION, "Building speed, queue limit, who pays...", "建造速度、队列上限、出资方……"),
        ]
        + _switch("ea_bureaucracy_off", MAIN,
                  ("Bureaucracy: auto top-up OFF (turn on)", "行政力：不自动补足（点击开启）"),
                  ("Bureaucracy: auto top-up ON (turn off)", "行政力：自动补足（点击关闭）"))
        + _switch("ea_schools_off", MAIN,
                  ("School funding: off (turn on)", "学校投入：不自动（点击开启）"),
                  ("School funding: auto (turn off)", "学校投入：自动（点击关闭）"))
        + _switch("ea_ai_on", MAIN,
                  ("Also run for AI countries: ON (turn off)", "也为AI国家运行：开启（点击关闭）"),
                  ("Also run for AI countries: OFF (turn on)", "也为AI国家运行：关闭（点击开启）"),
                  is_global=True)
        + [Option([], [], None, "Done", "完成", default=True)],
    )
    cats = (
        ("factories", "Factories", "工厂"),
        ("farms", "Farms, plantations, ranches", "农场、种植园、牧场"),
        ("resources", "Mines, logging, fishing, oil", "矿场、伐木场、渔场、油井"),
        ("infrastructure", "Railways, ports, power plants", "铁路、港口、发电厂"),
        ("construction", "Construction sector", "建造部门"),
        ("universities", "Universities", "大学"),
    )
    building_options: list[Option] = []
    for cat, en, zh in cats:
        building_options += _switch(
            f"ea_skip_{cat}", BUILDINGS,
            (f"{en}: left to me (let the autopilot manage them)", f"{zh}：由我管理（点击交给托管）"),
            (f"{en}: managed by the autopilot (leave them to me)", f"{zh}：已托管（点击交还给我）"),
        )
    buildings = Menu(
        BUILDINGS,
        ("Economy Autopilot: buildings", "经济托管：管理的建筑"),
        ("Choose which kinds of building the autopilot may upgrade and build. The construction sector "
         "gets new levels while your construction queue stays longer than the limit two months in a row, "
         "up to about one level per million people (no limit for very large countries such as Qing); universities "
         "get new levels, one in the queue at a time, while paper is cheap, money is fine and research is below a limit set by literacy. "
         "Barracks, naval bases and monuments are never touched.",
         "选择经济托管可以升级和建造哪些建筑。建造队列连续两个月超过上限时，会增建建造部门，"
         "上限约为每百万人口一级（清朝这样人口极多的国家不设上限）；"
         "纸张充足、资金正常且研究速度低于识字率决定的上限时，会增建大学（队列中同时只有一所）。"
         "兵营、海军基地和奇观永远不会被改动。"),
        building_options + [Option([], [], MAIN, back_en, back_zh, default=True)],
    )
    speed_en = {
        "1": "Speed: up to 1 new level a month (change to {next})",
        "3": "Speed: up to 3 new levels a month (change to {next})",
        "6": "Speed: up to 6 new levels a month (change to {next})",
        "1_short": "1", "3_short": "3", "6_short": "6",
    }
    speed_zh = {
        "1": "速度：每月最多新建1级（改为{next}级）",
        "3": "速度：每月最多新建3级（改为{next}级）",
        "6": "速度：每月最多新建6级（改为{next}级）",
        "1_short": "1", "3_short": "3", "6_short": "6",
    }
    queue_en = {
        "13": "Wait while the construction queue is over 13 weeks (change to {next})",
        "26": "Wait while the construction queue is over 26 weeks (change to {next})",
        "52": "Wait while the construction queue is over 52 weeks (change to {next})",
        "13_short": "13", "26_short": "26", "52_short": "52",
    }
    queue_zh = {
        "13": "建造队列超过13周时暂停（改为{next}周）",
        "26": "建造队列超过26周时暂停（改为{next}周）",
        "52": "建造队列超过52周时暂停（改为{next}周）",
        "13_short": "13", "26_short": "26", "52_short": "52",
    }
    push_en = {
        "off": "Cheaper government goods: off (change to {next})",
        "mild": "Cheaper government goods: mild, down to 10% below base price (change to {next})",
        "strong": "Cheaper government goods: strong, down to 25% below base price (change to {next})",
        "off_short": "off", "mild_short": "mild", "strong_short": "strong",
    }
    push_zh = {
        "off": "压低政府用品价格：关闭（改为{next}）",
        "mild": "压低政府用品价格：温和，压到基础价格以下10%（改为{next}）",
        "strong": "压低政府用品价格：强力，压到基础价格以下25%（改为{next}）",
        "off_short": "关闭", "mild_short": "温和", "strong_short": "强力",
    }
    construction = Menu(
        CONSTRUCTION,
        ("Economy Autopilot: construction", "经济托管：建造"),
        ("Auto-build adds levels only while your construction queue is shorter than the limit, "
         "and never while you are in default or out of gold.\n\n"
         "Cheaper government goods keeps growing staffed, profitable producers of the goods your "
         "government buys, such as wood, fabric, iron, tools, steel and paper, until their price falls "
         "below base. It adds one level a month at most, after real shortages, and only while the "
         "queue is under half its limit.",
         "只有当建造队列短于上限时才会自动建造；处于违约或国库没有黄金储备时不会建造。\n\n"
         "压低政府用品价格：持续扩建人手充足且盈利的建筑，生产政府购买的商品（如木材、布料、铁、工具、钢和纸张），"
         "直到价格低于基础价格。每月最多一级，排在真正的短缺之后，且只在队列不到上限一半时进行。"),
        _three_way("rate", ["1", "3", "6"], "3", CONSTRUCTION, speed_en, speed_zh)
        + _three_way("queue", ["13", "26", "52"], "26", CONSTRUCTION, queue_en, queue_zh)
        + _three_way("push", ["off", "mild", "strong"], "off", CONSTRUCTION, push_en, push_zh)
        + _switch("ea_uni_mild", CONSTRUCTION,
                  ("University pace: mild, at most one every 3 months, capped by population and literacy (change to normal)",
                   "大学建设节奏：温和，最多每3个月一所，按人口和识字率设上限（改为正常）"),
                  ("University pace: normal, one in the queue at a time (change to mild)",
                   "大学建设节奏：正常，队列中同时只有一所（改为温和）"))
        + _switch("ea_fund_private", CONSTRUCTION,
                  ("Paid by: investment pool (switch to the government)", "出资方：投资池（点击改为政府）"),
                  ("Paid by: the government (switch to the investment pool)", "出资方：政府（点击改为投资池）"))
        + [Option([], [], MAIN, back_en, back_zh, default=True)],
    )
    return [main, buildings, construction]


DECISION = "ea_dec_settings"
DECISION_TEXT = {
    "english": ("Economy Autopilot settings", "Open the Economy Autopilot window to turn its parts on or off and choose what it manages."),
    "simp_chinese": ("经济托管设置", "打开经济托管窗口，开关各项功能并选择它管理的内容。"),
}


def opt_key(menu: Menu, i: int) -> str:
    return f"{menu.event}.o{i}"


def write_decisions() -> str:
    s = Script()
    s.open(DECISION)
    s.line("is_shown = { is_player = yes }")
    s.line("possible = { always = yes }")
    s.line(f"when_taken = {{ trigger_event = {{ id = {EVENTS_NS}.{MAIN} popup = yes }} }}")
    s.line("ai_chance = { value = 0 }  # a script value in 1.15, not { base = N }")
    s.close()
    return HEADER + s.text()


def write_events(menus: list[Menu], picture: tuple[str, str] | None = None) -> str:
    s = Script()
    s.line(f"namespace = {EVENTS_NS}")
    s.line()
    for menu in menus:
        s.open(menu.event)
        s.line("type = country_event")
        s.line(f"title = {menu.event}.t")
        s.line(f"desc = {menu.event}.d")
        if picture:
            s.line(f'event_image = {{ {picture[0]} = "{picture[1]}" }}')
        s.line("duration = 3")
        for i, opt in enumerate(menu.options):
            s.open("option")
            s.line(f"name = {opt_key(menu, i)}")
            if opt.default:
                s.line("default_option = yes")
            if opt.shown:
                s.line("trigger = { " + " ".join(opt.shown) + " }")
            hidden = list(opt.then)
            if opt.goto is not None:
                hidden.append(f"trigger_event = {{ id = {EVENTS_NS}.{opt.goto} popup = yes }}")
            if hidden:  # hidden, so the option's tooltip shows only its label
                s.line("hidden_effect = { " + " ".join(hidden) + " }")
            s.close()
        s.close()
        s.line()
    return HEADER + s.text()


def _yml_escape(text: str) -> str:
    return text.replace('"', '\\"').replace("\n", "\\n")


def loc_entries(menus: list[Menu]) -> list[tuple[str, str, str]]:
    """(key, English, Chinese) for every line of the settings text, in file order."""
    (en_name, en_desc), (zh_name, zh_desc) = DECISION_TEXT["english"], DECISION_TEXT["simp_chinese"]
    out = [(DECISION, en_name, zh_name), (f"{DECISION}_desc", en_desc, zh_desc)]
    for menu in menus:
        out.append((f"{menu.event}.t", *menu.title))
        out.append((f"{menu.event}.d", *menu.desc))
        out += [(opt_key(menu, i), opt.en, opt.zh) for i, opt in enumerate(menu.options)]
    return out


# Machine-assisted translations of the English text, one file per language in
# data/translations/<language>.json mapping each English line to its translation.
# Folder names and headers are the game's own.
TRANSLATED_LANGS = ["japanese", "korean", "russian", "german", "french", "spanish", "braz_por", "polish", "turkish"]
LANG_HEADERS = {lang: f"l_{lang}:" for lang in ["english", "simp_chinese", *TRANSLATED_LANGS]}


def load_translations(directory: Path = TRANSLATIONS) -> dict[str, dict[str, str]]:
    return {lang: json.loads((directory / f"{lang}.json").read_text(encoding="utf-8"))
            for lang in TRANSLATED_LANGS}


def write_loc(menus: list[Menu], lang: str, translations: dict[str, str] | None = None) -> str:
    """One language's file. English and Chinese come from the menus; other
    languages look up each English line in `translations` and fail if one is missing."""
    lines = [BOM + LANG_HEADERS[lang], " # Generated by tools/gen_mod.py. Do not edit by hand."]
    if lang not in ("english", "simp_chinese"):
        lines.append(f" # Machine-assisted translation of the English text (data/translations/{lang}.json); corrections welcome.")
    missing = []
    for key, en, zh in loc_entries(menus):
        if lang == "english":
            text = en
        elif lang == "simp_chinese":
            text = zh
        elif translations is None or en not in translations:
            missing.append(en)
            continue
        else:
            text = translations[en]
        lines.append(f' {key}: "{_yml_escape(text)}"')
    if missing:
        raise ValueError(f"data/translations/{lang}.json has no translation for: " + "; ".join(map(repr, missing)))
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


def outputs(tables: dict, pictures: dict | None = None,
            translations: dict[str, dict[str, str]] | None = None) -> dict[Path, str]:
    managed = managed_buildings(tables)
    prods = producers(tables, managed)
    menus = settings_menus()
    translations = load_translations() if translations is None else translations
    files = {
        MOD / "common/scripted_triggers/ea_generated_triggers.txt": BOM + write_triggers(tables, managed, prods),
        MOD / "common/scripted_effects/ea_generated_effects.txt": BOM + write_effects(tables, managed, prods),
        MOD / "common/decisions/ea_settings_decisions.txt": BOM + write_decisions(),
        MOD / "events/ea_settings_events.txt": BOM + write_events(menus, pick_picture(load_pictures() if pictures is None else pictures)),
        MOD / "localization/english/ea_generated_l_english.yml": write_loc(menus, "english"),
        MOD / "localization/simp_chinese/ea_generated_l_simp_chinese.yml": write_loc(menus, "simp_chinese"),
        ROOT / "docs/upgrade_rules.md": write_rules_doc(tables, managed, prods),
    }
    for lang in TRANSLATED_LANGS:
        files[MOD / f"localization/{lang}/ea_generated_l_{lang}.yml"] = write_loc(menus, lang, translations[lang])
    return files


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="fail if a generated file is out of date")
    parser.add_argument("--tables", type=Path, default=TABLES)
    args = parser.parse_args(argv)
    picture = pick_picture(load_pictures())
    print(f"settings window picture: {picture[1] if picture else 'none (no matching data/event_pictures.json)'}")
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
