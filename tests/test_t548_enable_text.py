"""TASKS-548 item 3 (option a): `enable`'s refusal while Track Changes is off points only at routes the locks let
through. On the record site of test_t528_install.

Run with `python -m pytest tests/test_t548_enable_text.py` from the repository root.
"""

import csv
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from test_t528_install import TRACK, WO_WORKFLOW, RecordSite  # noqa: E402

from rnd_warehouse_management.rnd_warehouse_management import pp_workflow as W  # noqa: E402

SETTER = "Production Plan-main-track_changes"
RECORD = '{"Production Plan": {"copied": [], "added": []}}'


def tr(text, *a, **k):
    return f"[es]{text}" if k.get("lang") == "es" else text


def enable(site):
    said = []
    with mock.patch.object(W, "say", side_effect=said.append), mock.patch.object(W, "_", side_effect=tr):
        W.enable()
    return said


def line(text, name):
    return f"[es]{text}".format(name, "[es]System Manager") + " / " + text.format(name, "System Manager")


class TestEachCaseItsText(unittest.TestCase):
    def test_the_recorded_setter_deleted_disable_then_enable_and_it_works(self):
        with (
            RecordSite([WO_WORKFLOW]) as site,
            mock.patch.object(
                W.perm_rows, "grant", side_effect=lambda key, *a, **k: site.defaults.update({key: RECORD})
            ),
            mock.patch.object(W.perm_rows, "revoke", side_effect=lambda key, **k: site.defaults.pop(key, None)),
        ):
            enable(site)
            del site.records[("Property Setter", SETTER)]  # a database write while installed
            site.writes = []
            said = enable(site)
            self.assertIn(line(W.TRACK_MISSING_ENABLE_TEXT, SETTER), said)
            self.assertEqual(site.writes, [])
            with mock.patch.object(W, "say"):
                W.disable()  # the way out the text names
            said = enable(site)
            ps = site.find("Property Setter", TRACK)
            self.assertEqual((ps["value"], int(ps["is_system_generated"])), ("1", 1))
            self.assertEqual(site.defaults[W.TRACK_KEY], SETTER)

    def test_a_setter_saying_0_while_installed_with_the_box_off_says_disable_first(self):
        own_off = dict(TRACK, doctype="Property Setter", name=SETTER, value="0", is_system_generated=0)
        with RecordSite([WO_WORKFLOW, own_off]) as site, mock.patch.object(W.perm_rows, "grant"):
            site.defaults[W.RIGHTS_KEY] = RECORD  # installed; the Workflow record absent or off
            said = enable(site)
            self.assertIn(line(W.TRACK_OFF_LOCKED_ENABLE_TEXT, SETTER), said)

    def test_a_setter_saying_0_with_nothing_locked_says_customize_form(self):
        own_off = dict(TRACK, doctype="Property Setter", name=SETTER, value="0", is_system_generated=0)
        with RecordSite([WO_WORKFLOW, own_off]) as site, mock.patch.object(W.perm_rows, "grant"):
            said = enable(site)
            self.assertIn(line(W.TRACK_OFF_ENABLE_TEXT, SETTER), said)

    def test_spanish_rows(self):
        path = os.path.join(os.path.dirname(HERE), "rnd_warehouse_management", "translations", "es.csv")
        keys = {r[0]: r[1] for r in csv.reader(open(path, encoding="utf-8"))}
        for text in (W.TRACK_MISSING_ENABLE_TEXT, W.TRACK_OFF_LOCKED_ENABLE_TEXT):
            self.assertEqual(keys[text].count("{"), 2)
            self.assertIn("disable", keys[text])


if __name__ == "__main__":
    unittest.main()
