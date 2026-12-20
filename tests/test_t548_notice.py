"""TASKS-548 item 6: the reset notice. From Awaiting Production (requested, never confirmed) it says the change
cancelled the request and names the role that requests again; from Confirmed it stays as it was. Both languages.

Run with `python -m pytest tests/test_t548_notice.py` from the repository root.
"""

import csv
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import frappe  # noqa: E402
from test_t528_pp_workflow import Site, W, rest_put  # noqa: E402
from test_t532_reset_on_edit import Said, at  # noqa: E402


def tr(text, *a, **k):
    return f"[es]{text}" if k.get("lang") == "es" else text


def notice(state):
    with Site() as s:
        name = at(s, state)
        s.as_user("u-planner")
        said = Said()
        with mock.patch.object(frappe, "msgprint", said), mock.patch.object(W, "_", side_effect=tr):
            rest_put(name, {"reserve_stock": 1})
        assert s.row(name)["workflow_state"] == W.DRAFT
    ((msg, _kw),) = said.calls
    return name, msg


class TestTheResetNotice(unittest.TestCase):
    def test_from_awaiting_production_the_request_was_cancelled(self):
        name, msg = notice(W.AWAIT_PRODUCTION)
        self.assertEqual(
            msg,
            f"[es]{W.REQUEST_RESET_TEXT}".format(name, "[es]Reserve Stock", "[es]Planeacion")
            + "<br>"
            + W.REQUEST_RESET_TEXT.format(name, "Reserve Stock", "Planeacion"),
        )
        self.assertNotIn("confirm it again", msg)

    def test_from_confirmed_it_stays_as_it_was(self):
        name, msg = notice(W.CONFIRMED)
        self.assertEqual(
            msg,
            f"[es]{W.RESET_TEXT}".format(name, "[es]Reserve Stock")
            + "<br>"
            + W.RESET_TEXT.format(name, "Reserve Stock"),
        )

    def test_the_spanish_row(self):
        path = os.path.join(os.path.dirname(HERE), "rnd_warehouse_management", "translations", "es.csv")
        keys = {r[0]: r[1] for r in csv.reader(open(path, encoding="utf-8"))}
        row = keys[W.REQUEST_RESET_TEXT]
        self.assertEqual(row.count("{"), 3)
        self.assertIn("canceló la solicitud", row)
        self.assertIn("solicitar la confirmación de nuevo", row)


if __name__ == "__main__":
    unittest.main()
