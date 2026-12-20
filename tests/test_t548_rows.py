"""TASKS-548 items 1 and 2, on the plan harness of test_t528_pp_workflow.

Item 1: a Version row nested deeper than json's C scanner allows (VM3: ~200,000 levels, ~400 KB) raises
RecursionError in json.loads; it counts as unreadable (a watched edit by its owner). 50,000 levels parse, and
`readable` reads such a structure without recursing.
Item 2: the owner of an unreadable row must be an existing, enabled User other than Guest to count as its editor;
otherwise the plan fails closed for that round. A readable row keeps its owner as editor whatever their state now.

Run with `python -m pytest tests/test_t548_rows.py` from the repository root.
"""

import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import frappe.model.workflow as fw  # noqa: E402
from test_t528_pp_workflow import Site, W  # noqa: E402
from test_t541_ruling84 import edit, requested  # noqa: E402


def nested(levels, inner="1"):
    return '{"a":' * levels + inner + "}" * levels


DEEP = nested(200_000)  # VM3's row: json.loads raises RecursionError


def unreadable(s, name, owner, data):
    s.put_version(name, owner, [])
    s.record[-1]["data"] = data


class TestItem1ADeepRow(unittest.TestCase):
    def test_the_row_is_what_vm3_made(self):
        with self.assertRaises(RecursionError):
            json.loads(DEEP)

    def test_its_owner_is_refused_another_confirms(self):
        with Site() as s:
            name = requested(s, owner="u-planner2", requester="u-planner")
            unreadable(s, name, "u-all", DEEP)
            with self.assertRaises(fw.WorkflowPermissionError) as caught:
                s.act("u-all", name, W.CONFIRM_PRODUCTION)
            self.assertIn("a record that cannot be read", str(caught.exception))
            s.act("u-prod", name, W.CONFIRM_PRODUCTION)
            self.assertEqual(s.row(name)["workflow_state"], W.CONFIRMED)

    def test_owned_by_nobody_it_fails_closed_then_the_way_out(self):
        with Site() as s:
            name = requested(s, owner="u-planner2", requester="u-planner")
            unreadable(s, name, "Administrator-gone", DEEP)
            with self.assertRaises(fw.WorkflowPermissionError) as caught:
                s.act("u-prod", name, W.CONFIRM_PRODUCTION)
            self.assertIn("cannot be read and names no existing user", str(caught.exception))
            s.act("u-prod", name, W.SEND_BACK)
            s.act("u-planner", name, W.REQUEST)
            s.act("u-prod", name, W.CONFIRM_PRODUCTION)
            self.assertEqual(s.row(name)["workflow_state"], W.CONFIRMED)

    def test_50000_levels_parse_and_readable_does_not_recurse(self):
        for data, want in (
            (json.loads(nested(50_000)), True),  # a dict with no diff key: readable, no watched change
            ({"changed": json.loads("[" * 50_000 + "]" * 50_000)}, False),
            ({"comment": json.loads(nested(50_000))}, True),
        ):
            with self.subTest(want=want):
                self.assertIs(W.readable(data), want)

    def test_a_50000_level_row_reads_and_stops_nobody(self):
        with Site() as s:
            name = requested(s, owner="u-planner2", requester="u-planner")
            unreadable(s, name, "u-all", nested(50_000))
            s.act("u-all", name, W.CONFIRM_PRODUCTION)  # readable, no watched change: u-all is no editor
            self.assertEqual(s.row(name)["workflow_state"], W.CONFIRMED)


class TestItem2WhoCountsAsTheOwner(unittest.TestCase):
    def test_guest_or_disabled_owner_over_an_older_real_edit_fails_closed_for_everyone(self):
        for owner in ("Guest", "u-both"):
            with self.subTest(owner=owner), Site() as s:
                name = s.add(owner="u-planner2")
                edit(s, "u-all", name)  # the real latest watched edit
                s.act("u-planner", name, W.REQUEST)
                if owner == "u-both":
                    s.disabled_users.add("u-both")
                unreadable(s, name, owner, "{not json")
                for user in ("u-all", "u-prod"):
                    with self.assertRaises(fw.WorkflowPermissionError) as caught:
                        s.act(user, name, W.CONFIRM_PRODUCTION)
                    self.assertIn("cannot be read and names no existing user", str(caught.exception))
                s.act("u-prod", name, W.SEND_BACK)
                s.act("u-planner", name, W.REQUEST)
                s.act("u-prod", name, W.CONFIRM_PRODUCTION)
                self.assertEqual(s.row(name)["workflow_state"], W.CONFIRMED)

    def test_a_ghost_row_never_shadows_the_real_latest_editor(self):
        """The second read's four cases: u-all's watched edit, then an unreadable row owned by Guest or by a disabled
        user, either before the request or after it with the way out moving the request past it. u-all stays the
        latest editor and is refused; a third user confirms."""
        for owner in ("Guest", "u-both"):
            for where in ("before the request", "after it, then the way out"):
                with self.subTest(owner=owner, where=where), Site() as s:
                    s.disabled_users.add("u-both")
                    name = s.add(owner="u-planner2")
                    edit(s, "u-all", name)
                    if where == "before the request":
                        unreadable(s, name, owner, "{not json")
                        s.act("u-planner", name, W.REQUEST)
                    else:
                        s.act("u-planner", name, W.REQUEST)
                        unreadable(s, name, owner, "{not json")
                        with self.assertRaises(fw.WorkflowPermissionError):  # the round fails closed first
                            s.act("u-prod", name, W.CONFIRM_PRODUCTION)
                        s.act("u-prod", name, W.SEND_BACK)
                        s.act("u-planner", name, W.REQUEST)
                    with self.assertRaises(fw.WorkflowPermissionError) as caught:
                        s.act("u-all", name, W.CONFIRM_PRODUCTION)
                    self.assertIn("you made the latest change", str(caught.exception))
                    s.act("u-prod", name, W.CONFIRM_PRODUCTION)
                    self.assertEqual(s.row(name)["workflow_state"], W.CONFIRMED)

    def test_administrator_counts_as_a_real_owner(self):
        with Site() as s:
            name = requested(s, owner="u-planner2", requester="u-planner")
            unreadable(s, name, "Administrator", "{not json")
            with self.assertRaises(fw.WorkflowPermissionError) as caught:
                s.act("Administrator", name, W.CONFIRM_PRODUCTION)
            self.assertIn("you made the latest change to a record that cannot be read", str(caught.exception))
            s.act("u-prod", name, W.CONFIRM_PRODUCTION)
            self.assertEqual(s.row(name)["workflow_state"], W.CONFIRMED)

    def test_a_readable_edit_by_a_user_disabled_after_it_still_counts(self):
        with Site() as s:
            name = s.add(owner="u-planner2")
            edit(s, "u-all", name)
            s.act("u-planner", name, W.REQUEST)
            s.disabled_users.add("u-all")  # disabled after the honest edit
            with self.assertRaises(fw.WorkflowPermissionError) as caught:
                s.act("u-all", name, W.CONFIRM_PRODUCTION)
            self.assertIn("you made the latest change", str(caught.exception))
            self.assertNotIn("cannot be read", str(caught.exception))
            s.act("u-prod", name, W.CONFIRM_PRODUCTION)  # nobody else is stopped
            self.assertEqual(s.row(name)["workflow_state"], W.CONFIRMED)

    def test_a_readable_edit_newer_than_the_request_by_a_since_disabled_user_stops_only_that_user(self):
        """A readable watched edit recorded after the request without a reset (e.g. saved while the box was off,
        TASKS-544 SF2), its author disabled since: that author stays the editor; nobody else is stopped."""
        with Site() as s:
            name = requested(s, owner="u-planner2", requester="u-planner")
            s.put_version(name, "u-both", [["reserve_stock", 0, 1]])
            s.disabled_users.add("u-both")
            with self.assertRaises(fw.WorkflowPermissionError) as caught:
                s.act("u-both", name, W.CONFIRM_PRODUCTION)
            self.assertIn("you made the latest change", str(caught.exception))
            s.act("u-prod", name, W.CONFIRM_PRODUCTION)
            self.assertEqual(s.row(name)["workflow_state"], W.CONFIRMED)

    def test_real_user(self):
        with Site() as s:
            s.disabled_users.add("u-both")
            self.assertEqual(
                [W.real_user(u) for u in ("u-prod", "Administrator", "Guest", "u-both", "u-deleted", "", None)],
                [True, True, False, False, False, False, False],
            )


if __name__ == "__main__":
    unittest.main()
