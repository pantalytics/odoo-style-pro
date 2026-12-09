import json

from odoo.exceptions import AccessError, ValidationError
from odoo.tests import HttpCase, TransactionCase, tagged

FILTER = [
    {"type": "filter", "name": "type_company"},
    {"type": "filter", "name": "creation_date", "options": ["year"]},
    {"type": "field", "name": "country_id", "value": 21, "label": "Netherlands"},
    {"type": "domain", "domain": [["email", "ilike", "@acme"]], "label": "Acme mail"},
]

COLUMNS = [
    {"name": "display_name"},
    {"name": "email", "width": 220},
    {"name": "phone", "visible": False},
]


@tagged("post_install", "-at_install")
class TestPanView(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Shared views are visible to everyone, so a database that already
        # has some would leak into the expectations below.
        cls.env["pan.view"].search([]).unlink()
        group = cls.env.ref("base.group_user")
        cls.melle = cls.env["res.users"].create({"name": "Melle", "login": "melle", "group_ids": [(6, 0, [group.id])]})
        cls.ron = cls.env["res.users"].create({"name": "Ron", "login": "ron", "group_ids": [(6, 0, [group.id])]})

    def _views(self, user):
        return self.env["pan.view"].with_user(user)

    def test_save_get_reset(self):
        Melle = self._views(self.melle)
        saved = Melle.save("res.partner", {"columns": COLUMNS})
        self.assertEqual(saved, {"columns": COLUMNS})
        self.assertEqual(
            Melle.get_user_views(), {"res.partner": {"list": {"mine": {"columns": COLUMNS}, "shared": None}}}
        )

        # a later save adds parts and keeps the rest; one row per model and type
        Melle.save("res.partner", {"sort": [{"name": "email", "asc": False}], "filter": FILTER})
        self.assertEqual(Melle.search_count([("res_model", "=", "res.partner")]), 1)
        view = Melle.get_user_views()["res.partner"]["list"]["mine"]
        self.assertEqual(view["columns"], COLUMNS)
        self.assertEqual(view["sort"], [{"name": "email", "asc": False}])
        self.assertEqual(view["filter"], FILTER)

        # a part set to None is cleared, the others stay
        Melle.save("res.partner", {"filter": None, "group_by": ["country_id"]})
        view = Melle.get_user_views()["res.partner"]["list"]["mine"]
        self.assertNotIn("filter", view)
        self.assertEqual(view["group_by"], ["country_id"])

        # another type on the same model is its own view
        Melle.save("res.partner", {"group_by": ["user_id"]}, view_type="kanban")
        self.assertEqual(set(Melle.get_user_views()["res.partner"]), {"list", "kanban"})
        Melle.save("res.users", {"columns": [{"name": "login"}]})
        self.assertEqual(set(Melle.get_user_views()), {"res.partner", "res.users"})

        Melle.reset("res.partner")
        self.assertEqual(set(Melle.get_user_views()["res.partner"]), {"kanban"})
        Melle.reset("res.partner")  # resetting twice is fine
        Melle.reset("res.partner", view_type="kanban")
        self.assertEqual(set(Melle.get_user_views()), {"res.users"})

    def test_views_are_per_user(self):
        Melle, Ron = self._views(self.melle), self._views(self.ron)
        Melle.save("res.partner", {"columns": [{"name": "email"}, {"name": "phone"}]})
        Ron.save("res.partner", {"columns": [{"name": "phone"}, {"name": "email"}]})
        self.assertEqual(Melle.get_user_views()["res.partner"]["list"]["mine"]["columns"][0]["name"], "email")
        self.assertEqual(Ron.get_user_views()["res.partner"]["list"]["mine"]["columns"][0]["name"], "phone")

        # Ron neither sees nor touches Melle's row
        melle_row = Melle.search([("res_model", "=", "res.partner")])
        self.assertFalse(Ron.search([("id", "=", melle_row.id)]))
        with self.assertRaises(AccessError):
            Ron.browse(melle_row.id).write({"columns": []})
        with self.assertRaises(AccessError):
            Ron.browse(melle_row.id).unlink()

    def test_admin_sees_all(self):
        self._views(self.melle).save("res.partner", {"columns": []})
        self._views(self.ron).save("res.partner", {"columns": []})
        self.assertEqual(
            self.env["pan.view"].search_count(
                [("res_model", "=", "res.partner"), ("user_id", "in", (self.melle | self.ron).ids)]
            ),
            2,
        )

    def test_shape_is_checked(self):
        Melle = self._views(self.melle)
        bad_columns = (
            "email,phone",
            ["email"],
            [{"name": ""}],
            [{"name": "email", "visible": "yes"}],
            [{"name": "email", "width": "wide"}],
            [{"name": "email", "color": "red"}],
            [{"name": "email"}, {"name": "email"}],
        )
        for bad in bad_columns:
            with self.subTest(columns=bad), self.assertRaises(ValidationError):
                Melle.save("res.partner", {"columns": bad})
        for bad in ("email desc", [{"name": "email", "asc": "no"}], [{"asc": True}]):
            with self.subTest(sort=bad), self.assertRaises(ValidationError):
                Melle.save("res.partner", {"sort": bad})
        bad_filter = (
            "[('a', '=', 1)]",
            [["email", "ilike", "acme"]],
            [{"type": "favorite", "name": "x"}],
            [{"type": "filter"}],
            [{"type": "filter", "name": "type_company", "options": "year"}],
            [{"type": "field", "name": "country_id", "value": 21}],
            [{"type": "field", "name": "country_id", "value": 21, "label": "NL", "colour": "red"}],
            [{"type": "domain", "domain": "[]"}],
        )
        for bad in bad_filter:
            with self.subTest(filter=bad), self.assertRaises(ValidationError):
                Melle.save("res.partner", {"filter": bad})
        with self.assertRaises(ValidationError):
            Melle.save("res.partner", {"group_by": [1]})
        with self.assertRaises(ValidationError):
            Melle.save("res.partner", {"colour": "red"})
        with self.assertRaises(ValueError):
            Melle.save("res.partner", {"columns": []}, view_type="spreadsheet")
        self.assertFalse(Melle.get_user_views())

    def test_shared_view(self):
        Admin = self.env["pan.view"]  # the test runs as the superuser's admin, in group_system
        Melle, Ron = self._views(self.melle), self._views(self.ron)
        Admin.save("res.partner", {"columns": COLUMNS, "sort": [{"name": "email", "asc": True}]}, shared=True)
        Admin.save("res.partner", {"columns": COLUMNS}, shared=True)  # one shared row per model and type
        self.assertEqual(Admin.search_count([("res_model", "=", "res.partner"), ("user_id", "=", False)]), 1)

        # everyone sees it, nobody but an administrator changes it
        for user in (Melle, Ron):
            self.assertEqual(user.get_user_views()["res.partner"]["list"], {"mine": None, "shared": {"columns": COLUMNS, "sort": [{"name": "email", "asc": True}]}})
        with self.assertRaises(AccessError):
            Melle.save("res.partner", {"columns": []}, shared=True)
        shared_row = Admin.search([("res_model", "=", "res.partner"), ("user_id", "=", False)])
        with self.assertRaises(AccessError):
            Melle.browse(shared_row.id).write({"columns": []})
        with self.assertRaises(AccessError):
            Melle.browse(shared_row.id).unlink()
        with self.assertRaises(AccessError):
            Melle.reset("res.partner", shared=True)
        self.assertTrue(shared_row.exists())

        # an own view sits next to the shared one
        Melle.save("res.partner", {"columns": [{"name": "phone"}]})
        views = Melle.get_user_views()["res.partner"]["list"]
        self.assertEqual(views["mine"], {"columns": [{"name": "phone"}]})
        self.assertEqual(views["shared"]["columns"], COLUMNS)
        self.assertEqual(Ron.get_user_views()["res.partner"]["list"]["mine"], None)

        Admin.reset("res.partner", shared=True)
        self.assertEqual(Melle.get_user_views()["res.partner"]["list"]["shared"], None)
        self.assertEqual(Melle.get_user_views()["res.partner"]["list"]["mine"], {"columns": [{"name": "phone"}]})

    def test_owner_model_and_type_are_fixed(self):
        """A user cannot hand their view to someone else, turn it into the
        shared view, or move it to another model or view type."""
        Melle, Ron = self._views(self.melle), self._views(self.ron)
        Melle.save("res.partner", {"columns": COLUMNS})
        row = Melle.search([("res_model", "=", "res.partner")])
        for values in (
            {"user_id": False},
            {"user_id": self.ron.id},
            {"user_id": self.melle.id},
            {"res_model": "res.users"},
            {"view_type": "kanban"},
        ):
            with self.subTest(values=values), self.assertRaises(AccessError):
                row.write(values)
        self.assertEqual(row.user_id, self.melle)
        self.assertEqual(Ron.get_user_views(), {})
        self.assertEqual(Melle.get_user_views()["res.partner"]["list"]["shared"], None)
        # an administrator still can
        self.env["pan.view"].browse(row.id).write({"user_id": self.ron.id})
        self.assertEqual(Ron.get_user_views()["res.partner"]["list"]["mine"], {"columns": COLUMNS})

    def test_unknown_model_or_sort_field_is_refused(self):
        Melle = self._views(self.melle)
        with self.assertRaises(ValidationError):
            Melle.save("no.such.model", {"columns": []})
        with self.assertRaises(ValidationError):
            Melle.save("res.partner", {"sort": [{"name": "no_such_field", "asc": True}]})
        with self.assertRaises(ValidationError):
            self.env["pan.view"].save("res.partner", {"sort": [{"name": "no_such_field"}]}, shared=True)
        self.assertFalse(Melle.get_user_views())
        # related paths and count stay allowed
        Melle.save("res.partner", {"sort": [{"name": "parent_id", "asc": True}, {"name": "email", "asc": False}]})

    def test_unknown_sort_field_is_skipped_on_load(self):
        """A view stored before the check, or a field removed since, must not
        break the list of everyone who gets it."""
        shared = self.env["pan.view"].save("res.partner", {"columns": COLUMNS}, shared=True)
        self.assertEqual(shared, {"columns": COLUMNS})
        row = self.env["pan.view"].search([("res_model", "=", "res.partner"), ("user_id", "=", False)])
        self.env.cr.execute(
            "UPDATE pan_view SET sort = %s WHERE id = %s",
            [json.dumps([{"name": "gone", "asc": True}, {"name": "email", "asc": False}]), row.id],
        )
        row.invalidate_recordset()
        view = self._views(self.melle).get_user_views()["res.partner"]["list"]["shared"]
        self.assertEqual(view["sort"], [{"name": "email", "asc": False}])

    def test_row_goes_with_user(self):
        self._views(self.ron).save("res.partner", {"columns": COLUMNS})
        self.ron.unlink()
        self.assertFalse(self.env["pan.view"].search([("user_id", "=", self.ron.id)]))



@tagged("post_install", "-at_install")
class TestPanViewSession(HttpCase):
    def setUp(self):
        super().setUp()
        self.env["pan.view"].search([]).unlink()

    def test_session_info_carries_views(self):
        group = self.env.ref("base.group_user")
        self.env["res.users"].create(
            {"name": "Melle", "login": "melle", "password": "melle-melle", "group_ids": [(6, 0, [group.id])]}
        )
        self.env["res.users"].create(
            {"name": "Ron", "login": "ron", "password": "ron-ron-ron", "group_ids": [(6, 0, [group.id])]}
        )
        self.authenticate("melle", "melle-melle")
        self.make_jsonrpc_request("/web/dataset/call_kw", {
            "model": "pan.view", "method": "save", "args": ["res.partner", {"columns": COLUMNS}], "kwargs": {},
        })
        info = self.make_jsonrpc_request("/web/session/get_session_info", {})
        self.assertEqual(info["pan_views"], {"res.partner": {"list": {"mine": {"columns": COLUMNS}, "shared": None}}})

        self.authenticate("ron", "ron-ron-ron")
        info = self.make_jsonrpc_request("/web/session/get_session_info", {})
        self.assertEqual(info["pan_views"], {})

    def test_session_info_survives_code_before_upgrade(self):
        """New code on disk, module upgrade not run yet: no table, but the web client loads."""
        self.env.cr.execute("ALTER TABLE pan_view RENAME TO pan_view_not_yet")
        try:
            self.authenticate("admin", "admin")
            info = self.make_jsonrpc_request("/web/session/get_session_info", {})
            self.assertNotIn("pan_views", info)
        finally:
            self.env.cr.execute("ALTER TABLE pan_view_not_yet RENAME TO pan_view")


# Waits until a check returns something truthy; any thrown error fails the test.
DEFAULTS_JS = """
const waitFor = async (check, label) => {
    for (let attempt = 0; attempt < 100; attempt++) {
        const found = await check();
        if (found) {
            return found;
        }
        await new Promise((resolve) => setTimeout(resolve, 100));
    }
    throw new Error("Defaults: not found: " + label);
};
const one = (selector) => document.querySelector(selector);
const all = (selector) => [...document.querySelectorAll(selector)];
const text = (el) => (el ? el.textContent : "").replace(/\\s+/g, " ").trim();
const facets = () => all(".o_searchview_facet").map(text);
const expect = (condition, message) => {
    if (!condition) {
        throw new Error("Defaults: " + message);
    }
};
const saved = async () => {
    const views = await odoo.__WOWL_DEBUG__.root.env.services.orm.call("pan.view", "get_user_views", []);
    return views["res.partner"]?.list?.mine || null;
};
"""


@tagged("post_install", "-at_install")
class TestPanViewDefaults(HttpCase):
    def test_action_defaults_are_not_saved(self):
        """What an action switches on by itself (search_default_*) belongs to that
        action. Changing the search there saves only what the user added, so
        another action on the model does not open with the first one's defaults (#88)."""
        self.env["pan.view"].search([]).unlink()
        admin = self.env.ref("base.user_admin")
        action = self.env["ir.actions.act_window"].create(
            {
                "name": "Companies of a salesperson",
                "res_model": "res.partner",
                "view_mode": "list,form",
                "context": repr(
                    {
                        "search_default_type_company": 1,
                        "search_default_user_id": admin.id,
                        "search_default_salesperson": 1,
                    }
                ),
            }
        )
        first = (
            DEFAULTS_JS
            + """
(async () => {
    await waitFor(() => one(".o_list_view") && facets().length === 3, "the action's three default facets");
    one(".o_searchview_dropdown_toggler").click();
    const archived = await waitFor(
        () => all(".o_filter_menu .dropdown-item").find((el) => text(el) === "Archived"),
        "the Archived filter"
    );
    archived.click();
    await waitFor(() => facets().length === 4, "the added filter");
    const view = await waitFor(saved, "the saved view");
    const filter = JSON.stringify(view.filter);
    const only = view.filter.length === 1 && view.filter[0].type === "filter" && view.filter[0].name === "inactive";
    expect(only, "saved filter: " + filter);
    expect(!(view.group_by || []).length, "saved group by: " + JSON.stringify(view.group_by));
    console.log("test successful");
})().catch((error) => console.error(error.message));
"""
        )
        self.browser_js(f"/odoo/action-{action.id}", first, login="admin")
        second = (
            DEFAULTS_JS
            + """
(async () => {
    await waitFor(() => one(".o_view_controller") && one(".o_searchview_facet"), "the contacts with a facet");
    const shown = facets();
    expect(shown.length === 1 && shown[0].includes("Archived"), "facets: " + shown.join(" | "));
    console.log("test successful");
})().catch((error) => console.error(error.message));
"""
        )
        self.browser_js("/odoo/action-base.action_partner_form", second, login="admin")
