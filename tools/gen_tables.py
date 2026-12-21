"""Build Economy Autopilot's tables from Victoria 3's own game files.

Reads buildings, building groups, production method groups, production
methods and goods from a game install (or a copy of those folders), and writes
one JSON file: for each building type, its method groups in order, and for each
method its inputs, outputs, employment and unlocking technologies.

Usage:
    python3 tools/gen_tables.py --common PATH/TO/game/common --out data/tables.json
    python3 tools/gen_tables.py --common ... --docs PATH/TO/script_docs/output

With --docs, it also finds effects.log, triggers.log and on_actions.log under
that folder (the game's `script_docs` console command writes them) and records
only the names they define, so the repo can check its script against the
installed patch without carrying Paradox's files.

Standard library only. The parser understands the subset of Paradox script the
five folders use: key = value, nested blocks, comparison operators, quoted
strings, comments and @constants.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

FOLDERS = {
    "buildings": "buildings",
    "building_groups": "building_groups",
    "production_method_groups": "production_method_groups",
    "production_methods": "production_methods",
    "goods": "goods",
}

_TOKEN = re.compile(
    r'"(?:[^"\\]|\\.)*"'  # quoted string
    r"|[{}]"  # braces
    r"|[<>!=]=|[<>=]|\?="  # operators
    r"|[^\s{}=<>!?\"#]+"  # bare word
)

GOODS_INPUT = re.compile(r"^goods_input_(\w+)_add$")
GOODS_OUTPUT = re.compile(r"^goods_output_(\w+)_add$")
EMPLOYMENT = re.compile(r"^building_employment_(\w+)_add$")


class ParseError(ValueError):
    """Raised when a script file has unbalanced braces or a dangling key."""


def tokenize(text: str) -> list[str]:
    """Split script text into tokens, dropping comments."""
    tokens: list[str] = []
    for line in text.splitlines():
        line = _strip_comment(line)
        tokens.extend(_TOKEN.findall(line))
    return tokens


def _strip_comment(line: str) -> str:
    """Remove a # comment, ignoring a # inside a quoted string."""
    in_quote = False
    for i, ch in enumerate(line):
        if ch == '"':
            in_quote = not in_quote
        elif ch == "#" and not in_quote:
            return line[:i]
    return line


def parse(text: str) -> list[tuple[str, object]]:
    """Parse script text into a list of (key, value) pairs.

    A value is a string, or a list of pairs for a block. A block holding bare
    words (a list such as `{ a b c }`) is returned as a list of (word, None).
    Keys may repeat, so the result is a list, not a dict.
    """
    tokens = tokenize(text)
    pairs, pos = _parse_block(tokens, 0, top=True)
    if pos != len(tokens):
        raise ParseError(f"unexpected '}}' at token {pos}")
    return pairs


def _parse_block(tokens: list[str], pos: int, top: bool) -> tuple[list, int]:
    pairs: list[tuple[str, object]] = []
    while pos < len(tokens):
        tok = tokens[pos]
        if tok == "}":
            if top:
                return pairs, pos
            return pairs, pos + 1
        if tok == "{":
            # An anonymous block inside a list; keep it under an empty key.
            value, pos = _parse_block(tokens, pos + 1, top=False)
            pairs.append(("", value))
            continue
        nxt = tokens[pos + 1] if pos + 1 < len(tokens) else None
        if nxt in ("=", "<", ">", "<=", ">=", "!=", "?="):
            if pos + 2 >= len(tokens):
                raise ParseError(f"key '{tok}' has no value")
            val_tok = tokens[pos + 2]
            if val_tok == "{":
                value, pos = _parse_block(tokens, pos + 3, top=False)
            else:
                value, pos = _unquote(val_tok), pos + 3
            pairs.append((_unquote(tok), value))
        else:
            pairs.append((_unquote(tok), None))
            pos += 1
    if not top:
        raise ParseError("block not closed before end of file")
    return pairs, pos


def _unquote(tok: str) -> str:
    if len(tok) >= 2 and tok[0] == tok[-1] == '"':
        return tok[1:-1]
    return tok


def get(pairs: list, key: str, default=None):
    """Return the last value for key in a parsed block."""
    for k, v in reversed(pairs):
        if k == key:
            return v
    return default


def get_all(pairs: list, key: str) -> list:
    """Return every value for key in a parsed block, in order."""
    return [v for k, v in pairs if k == key]


def words(block) -> list[str]:
    """Return the bare words of a list block such as `{ a b c }`."""
    if not isinstance(block, list):
        return []
    return [k for k, v in block if v is None]


def strip_prefix(key: str) -> tuple[str, str]:
    """Split a database key into (mode, name): 'INJECT:x' -> ('INJECT', 'x')."""
    if ":" in key:
        mode, name = key.split(":", 1)
        if mode in ("INJECT", "REPLACE", "TRY_INJECT", "TRY_REPLACE", "REPLACE_OR_CREATE", "INJECT_OR_CREATE"):
            return mode, name
    return "", key


def load_folder(folder: Path) -> dict[str, list]:
    """Load every top-level entry of every .txt file in folder.

    Files load in name order, as the game does, and a later plain definition
    replaces an earlier one. INJECT-style entries add their fields to the
    existing entry. @constants are substituted where used.
    """
    entries: dict[str, list] = {}
    if not folder.is_dir():
        raise FileNotFoundError(f"missing folder: {folder}")
    for path in sorted(folder.glob("*.txt")):
        text = path.read_text(encoding="utf-8-sig")
        pairs = parse(text)
        constants = {k: v for k, v in pairs if k.startswith("@") and isinstance(v, str)}
        for key, value in pairs:
            if key.startswith("@") or not isinstance(value, list):
                continue
            value = _substitute(value, constants)
            mode, name = strip_prefix(key)
            if mode.startswith(("INJECT", "TRY_INJECT")) and name in entries:
                entries[name] = entries[name] + value
            else:
                entries[name] = value
    return entries


def _substitute(block: list, constants: dict[str, str]) -> list:
    out = []
    for k, v in block:
        if isinstance(v, list):
            out.append((k, _substitute(v, constants)))
        elif isinstance(v, str) and v in constants:
            out.append((k, constants[v]))
        else:
            out.append((k, v))
    return out


def _number(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def method_table(block: list) -> dict:
    """Summarize one production method: goods per level and employment."""
    inputs: dict[str, float] = {}
    outputs: dict[str, float] = {}
    employment: dict[str, float] = {}
    modifiers = get(block, "building_modifiers", [])
    for scaling in ("workforce_scaled", "level_scaled", "unscaled"):
        for sub in get_all(modifiers, scaling):
            for key, val in sub if isinstance(sub, list) else []:
                num = _number(val)
                if num is None:
                    continue
                if m := GOODS_INPUT.match(key):
                    inputs[m.group(1)] = inputs.get(m.group(1), 0.0) + num
                elif m := GOODS_OUTPUT.match(key):
                    outputs[m.group(1)] = outputs.get(m.group(1), 0.0) + num
                elif m := EMPLOYMENT.match(key):
                    employment[m.group(1)] = employment.get(m.group(1), 0.0) + num
    return {
        "inputs": inputs,
        "outputs": outputs,
        "employment": employment,
        "unlocking_technologies": words(get(block, "unlocking_technologies")),
        "unlocking_laws": words(get(block, "unlocking_laws")),
        "disallowing_laws": words(get(block, "disallowing_laws")),
        "unlocking_production_methods": words(get(block, "unlocking_production_methods")),
    }


def build_tables(common: Path) -> dict:
    """Read the five folders under common and return the tables."""
    raw = {name: load_folder(common / sub) for name, sub in FOLDERS.items()}

    goods = {}
    for key, block in raw["goods"].items():
        goods[key] = {
            "cost": _number(get(block, "cost")),
            "category": get(block, "category"),
            "local": get(block, "local") == "yes",
            "tradeable": get(block, "tradeable", "yes") != "no",
        }

    methods = {key: method_table(block) for key, block in raw["production_methods"].items()}

    groups = {}
    for key, block in raw["production_method_groups"].items():
        groups[key] = {"production_methods": words(get(block, "production_methods"))}

    building_groups = {}
    for key, block in raw["building_groups"].items():
        building_groups[key] = {"parent_group": get(block, "parent_group")}

    buildings = {}
    for key, block in raw["buildings"].items():
        pmgs = []
        for lst in get_all(block, "production_method_groups"):
            pmgs.extend(words(lst))
        buildings[key] = {
            "building_group": get(block, "building_group"),
            "buildable": get(block, "buildable", "yes") != "no",
            "expandable": get(block, "expandable", "yes") != "no",
            "unique": get(block, "unique") == "yes",
            "production_method_groups": pmgs,
            "unlocking_technologies": words(get(block, "unlocking_technologies")),
        }

    problems = _check(buildings, groups, methods, goods)
    return {
        "buildings": buildings,
        "building_groups": building_groups,
        "production_method_groups": groups,
        "production_methods": methods,
        "goods": goods,
        "problems": problems,
    }


def _check(buildings: dict, groups: dict, methods: dict, goods: dict) -> list[str]:
    """List references that point at nothing, so a patch's renames show up."""
    problems = []
    for b, data in buildings.items():
        for g in data["production_method_groups"]:
            if g not in groups:
                problems.append(f"{b}: unknown method group {g}")
    for g, data in groups.items():
        for m in data["production_methods"]:
            if m not in methods:
                problems.append(f"{g}: unknown method {m}")
    for m, data in methods.items():
        for good in list(data["inputs"]) + list(data["outputs"]):
            if good not in goods:
                problems.append(f"{m}: unknown good {good}")
    return sorted(problems)


DOC_LOGS = ("effects.log", "triggers.log", "on_actions.log", "event_targets.log")
_DOC_NAME = re.compile(r"^([A-Za-z_][\w:]*)\s+-\s")
_DOC_HEADING = re.compile(r"^#{2,3}\s+([A-Za-z_][\w:]*)\s*$")  # 1.15 Markdown (## or ###)
_DOC_COLON = re.compile(r"^([A-Za-z_][\w]*):\s*$")  # 1.15 on_actions.log: `name:`


def script_names(docs: Path) -> dict[str, list[str]]:
    """Return the names each script_docs log defines, found anywhere under docs.

    A log entry starts with a Markdown heading `## name` or `### name`, a line
    `name:` (1.15 on_actions), or a line
    `name - description` (older patches); anything else is ignored. A log
    that isn't found gets an empty list.
    """
    names: dict[str, list[str]] = {}
    for log in DOC_LOGS:
        found = sorted(docs.rglob(log)) if docs.is_dir() else []
        entries: set[str] = set()
        if found:
            lines = found[0].read_text(encoding="utf-8-sig", errors="replace").splitlines()
            pattern = next(
                (p for p in (_DOC_HEADING, _DOC_COLON) if any(p.match(x) for x in lines)),
                _DOC_NAME,
            )
            for line in lines:
                if m := pattern.match(line):
                    entries.add(m.group(1))
        names[log.removesuffix(".log")] = sorted(entries)
    return names


def event_pictures(gfx: Path) -> dict[str, list[str]]:
    """Names of the event pictures the game ships, for checking event_image.

    Records file paths only (no contents): videos (.bk2) and textures (.dds)
    under any event_pictures folder, as `gfx/...` paths, and the names defined
    in media alias files (any .txt under a folder whose name contains
    media_alias), which events can use as `video = name`.
    """
    videos, textures, aliases = set(), set(), set()
    for path in gfx.rglob("*"):
        if not path.is_file():
            continue
        rel = "gfx/" + path.relative_to(gfx).as_posix()
        parts = [p.lower() for p in path.relative_to(gfx).parts]
        if any("event_pictures" in p for p in parts[:-1]):
            if path.suffix.lower() == ".bk2":
                videos.add(rel)
            elif path.suffix.lower() == ".dds":
                textures.add(rel)
        if path.suffix.lower() == ".txt" and any("media_alias" in p for p in parts[:-1]):
            try:
                pairs = parse(path.read_text(encoding="utf-8-sig", errors="replace"))
            except ParseError:
                continue
            aliases.update(k for k, v in pairs if isinstance(v, list))
    return {"media_aliases": sorted(aliases), "textures": sorted(textures), "videos": sorted(videos)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--common", required=True, type=Path, help="the game's common folder, or a copy of it")
    parser.add_argument("--out", default=Path("data/tables.json"), type=Path)
    parser.add_argument("--docs", type=Path, help="folder holding the script_docs logs (searched recursively)")
    parser.add_argument("--gfx", type=Path, help="the game's gfx folder; writes event_pictures.json beside --out")
    args = parser.parse_args(argv)

    tables = build_tables(args.common)
    if args.docs is not None:
        names = script_names(args.docs)
        names_out = args.out.with_name("script_names.json")
        names_out.parent.mkdir(parents=True, exist_ok=True)
        names_out.write_text(json.dumps(names, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        counts = ", ".join(f"{len(v)} {k}" for k, v in names.items())
        print(f"{counts} -> {names_out}")
        for log, entries in names.items():
            if not entries:
                print(f"warning: no {log}.log found under {args.docs}", file=sys.stderr)
    if args.gfx is not None:
        pictures = event_pictures(args.gfx)
        pics_out = args.out.with_name("event_pictures.json")
        pics_out.parent.mkdir(parents=True, exist_ok=True)
        pics_out.write_text(json.dumps(pictures, indent=1) + "\n", encoding="utf-8")
        print(", ".join(f"{len(v)} {k}" for k, v in pictures.items()) + f" -> {pics_out}")
        if not any(pictures.values()):
            print(f"warning: no event pictures found under {args.gfx}", file=sys.stderr)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(tables, indent=1, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    print(
        f"{len(tables['buildings'])} buildings, {len(tables['production_methods'])} methods, "
        f"{len(tables['goods'])} goods -> {args.out}"
    )
    for line in tables["problems"]:
        print(f"warning: {line}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
