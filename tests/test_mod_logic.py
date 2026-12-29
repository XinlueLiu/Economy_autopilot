"""Checks on the hand-written mod logic, run with: python3 -m unittest discover -s tests"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import gen_mod  # noqa: E402
import gen_tables  # noqa: E402

MOD = ROOT / "mod" / "economy_autopilot"


def load(rel):
    return dict(gen_tables.parse((MOD / rel).read_text(encoding="utf-8").lstrip("\ufeff")))


EFFECTS = load("common/scripted_effects/ea_effects.txt")
TRIGGERS = load("common/scripted_triggers/ea_triggers.txt")


def keys(block):
    return [k for k, _ in block]


class MonthlyPassTest(unittest.TestCase):
    def test_construction_then_bureaucracy_then_the_rest(self):
        order = keys(EFFECTS["ea_monthly_pass"])
        self.assertLess(order.index("ea_build_construction"), order.index("ea_build_bureaucracy"))
        self.assertLess(order.index("ea_build_bureaucracy"), order.index("ea_build_university"))
        self.assertLess(order.index("ea_build_university"), order.index("if", order.index("ea_build_university")))

    def test_counters_reset_each_month(self):
        self.assertIn("set_variable", keys(EFFECTS["ea_monthly_pass"]))
        self.assertEqual(keys(EFFECTS["ea_build_bureaucracy"])[0], "set_variable")


class QueueTest(unittest.TestCase):
    def test_government_builds_check_the_government_queue(self):
        text = (MOD / "common/scripted_triggers/ea_triggers.txt").read_text(encoding="utf-8")
        gov_ok = text[text.index("ea_gov_queue_ok = {"):]
        self.assertIn("construction_queue_num_queued_government_levels < 1", gov_ok[:200])
        for name in ("ea_build_university", "ea_build_bureaucracy"):
            body = (MOD / "common/scripted_effects/ea_effects.txt").read_text(encoding="utf-8")
            section = body[body.index(f"{name} = {{"):]
            section = section[: section.index("\n}\n")]
            self.assertNotIn("ea_queue_ok", section.replace("ea_gov_queue_ok", ""), name)


    def test_bureaucracy_never_skips_the_queue_limit(self):
        text = (MOD / "common/scripted_triggers/ea_triggers.txt").read_text(encoding="utf-8")
        room = text[text.index("ea_admin_room = {"):]
        room = room[: room.index("\n}\n")]
        self.assertIn("ea_gov_queue_ok = yes", room)
        self.assertNotIn("bureaucracy < -500\n\t}", room)

    def test_government_queue_has_a_level_backstop(self):
        text = (MOD / "common/scripted_triggers/ea_triggers.txt").read_text(encoding="utf-8")
        gov_ok = text[text.index("ea_gov_queue_ok = {"):]
        self.assertIn("construction_queue_num_queued_government_levels < 60", gov_ok[:400])


class SchoolTest(unittest.TestCase):
    def test_raise_and_lower_thresholds_differ(self):
        text = (MOD / "common/scripted_effects/ea_effects.txt").read_text(encoding="utf-8")
        section = text[text.index("ea_school_funding = {"):]
        self.assertIn("bureaucracy > 100", section)
        self.assertIn("ea_short_of_bureaucracy = yes", section)


class GeneratedTest(unittest.TestCase):
    def test_stale_records_are_dropped_when_the_building_is_gone(self):
        text = gen_mod.write_effects(*self._args())
        self.assertIn("NOT = { has_building = building_food_industry } has_variable = ea_r_food_industry_0", text)

    def test_logs_only_for_players(self):
        saved, gen_mod.DEBUG_LOG = gen_mod.DEBUG_LOG, True
        try:
            text = gen_mod.write_effects(*self._args())
        finally:
            gen_mod.DEBUG_LOG = saved
        lines = [line for line in text.splitlines() if "debug_log" in line]
        self.assertTrue(lines)
        for line in lines:
            self.assertIn("is_player = yes", line)

    def test_release_build_writes_no_log_lines(self):
        saved, gen_mod.DEBUG_LOG = gen_mod.DEBUG_LOG, False
        try:
            text = gen_mod.write_effects(*self._args())
        finally:
            gen_mod.DEBUG_LOG = saved
        self.assertNotIn("debug_log", text)

    def _args(self):
        tables = gen_mod.load_tables()
        managed = gen_mod.managed_buildings(tables)
        return tables, managed, gen_mod.producers(tables, managed)


if __name__ == "__main__":
    unittest.main()


class ConstructionRuleTest(unittest.TestCase):
    def section(self, name):
        body = (MOD / "common/scripted_effects/ea_effects.txt").read_text(encoding="utf-8")
        section = body[body.index(f"{name} = {{"):]
        return section[: section.index("\n}\n")]

    def test_two_months_cap_and_inputs_before_building(self):
        text = self.section("ea_build_construction")
        first = text.index("NOT = { has_variable = ea_cs_strike }")
        self.assertLess(first, text.index("ea_cs_under_cap = no"))
        self.assertLess(text.index("ea_cs_under_cap = no"), text.index("ea_cs_inputs_ok = no"))
        self.assertLess(text.index("ea_cs_inputs_ok = no"), text.index("ea_build_one_construction = yes"))

    def test_short_queue_clears_the_first_month_mark(self):
        text = self.section("ea_build_construction")
        short = text[text.index("ea_construction_short = no"):text.index("ea_log_cs_queue_short")]
        self.assertIn("remove_variable = ea_cs_strike", short)

    def test_queued_levels_count_toward_the_cap(self):
        text = self.section("ea_queue_construction")
        self.assertIn("change_variable = { name = ea_cs_recent add = 1 }", text)
        self.assertIn("set_variable = { name = ea_cs_recent_timer value = 1 days = 180 }", text)


class PushRoomTest(unittest.TestCase):
    def test_push_runs_after_the_build_pass_and_under_half_the_queue(self):
        order = (MOD / "common/scripted_effects/ea_effects.txt").read_text(encoding="utf-8")
        self.assertLess(order.index("ea_build_pass = yes"), order.index("ea_push_pass = yes"))
        text = (MOD / "common/scripted_triggers/ea_triggers.txt").read_text(encoding="utf-8")
        room = text[text.index("ea_push_room = {"):]
        room = room[: room.index("\n}\n")]
        self.assertIn("ea_build_room = yes", room)
        self.assertIn("construction_queue_government_duration < 13", room)
        self.assertIn("NOT = { has_variable = ea_push_done }", room)


class UniversityRuleTest(unittest.TestCase):
    def section(self, name):
        body = (MOD / "common/scripted_effects/ea_effects.txt").read_text(encoding="utf-8")
        section = body[body.index(f"{name} = {{"):]
        return section[: section.index("\n}\n")]

    def test_one_in_the_queue_at_a_time(self):
        text = self.section("ea_build_university")
        pending = text.index("has_variable = ea_uni_pending\n\t\t\t\t\tea_uni_under_construction = yes")
        self.assertLess(pending, text.index("ea_queue_university = yes"))

    def test_mild_adds_the_wait_and_the_cap(self):
        text = self.section("ea_build_university")
        self.assertIn("has_variable = ea_uni_mild\n\t\t\t\thas_variable = ea_uni_wait", text)
        self.assertIn("has_variable = ea_uni_mild\n\t\t\t\tea_uni_under_cap = no", text)
        self.assertLess(text.index("ea_uni_under_cap = no"), text.index("ea_queue_university = yes"))

    def test_queueing_sets_the_note_and_the_wait(self):
        text = self.section("ea_queue_university")
        self.assertIn("set_variable = { name = ea_uni_pending value = 1 days = 180 }", text)
        self.assertIn("set_variable = { name = ea_uni_wait value = 1 days = 90 }", text)

    def test_note_clears_after_the_build_is_seen_and_gone(self):
        text = self.section("ea_build_university")
        start = text[: text.index("ea_manage_universities")]
        self.assertIn("set_variable = { name = ea_uni_seen value = 1 }", start)
        self.assertIn("remove_variable = ea_uni_pending", start)

