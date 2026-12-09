from unittest.mock import patch

from odoo.tests import TransactionCase, new_test_user, tagged

from odoo.addons.pan_style_pro_search.models.base import MAX_PATHS


@tagged("post_install", "-at_install")
class TestSmartSearchGeneric(TransactionCase):
    """Nothing is configured per model: these run on models the module knows
    nothing about."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._set(True)

    @classmethod
    def _set(cls, enabled):
        cls.env["res.config.settings"].create({"group_pan_smart_search": enabled}).execute()

    def _search_arch(self, model):
        return self.env[model].get_views([(False, "search")])["views"]["search"]["arch"]

    def test_every_eligible_model_gets_the_field(self):
        for model in ("res.country", "res.partner", "res.partner.category", "res.currency"):
            self.assertIn('name="x_smart_search"', self._search_arch(model), model)

    def test_works_on_a_model_without_configuration(self):
        countries = self.env["res.country"].search([("x_smart_search", "ilike", "kingdom united")])
        self.assertIn(self.env.ref("base.uk"), countries)
        if self.env.registry.has_trigram:
            self.assertIn(self.env.ref("base.nl"), self.env["res.country"].search([("x_smart_search", "ilike", "netherlnds")]))

    def test_field_added_to_search_view_is_searched(self):
        """What a customer does with Studio or custom code: add a field to the
        search view. Smart search picks it up without any configuration."""
        partner = self.env["res.partner"].create({"name": "Kraanverhuur Oost", "website": "https://hijswerk-oost.example"})
        scope = [("id", "=", partner.id), ("x_smart_search", "ilike", "hijswerk")]
        self.assertFalse(self.env["res.partner"].search(scope))
        self.env["ir.ui.view"].create({
            "name": "test: website in partner search",
            "model": "res.partner",
            "inherit_id": self.env.ref("base.view_res_partner_filter").id,
            "arch": '<xpath expr="//search" position="inside"><field name="website"/></xpath>',
        })
        self.assertIn("website", self.env["res.partner"]._pan_smart_search_view_paths())
        self.assertEqual(self.env["res.partner"].search(scope), partner)

    def test_linked_fields_from_filter_domain(self):
        paths = self.env["res.partner"]._pan_smart_search_view_paths()
        self.assertEqual(paths[0], "complete_name")
        self.assertIn("email", paths)
        self.assertLessEqual(len(paths), MAX_PATHS)

    def test_unsearchable_paths_are_skipped(self):
        Partner = self.env["res.partner"]
        self.assertFalse(Partner._pan_smart_search_valid_path("does_not_exist"))
        self.assertFalse(Partner._pan_smart_search_valid_path("active"))  # boolean, no ilike
        self.assertFalse(Partner._pan_smart_search_valid_path("parent_id.does_not_exist"))
        self.assertTrue(Partner._pan_smart_search_valid_path("parent_id.email"))

    def test_setting_off_removes_it_everywhere(self):
        self._set(False)
        self.assertNotIn('name="x_smart_search"', self._search_arch("res.country"))
        standard = self.env["res.country"].web_name_search("kingdom united", {"display_name": {}})
        self.assertEqual(standard, [])
        self._set(True)
        smart = self.env["res.country"].web_name_search("kingdom united", {"display_name": {}})
        self.assertEqual(smart[0]["id"], self.env.ref("base.uk").id)

    def _no_smart_search(self, model):
        """Fails the test if `model` builds a smart search domain."""
        def refuse(*args, **kwargs):
            raise AssertionError("smart search ran")
        return patch.object(type(self.env[model]), "_pan_smart_search_domain", refuse)

    def test_setting_off_is_a_plain_name_search(self):
        """Off, the field still answers a domain that names it, as a plain
        name search: no typos, no word order, no smart search queries."""
        self._set(False)
        Country = self.env["res.country"]
        with self._no_smart_search("res.country"):
            self.assertIn(self.env.ref("base.nl"), Country.search([("x_smart_search", "ilike", "netherlands")]))
            self.assertFalse(Country.search([("x_smart_search", "ilike", "netherlnds")]))
            self.assertFalse(Country.search([("x_smart_search", "ilike", "kingdom united")]))

    def test_user_without_smart_search_gets_a_plain_name_search(self):
        portal = new_test_user(self.env, "pan_portal_search", groups="base.group_portal")
        Country = self.env["res.country"].with_user(portal)
        with self._no_smart_search("res.country"):
            self.assertIn(self.env.ref("base.nl"), Country.search([("x_smart_search", "ilike", "netherlands")]))

    def test_long_terms_are_a_plain_name_search(self):
        Country = self.env["res.country"]
        too_long = "netherlands " + "a" * 1000
        too_many_words = " ".join(f"w{i}" for i in range(40))
        with self._no_smart_search("res.country"):
            for term in (too_long, too_many_words):
                with self.subTest(term=term[:20]):
                    self.assertFalse(Country.search([("x_smart_search", "ilike", term)]))
                    self.assertFalse(Country.web_search_read([("x_smart_search", "ilike", term)], {})["records"])
                    self.assertFalse(Country.web_name_search(term, {"display_name": {}}))

    def test_no_letter_swaps_for_long_words(self):
        """Swapping neighbouring letters is for typos in real words; a long
        string would only make a long regular expression."""
        if not self.env.registry.has_trigram:
            self.skipTest("pg_trgm is not installed in this database")
        Country = self.env["res.country"].with_context(pan_smart_search_always_fuzzy=True)
        swapped = []
        original = type(Country)._pan_smart_search_swaps

        def spy(model, word):
            swapped.append(word)
            return original(model, word)

        with patch.object(type(Country), "_pan_smart_search_swaps", spy):
            Country._pan_smart_search_name_query("netherlnds")
            self.assertEqual(swapped, ["netherlnds"])
            Country._pan_smart_search_name_query("ab" * 40)
            self.assertEqual(swapped, ["netherlnds"])

    def test_trigram_index_for_large_tables(self):
        if not self.env.registry.has_trigram:
            self.skipTest("pg_trgm is not installed in this database")
        self.env.cr.execute("ANALYZE res_partner")
        Partner = self.env["res.partner"]
        self.assertFalse(Partner._pan_smart_search_ensure_index(10**9), "small table: no index")
        self.assertTrue(Partner._pan_smart_search_ensure_index(0))
        self.env.cr.execute("SELECT 1 FROM pg_indexes WHERE tablename = 'res_partner' AND indexname = 'res_partner__complete_name_pan_fold_trgm'")
        self.assertTrue(self.env.cr.fetchone())
        self.assertFalse(Partner._pan_smart_search_ensure_index(0), "already indexed")

    def test_typo_in_linked_record_name(self):
        if not self.env.registry.has_trigram:
            self.skipTest("pg_trgm is not installed in this database")
        company = self.env["res.partner"].create({"name": "Gieterij Noordenveld", "is_company": True})
        person = self.env["res.partner"].create({"name": "Sanne Kuipers", "parent_id": company.id})
        # "noordenvld" has a typo and sits in the parent's name, not the person's.
        found = self.env["res.partner"].search([("id", "=", person.id), ("x_smart_search", "ilike", "kuipers noordenvld")])
        self.assertEqual(found, person)

    def test_short_words_in_linked_record_name(self):
        """Short words ("vos", "al") match the name of a linked record too,
        not only the record's own name. Works without pg_trgm."""
        user = self.env["res.users"].create({"name": "Al Vos", "login": "al.vos@smart-search.example"})
        partner = self.env["res.partner"].create({"name": "Bakkerij Zonneveld", "user_id": user.id})
        scope = [("id", "=", partner.id)]
        for term in ("zonneveld vos", "zonneveld al vos", "vos"):
            found = self.env["res.partner"].search(scope + [("x_smart_search", "ilike", term)])
            self.assertEqual(found, partner, term)
        # Still every word must match, and only names: not the user's login.
        for term in ("zonneveld xyz", "zonneveld sm"):
            self.assertFalse(self.env["res.partner"].search(scope + [("x_smart_search", "ilike", term)]), term)

    def test_sale_order_by_short_customer_words(self):
        """Task 1444: "VST Arminius BV" and "24 ID Check jj" found no orders,
        because "VST", "BV", "24", "ID" and "jj" only matched the order
        number. Every word now also matches the customer's name."""
        if "sale.order" not in self.env:
            self.skipTest("Sales is not installed")
        Partner = self.env["res.partner"]
        vst = Partner.create({"name": "VST Arminius BV", "is_company": True, "ref": "DEB-Q7"})
        check = Partner.create({"name": "24 ID Check jj", "is_company": True})
        orders = self.env["sale.order"].create([{"partner_id": vst.id}, {"partner_id": check.id}])
        scope = [("id", "in", orders.ids)]

        def search(term):
            return self.env["sale.order"].search(scope + [("x_smart_search", "ilike", term)])

        for term in ("VST Arminius BV", "vst", "Arminius bv", "VST Arminius"):
            self.assertEqual(search(term), orders[0], term)
        for term in ("24 ID Check jj", "24 id", "check jj"):
            self.assertEqual(search(term), orders[1], term)
        # The list view goes through web_search_read: ranked, same hits.
        result = self.env["sale.order"].web_search_read(scope + [("x_smart_search", "ilike", "VST Arminius BV")], {"name": {}})
        self.assertEqual([r["id"] for r in result["records"]], orders[0].ids)
        # A short word still does not match inside a code of the linked record.
        self.assertFalse(search("q7"))

    def test_inherited_name_whose_parent_has_no_name_field(self):
        """res.users gets `name` from res.partner via _inherits; the fuzzy match
        must use that exact field on the parent, whatever the parent's own
        name field is (res.users.role on Enterprise inherits from res.groups,
        whose _rec_name is not stored)."""
        if not self.env.registry.has_trigram:
            self.skipTest("pg_trgm is not installed in this database")
        Users = self.env["res.users"]
        query = Users._pan_smart_search_name_query("administratr", "name")
        self.assertIn(self.env.ref("base.user_admin").id, Users.browse(query).ids)

    def test_accent_insensitive(self):
        Partner = self.env["res.partner"]
        partners = Partner.create([{"name": n} for n in ("Jürgen Köhler", "SPÓŁKA Budowlana", "Zoë Lindqvist")])
        scope = [("id", "in", partners.ids)]
        for term, name in (("kohler", "Jürgen Köhler"), ("spolka", "SPÓŁKA Budowlana"), ("zoe lindqvist", "Zoë Lindqvist"), ("köhler", "Jürgen Köhler")):
            found = Partner.search(scope + [("x_smart_search", "ilike", term)])
            self.assertEqual(found.mapped("name"), [name], term)
        dropdown = Partner.web_name_search("jurgen kohler", {"display_name": {}}, domain=scope)
        self.assertEqual([row["id"] for row in dropdown], [partners[0].id])

    def test_swapped_letters(self):
        partner = self.env["res.partner"].create({"name": "Vlinderklep Hoogland"})
        scope = [("id", "=", partner.id)]
        # "vlindreklep": e and r swapped; trigram similarity alone misses it.
        self.assertEqual(self.env["res.partner"].search(scope + [("x_smart_search", "ilike", "vlindreklep")]), partner)
        self.assertEqual(self.env["res.partner"]._pan_smart_search_swaps("abc"), ["acb", "bac"])

    def test_usage_ranks_equal_matches(self):
        Partner = self.env["res.partner"]
        quiet, busy = Partner.create([{"name": "Acme Supply Noord", "is_company": True}, {"name": "Acme Supply Zuid", "is_company": True}])
        Partner.create([{"name": f"Contact {i}", "parent_id": busy.id} for i in range(3)])
        self.env["pan.smart.search.usage"]._pan_smart_search_rebuild()
        result = Partner.web_search_read([("id", "in", (quiet | busy).ids), ("x_smart_search", "ilike", "acme supply")], {})
        self.assertEqual([r["id"] for r in result["records"]], [busy.id, quiet.id])
        # Text still wins: a clearly better match beats a used record.
        result = Partner.web_search_read([("id", "in", (quiet | busy).ids), ("x_smart_search", "ilike", "acme supply noord")], {})
        self.assertEqual(result["records"][0]["id"], quiet.id)

    def test_search_everywhere(self):
        Global = self.env["pan.smart.search.global"]
        models = Global._pan_smart_search_models()
        self.assertTrue(models, "the user's menus give at least one model")
        for model_name in models:
            Model = self.env[model_name]
            name_field = Model._pan_smart_search_name_field()
            record = Model.search([(name_field, "!=", False)], limit=1)
            words = [w for w in (record[name_field] or "").split() if len(w) >= 4 and w.isalpha()]
            if record and words:
                break
        else:
            self.skipTest("no record with a searchable name in the user's menus")
        found = Global.search_everywhere(words[0])
        self.assertIn((model_name, record.id), [(r["model"], r["id"]) for r in found])
        self.assertEqual(Global.search_everywhere(words[0][:2]), [], "too short")
        self._set(False)
        self.assertEqual(Global.search_everywhere(words[0]), [], "off")
