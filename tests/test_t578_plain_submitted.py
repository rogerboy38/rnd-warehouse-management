"""TASKS-578 change 1: a save that is not a submit never stores the workflow state Submitted on a Production Plan.

At 679a393 a Planeacion holder who did not confirm (or Administrator) could save a Confirmed plan with the state
Submitted by any plain route (form save, REST PUT without docstatus, frappe.client.save / set_value, a server save):
Frappe's `validate_workflow` finds the Submit transition Confirmed -> Submitted and checks the role and the
condition, never the docstatus. The plan then sat "Submitted" at docstatus 0: no transition leaves Submitted, and
every submit is refused from that state. From every other stored state Frappe itself refuses the move (no transition
into Submitted, or no valid state); `TestWhichStatesHaveTheHole` shows it with this refusal taken out.

On the plan harness of test_t528_pp_workflow (Frappe 16.17.5's REAL workflow, document and route code) and, for
`enable`, test_t534's GhostSite.

Run with `python -m pytest tests/test_t578_plain_submitted.py` from the repository root.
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
from test_t528_pp_workflow import Site, W, bulk, form_save, frappe_client, rest_put  # noqa: E402
from test_t528_planner_rights import PP_JSON  # noqa: E402
from test_t534_ghost_rights import GhostSite  # noqa: E402
from test_t575_confirmer_submit import ACCEPTING_ROUTES, MISSING, REFUSED, confirmed, quiet_lines, said  # noqa: E402

PLAIN = (
    "cannot be left submitted by a plain save: it is submitted only by the workflow action, after the Production "
    "confirmation, by a user with the role Planeacion."
)
ES = os.path.join(ROOT, "rnd_warehouse_management", "translations", "es.csv")


# --- every plain route that names the state Submitted without a docstatus
def by_form_save(s, name):
    form_save.savedocs(json.dumps(dict(s.row(name), doctype=W.DOCTYPE, workflow_state=W.SUBMITTED)), "Save")


def by_rest_put(s, name):
    rest_put(name, {"workflow_state": W.SUBMITTED})  # PUT /api/resource/Production Plan/<name>, no docstatus


def by_client_save(s, name):
    frappe_client.save(json.dumps(dict(s.row(name), doctype=W.DOCTYPE, workflow_state=W.SUBMITTED)))


def by_client_set_value(s, name):
    frappe_client.set_value(W.DOCTYPE, name, "workflow_state", W.SUBMITTED)


def by_server_save(s, name):
    doc = frappe.get_doc(W.DOCTYPE, name)
    doc.workflow_state = W.SUBMITTED
    doc.save()


def by_server_save_ignore_validate(s, name):
    doc = frappe.get_doc(W.DOCTYPE, name)
    doc.workflow_state = W.SUBMITTED
    doc.flags.ignore_validate = True  # Frappe still runs before_validate
    doc.save()


def by_server_save_ignore_permissions(s, name):
    doc = frappe.get_doc(W.DOCTYPE, name)
    doc.workflow_state = W.SUBMITTED
    doc.save(ignore_permissions=True)  # server code and integrations


class BulkEditFailed(frappe.ValidationError):
    """The list's bulk edit swallows the refusal into its `failed` list (the message stays in message_log)."""


def by_list_bulk_edit(s, name):
    """List view -> Edit: frappe.desk.doctype.bulk_update.bulk_update.submit_cancel_or_update_docs(..., "update", data)
    -> _bulk_action -> doc.update(data); doc.save()."""
    failed = bulk.submit_cancel_or_update_docs(
        W.DOCTYPE, json.dumps([name]), "update", json.dumps({"workflow_state": W.SUBMITTED})
    )
    if failed:
        raise BulkEditFailed(f"bulk edit failed: {failed}")


def refusal(route):
    """The bulk edit loses the exception's type; every other route raises Frappe's WorkflowPermissionError."""
    return BulkEditFailed if route == "list bulk edit" else fw.WorkflowPermissionError


PLAIN_ROUTES = {
    "form save": by_form_save,
    "REST PUT without docstatus": by_rest_put,
    "frappe.client.save": by_client_save,
    "frappe.client.set_value": by_client_set_value,
    "server save()": by_server_save,
    "server save() under ignore_validate": by_server_save_ignore_validate,
    "server save(ignore_permissions=True)": by_server_save_ignore_permissions,
    "list bulk edit": by_list_bulk_edit,
}

# every stored state of a plan at docstatus 0 (Awaiting Quality: left by a two-step version until `enable` moves it;
# Submitted at docstatus 0: a plan already stuck by the hole)
STORED = (
    (W.DRAFT, None),
    (W.AWAIT_PRODUCTION, None),
    (W.CONFIRMED, "u-prod"),
    (W.AWAIT_QUALITY, "u-prod"),
    (W.SUBMITTED, "u-prod"),
)


def fingerprint(s, name):
    row = s.row(name)
    return row["docstatus"], row["workflow_state"], row[W.CONFIRMER_FIELD], row["modified"]


class TestTheHoleFromConfirmedIsClosed(unittest.TestCase):
    def test_by_every_plain_route_for_every_planner_who_did_not_confirm_and_administrator(self):
        for user in ("u-planner", "u-planner2", "Administrator"):
            for route, act in PLAIN_ROUTES.items():
                with self.subTest(user=user, route=route), Site() as s:
                    name = confirmed(s, confirmer="u-prod")
                    before, versions = fingerprint(s, name), len(s.versions)
                    s.as_user(user)
                    with self.assertRaises(refusal(route)) as caught:
                        act(s, name)
                    self.assertIn(PLAIN, said(caught))
                    self.assertEqual(fingerprint(s, name), before)  # nothing written: Confirmed, docstatus 0
                    self.assertEqual(len(s.versions), versions)

    def test_with_a_watched_edit_or_another_confirmer_name_in_the_same_save(self):
        """The earlier refusals keep their place: a watched edit with the move gets the SF1 text (it comes first);
        a forged confirmer with the move gets this sentence (it comes before the field guard)."""
        with Site() as s:
            name = confirmed(s, confirmer="u-prod")
            s.as_user("u-planner")
            with self.assertRaises(fw.WorkflowPermissionError) as caught:
                rest_put(name, {"workflow_state": W.SUBMITTED, "reserve_stock": 1})
            self.assertIn("cannot change in the same save that changes its state", str(caught.exception))
        with Site() as s:
            name = confirmed(s, confirmer="u-prod")
            s.as_user("u-planner")
            with self.assertRaises(fw.WorkflowPermissionError) as caught:
                rest_put(name, {"workflow_state": W.SUBMITTED, W.CONFIRMER_FIELD: "u-planner"})
            self.assertIn(PLAIN, str(caught.exception))
            self.assertEqual(s.row(name)[W.CONFIRMER_FIELD], "u-prod")


class TestEveryStoredState(unittest.TestCase):
    def test_refused_with_this_sentence_from_every_state_by_every_plain_route(self):
        for state, by in STORED:
            for route, act in PLAIN_ROUTES.items():
                with self.subTest(state=state, route=route), Site() as s:
                    name = s.add(owner="u-planner2", state=state, by=by)
                    before = fingerprint(s, name)
                    s.as_user("Administrator")  # every role: Frappe's role check never stops it first
                    with self.assertRaises(refusal(route)) as caught:
                        act(s, name)
                    self.assertIn(PLAIN, said(caught))
                    self.assertEqual(fingerprint(s, name), before)

    def test_an_insert_naming_submitted_at_docstatus_0(self):
        with Site() as s:
            s.as_user("u-planner")
            doc = s.new_doc(W.DOCTYPE, workflow_state=W.SUBMITTED)
            with self.assertRaises(fw.WorkflowPermissionError) as caught:
                doc.insert()
            self.assertIn(PLAIN, str(caught.exception))
            self.assertEqual(s.store, {})

    def test_a_save_of_another_state_is_untouched(self):
        """Edits and moves that do not name Submitted pass as before (here: an edit of a non-watched field)."""
        for state, by in STORED[:3]:
            with self.subTest(state=state), Site() as s:
                name = s.add(owner="u-planner2", state=state, by=by)
                s.as_user("u-planner")
                doc = frappe.get_doc(W.DOCTYPE, name)
                doc.status = "Draft"
                doc.save()
                self.assertEqual(s.row(name)["workflow_state"], state)


class TestWhichStatesHaveTheHole(unittest.TestCase):
    """The evidence, with this refusal taken out (as at 679a393): only Confirmed lets a plain save store Submitted."""

    def test_without_the_refusal_only_confirmed_is_open(self):
        outcome = {}
        for state, by in STORED:
            with Site() as s, mock.patch.object(W, "refuse_plain_submitted", lambda doc: None, create=True):
                name = s.add(owner="u-planner2", state=state, by=by)
                s.as_user("Administrator")
                try:
                    by_client_set_value(s, name)
                    outcome[state] = ("accepted", s.row(name)["docstatus"], s.row(name)["workflow_state"])
                except (fw.WorkflowPermissionError, frappe.ValidationError) as e:
                    outcome[state] = ("refused", type(e).__name__)
        self.assertEqual(
            outcome,
            {
                W.DRAFT: ("refused", "WorkflowPermissionError"),  # Frappe: no transition Draft -> Submitted
                W.AWAIT_PRODUCTION: ("refused", "WorkflowPermissionError"),  # Frappe: none from it either
                W.CONFIRMED: ("accepted", 0, W.SUBMITTED),  # THE HOLE: the Submit transition names the state
                W.AWAIT_QUALITY: ("refused", "ValidationError"),  # Frappe: not a state of the workflow
                W.SUBMITTED: ("accepted", 0, W.SUBMITTED),  # already stuck: no move, Frappe checks nothing
            },
        )


    def test_without_the_refusal_the_list_bulk_edit_stored_submitted_from_confirmed(self):
        """The list's bulk edit was a hole at base: accepted from Confirmed, the plan left at 0 / Submitted."""
        for user in ("u-planner", "Administrator"):
            out = mock.patch.object(W, "refuse_plain_submitted", lambda doc: None, create=True)
            with self.subTest(user=user), Site() as s, out:
                name = confirmed(s, confirmer="u-prod")
                s.as_user(user)
                by_list_bulk_edit(s, name)
                self.assertEqual((s.row(name)["docstatus"], s.row(name)["workflow_state"]), (0, W.SUBMITTED))


class TestARealSubmitStillWorks(unittest.TestCase):
    def test_by_an_allowed_planner_by_every_accepting_route(self):
        routes = dict(ACCEPTING_ROUTES)
        routes["form Submit naming Submitted"] = lambda s, name: form_save.savedocs(
            json.dumps(dict(s.row(name), doctype=W.DOCTYPE, workflow_state=W.SUBMITTED)), "Submit"
        )
        routes["REST PUT docstatus 1 naming Submitted"] = lambda s, name: rest_put(
            name, {"docstatus": 1, "workflow_state": W.SUBMITTED}
        )
        for user in ("u-planner", "u-planner2", "Administrator"):
            for route, act in routes.items():
                with self.subTest(user=user, route=route), Site() as s:
                    name = confirmed(s, confirmer="u-prod")
                    s.as_user(user)
                    act(s, name)
                    self.assertEqual(
                        (s.row(name)["docstatus"], s.row(name)["workflow_state"], s.row(name)[W.CONFIRMER_FIELD]),
                        (1, W.SUBMITTED, "u-prod"),
                    )

    def test_the_workflows_own_submit_transition(self):
        with Site() as s:
            name = confirmed(s, confirmer="u-prod")
            s.as_user("u-planner")
            self.assertIn(W.SUBMIT, [t.action for t in fw.get_transitions(s.get_doc(W.DOCTYPE, name))])
            s.act("u-planner", name, W.SUBMIT)
            self.assertEqual((s.row(name)["docstatus"], s.row(name)["workflow_state"]), (1, W.SUBMITTED))


class TestTheEarlierRefusalsComeFirst(unittest.TestCase):
    def test_the_confirmer_gets_the_confirmer_sentence_by_every_plain_route(self):
        for route, act in PLAIN_ROUTES.items():
            with self.subTest(route=route), Site() as s:
                name = confirmed(s, confirmer="u-all")
                s.as_user("u-all")
                with self.assertRaises(refusal(route)) as caught:
                    act(s, name)
                self.assertIn(REFUSED, said(caught))
                self.assertNotIn(PLAIN, said(caught))

    def test_a_confirmed_plan_without_its_record_gets_the_missing_record_sentence(self):
        for route, act in PLAIN_ROUTES.items():
            with self.subTest(route=route), Site() as s:
                name = s.add(owner="u-planner2", state=W.CONFIRMED, by=None)
                s.as_user("u-planner")
                with self.assertRaises(refusal(route)) as caught:
                    act(s, name)
                self.assertIn(MISSING, said(caught))
                self.assertNotIn(PLAIN, said(caught))

    def test_a_submit_still_meets_the_state_check_and_the_record_guard(self):
        """Submits never reach this refusal: from Draft the state check speaks; from Confirmed a changed confirmer
        meets the S1 guard (TASKS-575)."""
        with Site() as s:
            name = s.add(owner="u-planner2", state=W.DRAFT)
            s.as_user("u-planner")
            with self.assertRaises(fw.WorkflowPermissionError) as caught:
                rest_put(name, {"docstatus": 1, "workflow_state": W.SUBMITTED})
            self.assertIn("cannot be submitted from the state Draft", str(caught.exception))
            self.assertNotIn(PLAIN, str(caught.exception))
        with Site() as s:
            name = confirmed(s, confirmer="u-prod")
            s.as_user("u-planner")
            with self.assertRaises(fw.WorkflowPermissionError) as caught:
                rest_put(name, {"docstatus": 1, "workflow_state": W.SUBMITTED, W.CONFIRMER_FIELD: "u-planner"})
            self.assertIn("is set only by the confirmation workflow", str(caught.exception))


class TestSwitchOff(unittest.TestCase):
    def test_with_the_workflow_off_a_plain_save_of_the_state_passes_as_at_base(self):
        """Off, every hook returns and Frappe applies no workflow: the state is a plain field, as at 679a393."""
        for state, by in STORED:
            for route, act in PLAIN_ROUTES.items():
                with self.subTest(state=state, route=route), Site(active=False) as s:
                    name = s.add(owner="u-planner2", state=state, by=by)
                    s.as_user("u-planner")
                    act(s, name)
                    self.assertEqual((s.row(name)["docstatus"], s.row(name)["workflow_state"]), (0, W.SUBMITTED))


class TestAPlanAlreadyStuck(unittest.TestCase):
    """Not a repair: what the code after this change does with a plan stored at Submitted, docstatus 0."""

    def stuck(self, s):
        return s.add(owner="u-planner2", state=W.SUBMITTED, by="u-prod")

    def test_no_transition_from_it_for_anyone_and_send_back_is_refused(self):
        with Site() as s:
            name = self.stuck(s)
            for user in ("u-planner", "u-prod", "u-prod2", "u-all", "Administrator"):
                s.as_user(user)
                self.assertEqual(fw.get_transitions(s.get_doc(W.DOCTYPE, name)), [])
            with self.assertRaises(fw.WorkflowTransitionError):
                s.act("u-prod2", name, W.SEND_BACK)
            s.as_user("u-prod2")
            doc = frappe.get_doc(W.DOCTYPE, name)
            doc.workflow_state, doc.amb_production_confirmed_by = W.DRAFT, None  # a send-back by a raw save
            with self.assertRaises(fw.WorkflowPermissionError) as caught:
                doc.save()
            self.assertIn("Workflow State transition not allowed from", str(caught.exception))
            self.assertEqual(fingerprint(s, name)[:3], (0, W.SUBMITTED, "u-prod"))

    def test_every_submit_and_a_cancel_are_refused(self):
        for route, act in SUBMIT_ROUTES.items():
            with self.subTest(route=route), Site() as s:
                name = self.stuck(s)
                s.as_user("u-planner")
                with self.assertRaises(frappe.ValidationError) as caught:
                    act(s, name)
                self.assertIn("cannot be submitted from the state Submitted", said(caught))
                self.assertEqual(s.row(name)["docstatus"], 0)
        with Site() as s:
            name = self.stuck(s)
            s.as_user("Administrator")
            with self.assertRaises(frappe.ValidationError):
                frappe.get_doc(W.DOCTYPE, name).cancel()  # a cancel needs docstatus 1
            self.assertEqual(s.row(name)["docstatus"], 0)


@unittest.skipUnless(os.path.exists(PP_JSON), "the bench's ERPNext source is not here")
class TestEnableFindsAndMovesAStuckPlan(unittest.TestCase):
    """The one read, and `enable` (run with the switch on) as the code stands: it moves a draft whose state does not
    fit docstatus 0 to Draft (MAP_SQL), keeping its confirmer, with a Version row; nothing else changes."""

    PLANS = [
        ("PP-9999-001", 0, W.DRAFT, "2026-12-02 08:00:00", None),
        ("PP-9999-002", 0, W.CONFIRMED, "2026-12-04 08:00:00", "u-prod"),
        ("PP-9999-003", 0, W.SUBMITTED, "2026-12-05 08:00:00", "u-prod"),  # stuck
        ("PP-9999-004", 1, W.SUBMITTED, "2026-12-06 08:00:00", "u-prod2"),
    ]
    # on a site: select name, amb_production_confirmed_by, modified, modified_by ... (this SQLite table has no
    # modified_by); the WHERE is the one of the report
    ONE_READ = (
        "select name, amb_production_confirmed_by, modified from `tabProduction Plan`"
        " where docstatus = 0 and workflow_state = 'Submitted'"
    )

    def modified(self, site):
        return site.sqlite.con.execute("select name, modified from `tabProduction Plan` order by name").fetchall()

    def versions(self, site):
        """enable's Version rows (record_move) as the site stores them: name -> (plan, changed, updater_reference)."""
        out = {}
        for (dt, name), row in site.rec.records.items():
            if dt == "Version" and row.get("ref_doctype") == W.DOCTYPE:
                data = json.loads(row["data"])
                out[name] = (row["docname"], data["changed"], data.get("updater_reference"))
        return out

    def test_the_read_and_enable(self):
        with GhostSite(plans=self.PLANS) as site:
            quiet_lines(W.enable)  # from off: every draft to Draft
            for name, _ds, state, _m, by in self.PLANS:
                site.sqlite.con.execute(
                    "update `tabProduction Plan` set workflow_state = ?, amb_production_confirmed_by = ? where name = ?",
                    (state, by, name),
                )
            found = site.sqlite.con.execute(self.ONE_READ).fetchall()
            self.assertEqual([r[0] for r in found], ["PP-9999-003"])
            modified = self.modified(site)
            versions = set(self.versions(site))
            said_lines = quiet_lines(W.enable)  # the switch on
            self.assertEqual(self.modified(site), modified)  # a plain UPDATE: no plan's `modified` moves
            new = {k: v for k, v in self.versions(site).items() if k not in versions}
            self.assertEqual(
                list(new.values()),
                [
                    (
                        "PP-9999-003",
                        [["workflow_state", W.SUBMITTED, W.DRAFT]],  # the confirmer unchanged, so not listed
                        W.ENABLE_REFERENCE,
                    )
                ],
            )
            plans = site.sqlite.con.execute(
                "select name, docstatus, workflow_state, amb_production_confirmed_by from `tabProduction Plan`"
                " order by name"
            ).fetchall()
            self.assertEqual(
                [tuple(p) for p in plans],
                [
                    ("PP-9999-001", 0, W.DRAFT, None),
                    ("PP-9999-002", 0, W.CONFIRMED, "u-prod"),
                    ("PP-9999-003", 0, W.DRAFT, "u-prod"),  # moved; its confirmer kept
                    ("PP-9999-004", 1, W.SUBMITTED, "u-prod2"),
                ],
            )
            self.assertTrue(any("'Draft': 1" in line for line in said_lines), said_lines)
            self.assertEqual(site.sqlite.con.execute(self.ONE_READ).fetchall(), [])

    def test_then_the_plan_goes_the_normal_way(self):
        """A Draft plan that kept a confirmer (as enable leaves it) is requested, confirmed and submitted as usual."""
        with Site() as s:
            name = s.add(owner="u-planner2", state=W.DRAFT, by="u-prod")
            s.act("u-planner", name, W.REQUEST)
            s.act("u-prod2", name, W.CONFIRM_PRODUCTION)
            self.assertEqual(s.row(name)[W.CONFIRMER_FIELD], "u-prod2")
            s.act("u-planner", name, W.SUBMIT)
            self.assertEqual((s.row(name)["docstatus"], s.row(name)["workflow_state"]), (1, W.SUBMITTED))


class TestTheSentenceInSpanish(unittest.TestCase):
    def test_word_for_word(self):
        from frappe.translate import get_translation_dict_from_file

        table = get_translation_dict_from_file(ES, "es", "rnd_warehouse_management")
        caught = []
        with mock.patch(
            "frappe.translate.get_all_translations", side_effect=lambda lang: table if lang == "es" else {}
        ), mock.patch.object(W, "_refuse", side_effect=caught.append):
            W.refuse_plain_submitted(frappe._dict(name="PP-0001"))
        spanish, english = caught[0].split(" / ")
        self.assertEqual(
            spanish,
            "El Plan de Producción PP-0001 no puede quedar validado con un simple guardado: solo se valida con la "
            "acción del flujo, después de la confirmación de Producción, por un usuario con el rol Planeacion.",
        )
        self.assertEqual(english, "Production Plan PP-0001 " + PLAIN)
        self.assertNotRegex(spanish, r"TASKS|ruling|regla \d")
        self.assertEqual(spanish.count("."), 1)  # one sentence


if __name__ == "__main__":
    unittest.main()
