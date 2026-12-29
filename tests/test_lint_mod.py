"""Tests for tools/lint_mod.py, run with: python3 -m unittest discover -s tests"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import lint_mod  # noqa: E402

NAMES = json.loads((ROOT / "data" / "script_names.json").read_text(encoding="utf-8"))
TABLES = json.loads((ROOT / "data" / "tables.json").read_text(encoding="utf-8"))
BOM = "\ufeff"


PICS_PATH = ROOT / "data" / "event_pictures.json"
PICTURES = json.loads(PICS_PATH.read_text(encoding="utf-8")) if PICS_PATH.exists() else None


class RealModTest(unittest.TestCase):
    def test_mod_is_clean(self):
        self.assertEqual(lint_mod.Linter(NAMES, TABLES, pictures=PICTURES).run(), [])


class CatchesTest(unittest.TestCase):
    """A tiny mod with one mistake at a time."""

    def lint(self, effects="", triggers="", decisions="", on_actions="", loc=True, bom=True, events="", pictures=None):
        tmp = Path(tempfile.mkdtemp())
        files = {
            "common/scripted_effects/e.txt": effects,
            "common/scripted_triggers/t.txt": triggers,
            "common/decisions/d.txt": decisions,
            "common/on_actions/o.txt": on_actions,
            "events/ev.txt": events,
        }
        for rel, text in files.items():
            path = tmp / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text((BOM if bom else "") + text, encoding="utf-8")
        if loc:
            for lang, head in lint_mod.LANGS.items():
                path = tmp / "localization" / lang / f"x_l_{lang}.yml"
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(BOM + head + '\n dec_a: "A"\n dec_a_desc: "B"\n', encoding="utf-8")
        return lint_mod.Linter(NAMES, TABLES, mod=tmp, pictures=pictures).run()

    def assertCaught(self, problems, fragment):
        self.assertTrue(any(fragment in p for p in problems), problems)

    def test_clean_example(self):
        effects = (
            "my_e = { every_scope_state = { limit = { has_building = building_food_industry my_t = yes } "
            "activate_production_method = { building_type = building_food_industry production_method = pm_sweeteners } } }"
        )
        triggers = "my_t = { market = { mg:sugar = { market_goods_pricier < 0.1 } } var:x = 1 }"
        self.assertEqual(self.lint(effects, triggers), [])

    def test_unknown_effect(self):
        self.assertCaught(self.lint(effects="my_e = { make_money_fast = yes }"), "unknown effect make_money_fast")

    def test_trigger_in_effect_block(self):
        self.assertCaught(self.lint(effects="my_e = { is_player = yes }"), "(a trigger)")

    def test_scripted_trigger_in_effect_block(self):
        problems = self.lint(effects="my_e = { my_t = yes }", triggers="my_t = { always = yes }")
        self.assertCaught(problems, "used in an effect block")

    def test_unknown_building_and_method(self):
        self.assertCaught(self.lint(triggers="t = { has_building = building_moon_base }"), "unknown building")
        problems = self.lint(
            effects="e = { every_scope_state = { activate_production_method = { "
            "building_type = building_iron_mine production_method = pm_sweeteners } } }"
        )
        self.assertCaught(problems, "is not a method of building_iron_mine")

    def test_build_check_without_technology(self):
        problems = self.lint(triggers="t = { can_construct_building = building_synthetics_plant }")
        self.assertCaught(problems, "without has_technology_researched = aniline")
        ok = "t = { owner = { has_technology_researched = aniline } can_construct_building = building_synthetics_plant }"
        self.assertEqual(self.lint(triggers=ok), [])
        self.assertEqual(self.lint(triggers="t = { can_construct_building = building_logging_camp }"), [])

    def test_method_check_without_technology_or_law(self):
        pm = "can_activate_production_method = { building_type = building_tobacco_plantation production_method = %s }"
        self.assertCaught(self.lint(triggers="t = { %s }" % (pm % "radio_stations_tobacco")),
                          "without has_technology_researched = radio")
        self.assertCaught(self.lint(triggers="t = { %s }" % (pm % "lectors_tobacco")),
                          "without NOT has_law = law_type:law_censorship")
        ok = "t = { %s owner = { NOT = { has_law = law_type:law_censorship } } }" % (pm % "lectors_tobacco")
        self.assertEqual(self.lint(triggers=ok), [])

    def test_unknown_good(self):
        self.assertCaught(self.lint(triggers="t = { market = { mg:unobtainium = { always = yes } } }"), "unknown good")

    def test_if_needs_limit(self):
        self.assertCaught(self.lint(effects="e = { if = { set_variable = { name = x value = 1 } } }"), "without limit")

    def test_decision_needs_text_in_both_languages(self):
        decision = "dec_b = { is_shown = { always = yes } when_taken = { set_variable = { name = x value = 1 } } }"
        self.assertCaught(self.lint(decisions=decision), "missing dec_b_desc")

    def test_decision_ai_chance_is_a_script_value(self):
        base = 'dec_a = { is_shown = { always = yes } when_taken = { } ai_chance = { base = 0 } }'
        self.assertCaught(self.lint(decisions=base), "unknown ai_chance key base")
        good = 'dec_a = { is_shown = { always = yes } when_taken = { } ai_chance = { value = 0 } }'
        self.assertEqual(self.lint(decisions=good), [])

    def test_unknown_decision_key(self):
        bad = 'dec_a = { is_shown = { always = yes } cooldown_weeks = 3 }'
        self.assertCaught(self.lint(decisions=bad), "unknown decision key cooldown_weeks")

    def test_hooking_a_game_on_action_with_effect(self):
        self.assertCaught(self.lint(on_actions="on_monthly_pulse_country = { effect = { } }"), "hook with on_actions")
        self.assertCaught(self.lint(on_actions="on_monthly_pulse_country = { on_actions = { nope } }"), "unknown on_action")

    def test_events(self):
        good = ("namespace = my\nmy.1 = { type = country_event title = dec_a desc = dec_a_desc "
                "option = { name = dec_a default_option = yes hidden_effect = { trigger_event = { id = my.1 popup = yes } } } }")
        self.assertEqual(self.lint(events=good), [])
        self.assertCaught(self.lint(events=good.replace("title", "headline")), "unknown event key headline")
        self.assertCaught(self.lint(events=good.replace("id = my.1", "id = my.9")), "unknown event my.9")
        self.assertCaught(self.lint(events=good.replace("name = dec_a", "name = nope")), "missing nope")
        self.assertCaught(self.lint(events=good.replace("namespace = my", "namespace = other")), "not in a namespace")
        self.assertCaught(self.lint(events=good.replace("country_event", "province_event")), "type must be")

    def test_event_picture_must_be_one_the_game_ships(self):
        ev = ("namespace = my\nmy.1 = { type = country_event title = dec_a desc = dec_a_desc "
              'event_image = { video = "factory_floor" } option = { name = dec_a } }')
        self.assertCaught(self.lint(events=ev), "can't be checked")
        self.assertEqual(self.lint(events=ev, pictures={"media_aliases": ["factory_floor"]}), [])
        self.assertCaught(self.lint(events=ev, pictures={"media_aliases": ["other"]}), "not one the game ships")

    def test_missing_bom(self):
        self.assertCaught(self.lint(effects="e = { }", bom=False), "missing UTF-8 BOM")


if __name__ == "__main__":
    unittest.main()
