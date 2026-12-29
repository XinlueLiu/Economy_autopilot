"""Tests for tools/gen_mod.py, run with: python3 -m unittest discover -s tests"""

import re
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


class TranslationTest(unittest.TestCase):
    """data/translations holds one machine-assisted file per extra language."""

    ENGLISH = [en for _, en, _ in gen_mod.loc_entries(gen_mod.settings_menus())]
    TRANSLATIONS = gen_mod.load_translations()

    def test_every_language_covers_exactly_the_english_lines(self):
        for lang, table in self.TRANSLATIONS.items():
            with self.subTest(lang=lang):
                self.assertEqual(set(table), set(self.ENGLISH), "add or remove lines to match the English")

    def test_numbers_and_line_breaks_are_kept(self):
        digits = re.compile(r"\d+")
        for lang, table in self.TRANSLATIONS.items():
            for en, text in table.items():
                with self.subTest(lang=lang, en=en):
                    self.assertTrue(text.strip())
                    self.assertEqual(sorted(digits.findall(text)), sorted(digits.findall(en)))
                    self.assertEqual(text.count("\n"), en.count("\n"))
                    self.assertNotIn('"', text)

    def test_files_use_the_game_folders_and_headers(self):
        files = gen_mod.outputs(TABLES)
        for lang in ["english", "simp_chinese", *gen_mod.TRANSLATED_LANGS]:
            path = gen_mod.MOD / f"localization/{lang}/ea_generated_l_{lang}.yml"
            self.assertTrue(files[path].startswith(f"{gen_mod.BOM}l_{lang}:\n"), lang)
        self.assertIn("braz_por", gen_mod.TRANSLATED_LANGS)

    def test_a_missing_translation_stops_the_generator(self):
        table = dict(self.TRANSLATIONS["german"])
        del table["Back"]
        with self.assertRaisesRegex(ValueError, "german.json has no translation for: 'Back'"):
            gen_mod.write_loc(gen_mod.settings_menus(), "german", table)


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

    def test_choices_without_technology_are_left_alone(self):
        self.assertEqual(group("building_university", "pmg_university_academia").kind, "skip")
        self.assertEqual(group("building_university", "pmg_base_building_university").kind, "ladder")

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
        self.assertEqual(managed["building_government_administration"], "bureaucracy")
        self.assertEqual(managed["building_construction_sector"], "construction")
        self.assertEqual(managed["building_university"], "universities")
        for never in ("building_barrack",
                      "building_trade_center", "building_eiffel_tower"):
            self.assertNotIn(never, managed)

    def test_producers(self):
        prods = gen_mod.producers(TABLES, gen_mod.managed_buildings(TABLES))
        self.assertEqual(prods["sugar"], ["building_sugar_plantation"])
        self.assertIn("building_wheat_farm", prods["grain"])
        self.assertNotIn("gold", prods)  # not traded


class TechnologyTest(unittest.TestCase):
    """can_construct_building doesn't check technology, so the build checks must."""

    TRIGGERS = gen_mod.outputs(TABLES)[gen_mod.MOD / "common/scripted_triggers/ea_generated_triggers.txt"]

    def trigger(self, name):
        m = re.search(rf"^{name} = {{\n(.*?)^}}", self.TRIGGERS, re.M | re.S)
        self.assertIsNotNone(m, name)
        return m.group(1)

    def test_new_synthetics_plant_needs_aniline(self):
        body = self.trigger("ea_build_new_synthetics_plant")
        self.assertIn("owner = { has_technology_researched = aniline }", body)
        self.assertLess(body.index("has_technology_researched"), body.index("can_construct_building"))

    def test_every_build_check_asks_for_its_technology(self):
        for name, tech in (("ea_build_grow_steel_mill", "steelworking"),
                           ("ea_build_new_steel_mill", "steelworking"),
                           ("ea_build_local_railway", "railways")):
            with self.subTest(name=name):
                self.assertIn(f"owner = {{ has_technology_researched = {tech} }}", self.trigger(name))

    def test_a_building_without_technology_gets_no_check(self):
        self.assertEqual(TABLES["buildings"]["building_logging_camp"]["unlocking_technologies"], [])
        for kind in ("grow", "new"):
            self.assertNotIn("has_technology_researched", self.trigger(f"ea_build_{kind}_logging_camp"))


class EdgeCaseTest(unittest.TestCase):
    """Upgrades, war, inputs, rival producers and banned methods (Dec 29 review)."""

    FILES = gen_mod.outputs(TABLES)
    TRIGGERS = FILES[gen_mod.MOD / "common/scripted_triggers/ea_generated_triggers.txt"]
    EFFECTS = FILES[gen_mod.MOD / "common/scripted_effects/ea_generated_effects.txt"]

    def block(self, text, name):
        m = re.search(rf"^{name} = {{\n(.*?)^}}", text, re.M | re.S)
        self.assertIsNotNone(m, name)
        return m.group(1)

    def test_upgrade_checks_ask_for_technology_and_laws(self):
        check = self.block(self.TRIGGERS, "ea_can_upgrade_tobacco_plantation")
        self.assertIn("owner = { has_technology_researched = pumpjacks }", check)
        self.assertIn("owner = { NOT = { has_law = law_type:law_censorship } }", check)
        upgrade = self.block(self.EFFECTS, "ea_upgrade_tobacco_plantation")
        self.assertIn("owner = { NOT = { has_law = law_type:law_censorship } }", upgrade)

    def test_step_back_to_the_base_method_checks_its_laws(self):
        revert = self.block(self.EFFECTS, "ea_revert_tobacco_plantation")
        line = next(ln for ln in revert.splitlines() if "limit" in ln and "worker_exploitation_tobacco" in ln)
        self.assertIn("owner = { NOT = { has_law = law_type:law_worker_protections } }", line)

    def test_a_banned_recorded_method_releases_the_group(self):
        state = self.block(self.EFFECTS, "ea_revert_state")
        line = next(ln for ln in state.splitlines() if "var:ea_r_tobacco_plantation_2 = 2 " in ln)
        self.assertIn("NOT = { is_production_method_active = { building_type = building_tobacco_plantation "
                      "production_method = lectors_tobacco } }", line)
        self.assertIn("has_law = law_type:law_censorship", line)
        self.assertIn("remove_variable = ea_r_tobacco_plantation_2", line)

    def test_no_new_military_factories_at_war(self):
        ammo = self.block(self.EFFECTS, "ea_build_ammunition")
        grow, new = ammo.split("else_if")
        self.assertNotIn("is_at_war", grow)
        self.assertIn("is_at_war = no", new)
        self.assertNotIn("is_at_war", self.block(self.EFFECTS, "ea_build_grain"))

    def test_new_buildings_need_their_inputs(self):
        steel = self.block(self.TRIGGERS, "ea_build_new_steel_mill")
        for good in ("iron", "coal"):
            self.assertIn(f"NOT = {{ ea_bad_{good} = yes }}", steel)
        self.assertNotIn("ea_bad", self.block(self.TRIGGERS, "ea_build_grow_steel_mill"))
        self.assertIn("NOT = { ea_bad_coal = yes }", self.block(self.TRIGGERS, "ea_build_local_power_plant"))
        self.assertIn("ea_bad_hardwood = {", self.TRIGGERS)

    def test_new_building_skips_states_with_a_rival_producer(self):
        wheat = self.block(self.TRIGGERS, "ea_build_new_wheat_farm")
        for rival in ("maize_farm", "millet_farm", "rice_farm", "rye_farm"):
            self.assertIn(f"NOT = {{ has_building = building_{rival} }}", wheat)
        self.assertEqual(self.block(self.TRIGGERS, "ea_build_new_steel_mill").count("has_building"), 1)


class PictureTest(unittest.TestCase):
    def test_picks_a_factory_and_skips_unhappy_scenes(self):
        pics = {"media_aliases": ["unspecific_factory_fire", "europenorthamerica_factory_workers", "unspecific_trains"]}
        self.assertEqual(gen_mod.pick_picture(pics), ("video", "europenorthamerica_factory_workers"))

    def test_textures_and_no_data(self):
        self.assertEqual(gen_mod.pick_picture({"textures": ["gfx/event_pictures/industrial_town.dds"]}),
                         ("texture", "gfx/event_pictures/industrial_town.dds"))
        self.assertIsNone(gen_mod.pick_picture({}))


class SettingsWindowTest(unittest.TestCase):
    def setUp(self):
        self.menus = gen_mod.settings_menus()

    def test_one_decision_opens_the_main_menu(self):
        text = gen_mod.write_decisions()
        self.assertEqual(text.count(" = {\n"), 1)
        self.assertIn("trigger_event = { id = ea_settings.1 popup = yes }", text)

    def test_every_menu_has_a_default_and_reachable_targets(self):
        numbers = {m.number for m in self.menus}
        for m in self.menus:
            self.assertEqual(sum(o.default for o in m.options), 1, m.event)
            for o in m.options:
                self.assertTrue(o.goto is None or o.goto in numbers)
                self.assertTrue(o.en and o.zh)

    def test_switches_show_exactly_one_side(self):
        for m in self.menus:
            for o in m.options:
                for cond in o.shown:
                    negated = cond[len("NOT = { "):-2] if cond.startswith("NOT = {") else f"NOT = {{ {cond} }}"
                    self.assertTrue(any(negated in other.shown for other in m.options), (m.event, cond))

    def test_ai_setting_is_global_and_off_by_default(self):
        main = next(m for m in self.menus if m.number == gen_mod.MAIN)
        turn_on = next(o for o in main.options if "NOT = { has_global_variable = ea_ai_on }" in o.shown)
        self.assertIn("set_global_variable = { name = ea_ai_on value = 1 }", turn_on.then)
        self.assertEqual(turn_on.zh, "也为AI国家运行：关闭（点击开启）")

    def test_bureaucracy_switch_is_on_by_default(self):
        main = next(m for m in self.menus if m.number == gen_mod.MAIN)
        on = next(o for o in main.options if "NOT = { has_variable = ea_bureaucracy_off }" in o.shown)
        self.assertEqual(on.zh, "行政力：自动补足（点击关闭）")

    def test_school_switch_is_on_by_default(self):
        main = next(m for m in self.menus if m.number == gen_mod.MAIN)
        on = next(o for o in main.options if "NOT = { has_variable = ea_schools_off }" in o.shown)
        self.assertEqual(on.zh, "学校投入：自动（点击关闭）")

    def test_no_advanced_menu(self):
        self.assertEqual([m.number for m in self.menus], [1, 2, 3])


if __name__ == "__main__":
    unittest.main()
