"""TASKS-575 item A, ruling 148: the user who gave a Production Plan's (latest) Production confirmation is refused its
submit, on the server, by every route; the Submit transition's condition keeps the button from them (the form's
buttons and `apply_workflow` both come from Frappe's `get_transitions`). The confirmer is read from the plan's stored
field `amb_production_confirmed_by` (written by Confirm Production, emptied by a send-back or a reset), never from
`modified_by`.

On the plan harness of test_t528_pp_workflow (Frappe 16.17.5's REAL workflow, document, submit routes, Version code;
Track Changes on, as `enable` sets it) and, for the Open rows, test_t537_sf2_action_rows' FrappeSite (Frappe's real
`process_workflow_actions`).

Run with `python -m pytest tests/test_t575_confirmer_submit.py` from the repository root.
"""

import json
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import frappe  # noqa: E402
import frappe.model.workflow as fw  # noqa: E402
from test_t528_pp_workflow import ROUTES as SUBMIT_ROUTES  # noqa: E402
from test_t528_pp_workflow import Site, W, frappe_client, rest_put, rest_v1  # noqa: E402
from test_t537_sf2_action_rows import MM, PL, FrappeSite  # noqa: E402

REFUSED = "you confirmed it, so another user with the role Planeacion must submit it"
MISSING = "cannot be submitted: the record of who confirmed it is missing"
ES = os.path.join(ROOT, "rnd_warehouse_management", "translations", "es.csv")


def said(caught):
    return str(caught.exception) + " ".join(str(m.get("message")) for m in frappe.local.message_log)


# --- the routes that name the state Submitted themselves (the plain ones are test_t528's SUBMIT_ROUTES)
def by_button(s, name):
    fw.apply_workflow(s.get_doc(W.DOCTYPE, name), W.SUBMIT)


def by_client_submit_naming_submitted(s, name):
    frappe_client.submit(json.dumps(dict(s.row(name), workflow_state=W.SUBMITTED)))


def by_rest_naming_submitted(s, name):
    with mock.patch.object(
        rest_v1, "get_request_form_data", return_value={"docstatus": 1, "workflow_state": W.SUBMITTED}
    ):
        rest_v1.update_doc(W.DOCTYPE, name)


def by_server_naming_submitted(s, name):
    doc = frappe.get_doc(W.DOCTYPE, name)
    doc.workflow_state = W.SUBMITTED
    doc.submit()


def by_set_value_of_the_state(s, name):
    """A plain save moving Confirmed -> Submitted (no docstatus): refused too, whatever the action."""
    frappe_client.set_value(W.DOCTYPE, name, "workflow_state", W.SUBMITTED)


def by_bulk_approval(s, name):
    logs = []
    with mock.patch.object(fw, "print_workflow_log", side_effect=lambda *a: logs.append(a)):
        fw._bulk_workflow_action([name], W.DOCTYPE, W.SUBMIT)
    if s.row(name)["docstatus"] != 1:
        raise fw.WorkflowTransitionError(f"bulk refused: {logs}")


NAMING_ROUTES = {
    "frappe.client.submit naming Submitted": by_client_submit_naming_submitted,
    "REST update docstatus 1 naming Submitted": by_rest_naming_submitted,
    "server submit() naming Submitted": by_server_naming_submitted,
}
# every route that can submit, with the message each one refuses the confirmer with: this app's sentence, except the
# two that go through `get_transitions` first (the button / apply_workflow, the list's bulk approval), where Frappe's
# own "Not a valid Workflow Action" comes first because the condition leaves Submit out
EVERY_ROUTE = {**SUBMIT_ROUTES, **NAMING_ROUTES}
ACCEPTING_ROUTES = {"workflow Submit (button)": by_button, "bulk approval": by_bulk_approval, **NAMING_ROUTES}


def confirmed(s, confirmer="u-all", owner="u-planner2", requester="u-planner"):
    name = s.add(owner=owner)
    s.act(requester, name, W.REQUEST)
    s.act(confirmer, name, W.CONFIRM_PRODUCTION)
    assert (s.row(name)["workflow_state"], s.row(name)[W.CONFIRMER_FIELD]) == (W.CONFIRMED, confirmer)
    return name


def offered(s, user, name):
    s.as_user(user)
    return [t.action for t in fw.get_transitions(s.get_doc(W.DOCTYPE, name))]


class TestTheConfirmerIsRefused(unittest.TestCase):
    def test_by_every_submit_route_with_this_apps_sentence(self):
        for route, act in EVERY_ROUTE.items():
            with self.subTest(route=route), Site() as s:
                name = confirmed(s, confirmer="u-all")
                s.as_user("u-all")
                with self.assertRaises(frappe.ValidationError) as caught:
                    act(s, name)
                self.assertIn(REFUSED, said(caught))
                self.assertEqual((s.row(name)["docstatus"], s.row(name)["workflow_state"]), (0, W.CONFIRMED))

    def test_a_plain_save_moving_to_submitted_too(self):
        with Site() as s:
            name = confirmed(s, confirmer="u-all")
            s.as_user("u-all")
            with self.assertRaises(fw.WorkflowPermissionError) as caught:
                by_set_value_of_the_state(s, name)
            self.assertIn(REFUSED, str(caught.exception))
            self.assertEqual((s.row(name)["docstatus"], s.row(name)["workflow_state"]), (0, W.CONFIRMED))

    def test_the_button_and_apply_workflow_are_not_offered_submit(self):
        for route, act in (("button", by_button), ("bulk approval", by_bulk_approval)):
            with self.subTest(route=route), Site() as s:
                name = confirmed(s, confirmer="u-all")
                s.as_user("u-all")
                with self.assertRaises(fw.WorkflowTransitionError):
                    act(s, name)
                self.assertEqual((s.row(name)["docstatus"], s.row(name)["workflow_state"]), (0, W.CONFIRMED))

    def test_administrator_who_confirmed_neither_no_exemption(self):
        for route, act in {**EVERY_ROUTE, "button": by_button}.items():
            with self.subTest(route=route), Site() as s:
                name = confirmed(s, confirmer="Administrator")
                s.as_user("Administrator")
                with self.assertRaises(frappe.ValidationError) as caught:
                    act(s, name)
                if route != "button":  # the button: not offered (Frappe's "Not a valid Workflow Action")
                    self.assertIn(REFUSED, said(caught))
                self.assertEqual(s.row(name)["docstatus"], 0)

    def test_a_forged_confirmer_in_the_submitting_payload_does_not_help(self):
        """The STORED field is read: a submit carrying another user's name in the field is refused all the same."""
        with Site() as s:
            name = confirmed(s, confirmer="u-all")
            s.as_user("u-all")
            row = dict(s.row(name), workflow_state=W.SUBMITTED, **{W.CONFIRMER_FIELD: "u-prod"})
            with self.assertRaises(fw.WorkflowPermissionError) as caught:
                frappe_client.submit(json.dumps(row))
            self.assertIn(REFUSED, str(caught.exception))
            self.assertEqual((s.row(name)["docstatus"], s.row(name)[W.CONFIRMER_FIELD]), (0, "u-all"))

    def test_modified_by_is_not_read(self):
        """The plan's last saver is someone else (modified_by), the field names the confirmer: refused; the field
        names someone else and modified_by the submitter: accepted."""
        with Site() as s:
            name = confirmed(s, confirmer="u-all")
            s.store[name]["modified_by"] = "u-planner"
            s.as_user("u-all")
            with self.assertRaises(fw.WorkflowTransitionError):
                by_button(s, name)
            s.store[name]["modified_by"] = "u-all"
            s.as_user("u-planner")
            by_button(s, name)
            self.assertEqual(s.row(name)["docstatus"], 1)


class TestAnotherHolderOfTheRightIsAccepted(unittest.TestCase):
    def test_another_planner_by_every_accepting_route(self):
        for route, act in ACCEPTING_ROUTES.items():
            with self.subTest(route=route), Site() as s:
                name = confirmed(s, confirmer="u-all")
                s.as_user("u-planner")
                act(s, name)
                self.assertEqual(
                    (s.row(name)["docstatus"], s.row(name)["workflow_state"], s.row(name)[W.CONFIRMER_FIELD]),
                    (1, W.SUBMITTED, "u-all"),
                )

    def test_the_requester_and_the_creator_may_submit_as_before(self):
        for submitter in ("u-planner", "u-planner2"):  # requester, creator
            with self.subTest(submitter=submitter), Site() as s:
                name = confirmed(s, confirmer="u-prod", owner="u-planner2", requester="u-planner")
                s.act(submitter, name, W.SUBMIT)
                self.assertEqual(s.row(name)["docstatus"], 1)

    def test_administrator_who_did_not_confirm(self):
        with Site() as s:
            name = confirmed(s, confirmer="u-prod")
            s.act("Administrator", name, W.SUBMIT)
            self.assertEqual(s.row(name)["docstatus"], 1)

    def test_who_lacks_planeacion_is_still_refused_by_the_workflow(self):
        with Site() as s:
            name = confirmed(s, confirmer="u-prod")
            with self.assertRaises(fw.WorkflowTransitionError):
                s.act("u-mfg", name, W.SUBMIT)


class TestTheLatestConfirmationCounts(unittest.TestCase):
    def test_send_back_and_another_confirms_the_first_confirmer_may_submit(self):
        with Site() as s:
            name = confirmed(s, confirmer="u-all")
            s.act("u-prod", name, W.SEND_BACK)
            self.assertEqual(s.row(name)[W.CONFIRMER_FIELD], None)
            s.act("u-planner", name, W.REQUEST)
            s.act("u-prod", name, W.CONFIRM_PRODUCTION)
            self.assertIn(W.SUBMIT, offered(s, "u-all", name))
            s.act("u-all", name, W.SUBMIT)
            self.assertEqual((s.row(name)["docstatus"], s.row(name)[W.CONFIRMER_FIELD]), (1, "u-prod"))

    def test_send_back_and_the_submitter_confirms_now_refused(self):
        with Site() as s:
            name = confirmed(s, confirmer="u-prod")
            self.assertIn(W.SUBMIT, offered(s, "u-all", name))
            s.act("u-prod2", name, W.SEND_BACK)
            s.act("u-planner", name, W.REQUEST)
            s.act("u-all", name, W.CONFIRM_PRODUCTION)
            self.assertNotIn(W.SUBMIT, offered(s, "u-all", name))
            s.as_user("u-all")
            with self.assertRaises(fw.WorkflowPermissionError) as caught:
                by_server_naming_submitted(s, name)
            self.assertIn(REFUSED, str(caught.exception))
            s.act("u-planner", name, W.SUBMIT)
            self.assertEqual(s.row(name)["docstatus"], 1)

    def test_a_reset_by_an_edit_then_a_new_confirmation(self):
        """Ruling 73's reset (an edit of a watched field while Confirmed) empties the field like a send-back."""
        with Site() as s:
            name = confirmed(s, confirmer="u-all")
            s.as_user("u-planner")
            rest_put(name, {"reserve_stock": 1})
            self.assertEqual((s.row(name)["workflow_state"], s.row(name)[W.CONFIRMER_FIELD]), (W.DRAFT, None))
            s.act("u-planner", name, W.REQUEST)
            s.act("u-prod", name, W.CONFIRM_PRODUCTION)
            s.act("u-all", name, W.SUBMIT)
            self.assertEqual(s.row(name)["docstatus"], 1)


class TestAConfirmedPlanWithNoRecordedConfirmer(unittest.TestCase):
    """Written outside the workflow (SQL, db_set): nobody can be told apart from the confirmer, so it fails closed."""

    def test_refused_to_everyone_by_every_route_with_the_way_out(self):
        for route, act in {**EVERY_ROUTE, "button": by_button}.items():
            with self.subTest(route=route), Site() as s:
                name = s.add(owner="u-planner2", state=W.CONFIRMED, by=None)
                s.store[name][W.CONFIRMER_FIELD] = None
                s.as_user("u-planner")
                with self.assertRaises(frappe.ValidationError) as caught:
                    act(s, name)
                self.assertIn(MISSING, said(caught))
                self.assertEqual(s.row(name)["docstatus"], 0)

    def test_send_back_and_confirm_again_restores_the_way(self):
        with Site() as s:
            name = s.add(owner="u-planner2", state=W.CONFIRMED, by=None)
            s.store[name][W.CONFIRMER_FIELD] = None
            s.act("u-prod", name, W.SEND_BACK)
            s.act("u-planner", name, W.REQUEST)
            s.act("u-prod", name, W.CONFIRM_PRODUCTION)
            s.act("u-planner", name, W.SUBMIT)
            self.assertEqual(s.row(name)["docstatus"], 1)


class TestTheButtonLogicMatchesTheServer(unittest.TestCase):
    """No Production Plan form script in this app: the form's buttons are Frappe's `get_transitions` (server side,
    the condition evaluated as the user), the same list `apply_workflow` checks."""

    def test_offered_exactly_where_the_server_accepts(self):
        cases = {"u-all": False, "Administrator": True, "u-planner": True, "u-planner2": True, "u-mfg": False}
        for user, accepted in cases.items():
            with self.subTest(user=user), Site() as s:
                name = confirmed(s, confirmer="u-all")
                self.assertEqual(W.SUBMIT in offered(s, user, name), accepted)
                s.as_user(user)
                if accepted:
                    by_button(s, name)
                    self.assertEqual(s.row(name)["docstatus"], 1)
                else:
                    with self.assertRaises(frappe.ValidationError):
                        by_server_naming_submitted(s, name)
                    self.assertEqual(s.row(name)["docstatus"], 0)

    def test_send_back_still_offered_to_a_confirmer(self):
        with Site() as s:
            name = confirmed(s, confirmer="u-all")
            self.assertEqual(offered(s, "u-all", name), [W.SEND_BACK])

    def test_the_confirmers_desk_buttons_frappe_js_rule(self):
        """workflow.js `show_actions`: a transition becomes a button when the user holds its role and passes the
        owner self-approval check; Submit has allow_self_approval 1, so the list from get_transitions IS the buttons."""
        (submit,) = [r for r in W.spec_transitions() if r["action"] == W.SUBMIT]
        self.assertEqual(submit["allow_self_approval"], 1)


class TestThePlannersOpenRowAfterTheConfirmation(unittest.TestCase):
    def test_planeacion_keeps_its_row_for_confirmed(self):
        """Frappe evaluates the condition as the acting user, who right after Confirm Production is the confirmer;
        `role_view` reads the next transitions for the ROLE (Planeacion), so its Open row stays."""
        with FrappeSite() as s:
            name = confirmed(s, confirmer="u-all")
            self.assertEqual(s.open_rows(name), [(W.CONFIRMED, (MM, PL))])

    def test_without_the_role_view_planeacion_would_lose_it(self):
        """Red proof: the condition read as the confirmer leaves Planeacion out."""
        with FrappeSite() as s, mock.patch.object(W, "role_view", lambda doc: doc):
            name = confirmed(s, confirmer="u-all")
            self.assertEqual(s.open_rows(name), [(W.CONFIRMED, (MM,))])

    def test_enables_plain_dict_is_read_too(self):
        view = W.role_view(frappe._dict(doctype=W.DOCTYPE, name="PP-1", workflow_state=W.CONFIRMED))
        self.assertEqual(view.as_dict()[W.CONFIRMER_FIELD], None)
        self.assertEqual(view.as_dict()["workflow_state"], W.CONFIRMED)


class TestSwitchOff(unittest.TestCase):
    def test_with_the_workflow_off_nothing_changes(self):
        """The one exemption the confirmation's two-people rule also has: the switch off (every hook returns)."""
        with Site(active=False) as s:
            name = s.add(owner="u-planner", **{W.CONFIRMER_FIELD: "u-planner"})
            s.as_user("u-planner")
            frappe.get_doc(W.DOCTYPE, name).submit()
            self.assertEqual(s.row(name)["docstatus"], 1)


class TestTheSentenceInSpanish(unittest.TestCase):
    def translate(self):
        from frappe.translate import get_translation_dict_from_file

        table = get_translation_dict_from_file(ES, "es", "rnd_warehouse_management")
        return mock.patch(
            "frappe.translate.get_all_translations", side_effect=lambda lang: table if lang == "es" else {}
        )

    def test_the_refusal_word_for_word(self):
        caught = []
        with self.translate(), mock.patch.object(W, "_refuse", side_effect=caught.append):
            W.refuse_confirmer_submit(
                frappe._dict(name="PP-0001"), frappe._dict({W.CONFIRMER_FIELD: "u-a@example.invalid"}), "u-a@example.invalid"
            )
            W.refuse_confirmer_submit(frappe._dict(name="PP-0002"), frappe._dict(), "u-a@example.invalid")
        self.assertEqual(
            caught[0].split(" / ")[0],
            "Plan de Producción PP-0001: usted lo confirmó, así que otro usuario con el rol Planeacion debe validarlo.",
        )
        self.assertTrue(
            caught[1].startswith("El Plan de Producción PP-0002 no se puede validar: falta el registro de quién lo "
                                 "confirmó."),
            caught[1],
        )
        for text in caught:
            self.assertNotRegex(text.split(" / ")[0], r"TASKS|ruling|regla \d")

    def test_another_user_passes_silently(self):
        caught = []
        with mock.patch.object(W, "_", side_effect=AssertionError("no text is built")), mock.patch.object(
            W, "_refuse", side_effect=caught.append
        ):
            W.refuse_confirmer_submit(
                frappe._dict(name="PP-0001"), frappe._dict({W.CONFIRMER_FIELD: "u-a@example.invalid"}), "u-b@example.invalid"
            )
        self.assertEqual(caught, [])


if __name__ == "__main__":
    unittest.main()
