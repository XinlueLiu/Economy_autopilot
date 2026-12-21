"""Tests for tools/gen_mod.py, run with: python3 -m unittest discover -s tests"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import gen_mod  # noqa: E402

TABLES = gen_mod.load_tables()


def group(building, key):
    for g in gen_mod.building_groups(building, TABLES):
        if g.key == key:
            return g
    raise KeyError(key)


class GeneratedFilesTest(unittest.TestCase):
    def test_generated_files_are_up_to_date(self):
        stale = [
            str(path.relative_to(ROOT))
            for path, text in gen_mod.outputs(TABLES).items()
            if not path.exists() or path.read_text(encoding="utf-8") != text
        ]
        self.assertEqual(stale, [], "run python3 tools/gen_mod.py")


class ClassifyTest(unittest.TestCase):
    def test_base_food_group_is_scored_and_ordered(self):
        g = group("building_food_industry", "pmg_base_building_food_industry")
        self.assertEqual(g.kind, "scored")
        self.assertTrue(gen_mod.better(g, "pm_sweeteners", "pm_bakery"))
        self.assertTrue(gen_mod.better(g, "pm_baking_powder", "pm_sweeteners"))
        self.assertFalse(gen_mod.better(g, "pm_bakery", "pm_sweeteners"))

    def test_sweeteners_checks_sugar_only(self):
        self.assertEqual(gen_mod.new_inputs(TABLES, "pm_sweeteners", "pm_bakery"), ["sugar"])

    def test_same_value_alternatives_are_not_upgrades(self):
        g = group("building_food_industry", "pmg_canning")
        self.assertFalse(gen_mod.better(g, "pm_cannery_fish", "pm_cannery"))
        g = group("building_artillery_foundry", "pmg_foundries")
        self.assertFalse(gen_mod.better(g, "pm_bronze_cannons", "pm_cannons"))

    def test_automation_is_a_ladder(self):
        g = group("building_food_industry", "pmg_automation_building_food_industry")
        self.assertEqual(g.kind, "ladder")
        self.assertTrue(gen_mod.better(g, "pm_automated_bakery", "pm_manual_dough_processing"))

    def test_product_choices_and_law_groups_are_left_alone(self):
        self.assertEqual(group("building_food_industry", "pmg_distillery").kind, "skip")
        self.assertEqual(group("building_logging_camp", "pmg_hardwood").kind, "skip")
        self.assertEqual(group("building_sugar_plantation", "pmg_exploitation_sugar").kind, "skip")

    def test_wages_make_labour_saving_methods_rank_higher(self):
        g = group("building_banana_plantation", "pmg_base_building_banana_plantation")
        self.assertTrue(
            gen_mod.better(g, "automatic_irrigation_building_banana_plantation", "default_building_banana_plantation")
        )


class ManagedTest(unittest.TestCase):
    def test_categories(self):
        managed = gen_mod.managed_buildings(TABLES)
        self.assertEqual(managed["building_food_industry"], "factories")
        self.assertEqual(managed["building_wheat_farm"], "farms")
        self.assertEqual(managed["building_iron_mine"], "resources")
        self.assertEqual(managed["building_railway"], "infrastructure")
        for never in ("building_barrack", "building_government_administration", "building_university",
                      "building_construction_sector", "building_trade_center", "building_eiffel_tower"):
            self.assertNotIn(never, managed)

    def test_producers(self):
        prods = gen_mod.producers(TABLES, gen_mod.managed_buildings(TABLES))
        self.assertEqual(prods["sugar"], ["building_sugar_plantation"])
        self.assertIn("building_wheat_farm", prods["grain"])
        self.assertNotIn("gold", prods)  # not traded


class DecisionsTest(unittest.TestCase):
    def test_every_toggle_has_two_sides_and_text(self):
        choices = gen_mod.settings_choices()
        keys = [c.key for c in choices]
        self.assertEqual(len(keys), len(set(keys)))
        for c in choices:
            self.assertTrue(all(c.en) and all(c.zh), c.key)

    def test_ai_setting_is_global_and_off_by_default(self):
        on = next(c for c in gen_mod.settings_choices() if c.key == "ea_dec_ai_on")
        self.assertIn("NOT = { has_global_variable = ea_ai_on }", on.shown)
        self.assertIn("set_global_variable = { name = ea_ai_on value = 1 }", on.then)


if __name__ == "__main__":
    unittest.main()
