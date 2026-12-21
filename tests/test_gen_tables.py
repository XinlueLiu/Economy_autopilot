"""Tests for tools/gen_tables.py, run with: python3 -m unittest discover -s tests"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import gen_tables  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "common"


class ParseTest(unittest.TestCase):
    def test_key_value_and_blocks(self):
        pairs = gen_tables.parse('a = 1 b = { c = "x y" d } # note\ne >= 2')
        self.assertEqual(gen_tables.get(pairs, "a"), "1")
        b = gen_tables.get(pairs, "b")
        self.assertEqual(gen_tables.get(b, "c"), "x y")
        self.assertEqual(gen_tables.words(b), ["d"])
        self.assertEqual(gen_tables.get(pairs, "e"), "2")

    def test_hash_inside_quotes_is_not_a_comment(self):
        pairs = gen_tables.parse('a = "x#y"')
        self.assertEqual(gen_tables.get(pairs, "a"), "x#y")

    def test_unclosed_block_raises(self):
        with self.assertRaises(gen_tables.ParseError):
            gen_tables.parse("a = { b = 1")

    def test_extra_close_raises(self):
        with self.assertRaises(gen_tables.ParseError):
            gen_tables.parse("a = 1 }")

    def test_repeated_keys_are_kept(self):
        pairs = gen_tables.parse("x = 1 x = 2")
        self.assertEqual(gen_tables.get_all(pairs, "x"), ["1", "2"])
        self.assertEqual(gen_tables.get(pairs, "x"), "2")


class TablesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tables = gen_tables.build_tables(FIXTURE)

    def test_building_lists_its_method_groups_in_order(self):
        b = self.tables["buildings"]["building_food_industry"]
        self.assertEqual(b["production_method_groups"], ["pmg_base_building_food_industry", "pmg_canning"])
        self.assertEqual(b["building_group"], "bg_light_industry")
        self.assertEqual(b["unlocking_technologies"], ["manufacturies"])

    def test_method_inputs_outputs_and_employment(self):
        bakery = self.tables["production_methods"]["pm_bakery"]
        self.assertEqual(bakery["inputs"], {"grain": 40.0})
        self.assertEqual(bakery["outputs"], {"groceries": 45.0})
        self.assertEqual(bakery["employment"], {"laborers": 4500.0, "clerks": 500.0})

    def test_constant_is_substituted(self):
        sweeteners = self.tables["production_methods"]["pm_sweeteners"]
        self.assertEqual(sweeteners["inputs"], {"grain": 40.0, "sugar": 15.0})
        self.assertEqual(sweeteners["unlocking_technologies"], ["distillation"])

    def test_inject_adds_to_existing_entry(self):
        self.assertEqual(self.tables["production_methods"]["pm_no_canning"]["unlocking_laws"], ["law_x"])

    def test_building_group_parent(self):
        self.assertEqual(self.tables["building_groups"]["bg_light_industry"]["parent_group"], "bg_manufacturing")

    def test_fixture_has_no_dangling_references(self):
        self.assertEqual(self.tables["problems"], [])

    def test_dangling_reference_is_reported(self):
        tables = gen_tables.build_tables(FIXTURE)
        problems = gen_tables._check(
            tables["buildings"],
            tables["production_method_groups"],
            {"pm_bakery": {"inputs": {"flour": 1.0}, "outputs": {}}},
            tables["goods"],
        )
        self.assertIn("pm_bakery: unknown good flour", problems)
        self.assertIn("pmg_base_building_food_industry: unknown method pm_sweeteners", problems)

    def test_main_writes_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "tables.json"
            self.assertEqual(gen_tables.main(["--common", str(FIXTURE), "--out", str(out)]), 0)
            data = json.loads(out.read_text(encoding="utf-8"))
            self.assertIn("building_food_industry", data["buildings"])

    def test_missing_folder_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(FileNotFoundError):
            gen_tables.build_tables(Path(tmp))


class ScriptNamesTest(unittest.TestCase):
    def test_names_are_read_from_logs_in_subfolders(self):
        with tempfile.TemporaryDirectory() as tmp:
            sub = Path(tmp) / "docs"
            sub.mkdir()
            (sub / "effects.log").write_text(
                "activate_production_method - Activates the named production method\n"
                "Supported Scopes: country, state\n\n"
                "start_building_construction - Start constructing a building\n",
                encoding="utf-8",
            )
            names = gen_tables.script_names(Path(tmp))
            self.assertEqual(names["effects"], ["activate_production_method", "start_building_construction"])
            self.assertEqual(names["triggers"], [])

    def test_markdown_logs_from_1_15(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "effects.log").write_text(
                "# Effect Documentation\n"
                "## abandon_revolution\n"
                "Removes interest group from revolution\n"
                "abandon_revolution = yes/no\n"
                "**Supported Scopes**: interest_group\n\n"
                "## activate_building\n"
                "activate_building = { building = building_key }\n",
                encoding="utf-8",
            )
            names = gen_tables.script_names(Path(tmp))
            self.assertEqual(names["effects"], ["abandon_revolution", "activate_building"])

    def test_1_15_on_actions_and_event_targets(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "on_actions.log").write_text(
                "On Action Documentation:\n\n--------------------\n\n"
                "on_law_enactment_fail:\nFrom Code: Yes\nExpected Scope: none\n\n"
                "--------------------\n\non_party_disbanded:\nFrom Code: Yes\n",
                encoding="utf-8",
            )
            (Path(tmp) / "event_targets.log").write_text(
                "# Event Target Documentation\n### region\nScope to the strategic region\n"
                "Input Scopes: building, state\n\n### first_country\n1. diplomatic pact\n",
                encoding="utf-8",
            )
            names = gen_tables.script_names(Path(tmp))
            self.assertEqual(names["on_actions"], ["on_law_enactment_fail", "on_party_disbanded"])
            self.assertEqual(names["event_targets"], ["first_country", "region"])

    def test_main_writes_script_names_next_to_tables(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "triggers.log").write_text("is_player - True if a player\n", encoding="utf-8")
            out = Path(tmp) / "out" / "tables.json"
            gen_tables.main(["--common", str(FIXTURE), "--out", str(out), "--docs", tmp])
            data = json.loads((out.parent / "script_names.json").read_text(encoding="utf-8"))
            self.assertEqual(data["triggers"], ["is_player"])


if __name__ == "__main__":
    unittest.main()
