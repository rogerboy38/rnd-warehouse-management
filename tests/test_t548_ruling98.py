"""TASKS-548 item 4, ruling 98: while locked, every save of the Production Plan Track Changes setter is refused,
changed or not. This module's own writes pass under the mark. A Customize Form save of Production Plan for another
reason (a field label) leaves the setter untouched and is not refused: Frappe 16.17.5's own
CustomizeForm.save_customization runs here (customize_form.py:228), its Property Setter writes going through the two
doc events as Frappe sends them.

Run with `python -m pytest tests/test_t548_ruling98.py` from the repository root.
"""

import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import frappe  # noqa: E402
from frappe.custom.doctype.customize_form import customize_form as cf  # noqa: E402
from test_t544_setter_lock import SETTER, Setter, saved, throw, tr, track  # noqa: E402

from rnd_warehouse_management.rnd_warehouse_management import pp_workflow as W  # noqa: E402


class Locked(unittest.TestCase):
    def setUp(self):
        for p in (
            mock.patch.object(W, "is_on", return_value=True),
            mock.patch.object(frappe, "throw", throw),
            mock.patch.object(W, "_", side_effect=tr),
        ):
            p.start()
            self.addCleanup(p.stop)


class TestEverySaveIsRefused(Locked):
    def test_no_change_saves_of_every_kind_are_refused(self):
        for change in ({}, {"value": "1"}, {"is_system_generated": True}, {"value": "0"}):
            with self.subTest(change=change), self.assertRaises(frappe.PermissionError):
                W.property_setter_before_validate(saved(change))

    def test_this_modules_own_writes_pass_under_the_mark(self):
        with W.setter_writes():
            W.property_setter_before_validate(saved({}))  # a save
            W.property_setter_before_validate(track())  # enable's insert
            W.property_setter_on_trash(track())  # disable's delete


class Meta:
    """Production Plan's meta as save_customization reads it: one standard field, Track Changes on by the setter."""

    def __init__(self):
        self.fields = [frappe._dict(fieldname="status", label="Status", fieldtype="Select", idx=1)]
        self._fields = {df.fieldname: df for df in self.fields}
        self.props = dict.fromkeys(cf.doctype_properties)
        self.props["track_changes"] = 1
        self.field_order = None

    def get(self, key, filters=None):
        if key == "fields":
            return [df for df in self.fields if all(df.get(k) == v for k, v in (filters or {}).items())]
        return self.props.get(key)


class Form(frappe._dict):
    """A Customize Form of Production Plan: Frappe's own methods for the setters, the rest stubbed."""

    save_customization = cf.CustomizeForm.save_customization
    set_property_setters = cf.CustomizeForm.set_property_setters
    set_property_setters_for_doctype = cf.CustomizeForm.set_property_setters_for_doctype
    set_property_setters_for_docfield = cf.CustomizeForm.set_property_setters_for_docfield
    set_property_setter_for_field_order = cf.CustomizeForm.set_property_setter_for_field_order
    allow_property_change = cf.CustomizeForm.allow_property_change
    make_property_setter = cf.CustomizeForm.make_property_setter

    def update_custom_fields(self):
        pass

    def set_name_translation(self):
        pass

    def fetch_to_customize(self):
        pass

    def set_property_setters_for_actions_and_links(self, meta):
        pass

    def get_existing_property_value(self, prop, fieldname=None):
        return self.meta.get("fields", {"fieldname": fieldname})[0].get(prop) if fieldname else self.meta.get(prop)


class TestACustomizeFormSaveForAnotherReason(Locked):
    def run_save(self, change):
        meta = Meta()
        store = {("Production Plan", "track_changes"): dict(track(), value="1")}

        def delete_property_setter(doc_type, prop=None, field_name=None, row_name=None):
            for key in [k for k, r in store.items() if r["property"] == prop and r.get("field_name") == field_name]:
                W.property_setter_on_trash(Setter(store[key]))
                del store[key]

        def make_property_setter(args, is_system_generated=True, **k):
            doc = Setter(
                dict(
                    doctype="Property Setter",
                    doc_type=args["doctype"],
                    doctype_or_field=args["doctype_or_field"],
                    field_name=args.get("fieldname"),
                    property=args["property"],
                    value=args["value"],
                    is_system_generated=int(is_system_generated),
                )
            )
            W.property_setter_before_validate(doc)  # an insert
            store[(doc["field_name"], doc["property"])] = dict(doc)

        form = Form(doc_type="Production Plan", flags=frappe._dict(), meta=meta, hide_success=1, **meta.props)
        form.fields = [frappe._dict(df, **change.get("field", {})) for df in meta.fields]
        form.update(change.get("doctype", {}))
        with (
            mock.patch.object(cf, "validate_series"),
            mock.patch.object(cf, "validate_autoincrement_autoname"),
            mock.patch.object(cf, "validate_fields_for_doctype"),
            mock.patch.object(cf, "check_email_append_to"),
            mock.patch.object(cf, "delete_property_setter", side_effect=delete_property_setter),
            mock.patch.object(cf.frappe, "get_meta", return_value=meta),
            mock.patch.object(cf.frappe, "make_property_setter", side_effect=make_property_setter),
            mock.patch.object(cf.frappe, "msgprint"),
            mock.patch.object(cf.frappe, "clear_cache"),
        ):
            form.save_customization()
        return store

    def test_a_label_change_leaves_the_setter_and_is_not_refused(self):
        store = self.run_save({"field": {"label": "Plan Status"}})
        self.assertEqual(store[("Production Plan", "track_changes")]["name"], SETTER)  # untouched
        self.assertEqual(store[("status", "label")]["value"], "Plan Status")  # the label's own setter made

    def test_the_untick_in_the_same_form_is_refused(self):
        with self.assertRaises(frappe.PermissionError):
            self.run_save({"doctype": {"track_changes": 0}})


if __name__ == "__main__":
    unittest.main()
