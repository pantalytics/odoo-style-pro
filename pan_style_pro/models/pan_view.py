import logging

import psycopg2

from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError

_logger = logging.getLogger(__name__)

# What a view may carry, and the shape each part must have. Keys outside this
# set are refused, so the web client cannot smuggle state into the row.
VIEW_PARTS = ("columns", "sort", "filter", "group_by", "detail")

# Whose view it is and what it is a view of. Set when the row is made; only an
# administrator changes them afterwards, or a user could hand a view to
# someone else or turn their own into everyone's.
FIXED_FIELDS = ("user_id", "res_model", "view_type")

# How much a card shows (the detail level, on the kanban view of a model):
# 1 its title, 2 its title and text, 3 everything, the model's own card.
DETAIL_LEVELS = (1, 2, 3)

# A search facet, as the search bar shows it. Three kinds:
#   filter  a predefined filter of the model's search view, by its XML name;
#           a date filter also carries the chosen periods (Odoo generator ids
#           such as "month", "year", "this_quarter")
#   field   a value typed into the search bar for one search field
#           ("Customer: Acme"): the field's name in the search view, the value
#           and the facet label; operator only when the search view set one
#   domain  a custom filter, as a domain, with the label shown on the pill
SEARCH_FACETS = {
    "filter": ({"name"}, {"options"}),
    "field": ({"name", "value", "label"}, {"operator"}),
    "domain": ({"domain"}, {"label"}),
}

# Odoo's own view type names, so the row can be matched to a view switcher
# button without translation. Only "list" is used by the web client today.
VIEW_TYPES = [
    ("list", "List"),
    ("kanban", "Kanban"),
    ("calendar", "Calendar"),
    ("pivot", "Pivot"),
    ("graph", "Graph"),
    ("activity", "Activity"),
]


class PanView(models.Model):
    """A user's view on a model, in the Airtable sense.

    The model is the table; the view is how one user looks at it in one view
    type: which columns, in which order, how wide, sorted how, which search
    (filters and typed values in the search bar) and grouped how. One view per user per model per type for now. The row is
    keyed on the model rather than on an ir.ui.view, so it follows the user
    into every list of that model; columns a list does not have are skipped.

    The web client loads all of a user's views once at login (session_info)
    and saves a view whenever the user changes it. Later: a name, several
    views per model and type, shared views.
    """

    _name = "pan.view"
    _description = "Personal view"
    _rec_name = "res_model"

    user_id = fields.Many2one(
        "res.users", index=True, ondelete="cascade", help="Empty: the view everyone gets who has no view of their own."
    )
    res_model = fields.Char(string="Model", required=True)
    view_type = fields.Selection(VIEW_TYPES, required=True, default="list")
    columns = fields.Json(
        help="Ordered list of {name, visible, width}. name is the field, visible a boolean "
        "(default true), width in pixels or absent."
    )
    sort = fields.Json(help="List of {name, asc}, first sort key first.")
    # "filter", not "search": a field named search would shadow Model.search().
    filter = fields.Json(
        help="The search bar, as a list of facets: {type: filter, name, options}, "
        "{type: field, name, value, label, operator} or {type: domain, domain, label}."
    )
    group_by = fields.Json(help="List of field names to group by, outer group first.")
    detail = fields.Integer(
        help="How much a card of this model shows: 1 its title, 2 its title and text, "
        "3 everything. Empty: everything. Stored on the kanban view."
    )

    _unique_user_model_type = models.Constraint(
        "unique(user_id, res_model, view_type)",
        "A user has one view per model and view type.",
    )
    _unique_shared_model_type = models.UniqueIndex(
        "(res_model, view_type) WHERE user_id IS NULL",
        "There is one shared view per model and view type.",
    )

    def _part(self, name):
        """The stored value of one part, or None: an empty Json field reads as False."""
        value = self[name]
        # An empty Json reads as False, an empty Integer as 0.
        return None if value is False or (name == "detail" and not value) else value

    @staticmethod
    def _facet_ok(facet):
        if not isinstance(facet, dict) or facet.get("type") not in SEARCH_FACETS:
            return False
        required, optional = SEARCH_FACETS[facet["type"]]
        if not required <= set(facet) <= required | optional | {"type"}:
            return False
        if facet["type"] == "filter":
            return (
                isinstance(facet["name"], str)
                and facet["name"]
                and isinstance(facet.get("options", []), list)
                and all(isinstance(o, str) and o for o in facet.get("options", []))
            )
        if facet["type"] == "field":
            return (
                isinstance(facet["name"], str)
                and facet["name"]
                and isinstance(facet["label"], str)
                and isinstance(facet.get("operator", ""), str)
            )
        return isinstance(facet["domain"], list) and isinstance(facet.get("label", ""), str)

    def write(self, vals):
        fixed = sorted(set(vals) & set(FIXED_FIELDS))
        if fixed and not (self.env.su or self.env.user.has_group("base.group_system")):
            raise AccessError(self.env._("Only an administrator can change whose view this is: %s", ", ".join(fixed)))
        return super().write(vals)

    def _known_field(self, name):
        """Does the view's model have this field? Checked on the first part of
        a path (partner_id.name) or a grouping (date:month)."""
        if self.res_model not in self.env:
            return False
        return name.split(".")[0].split(":")[0] in self.env[self.res_model]._fields

    @api.constrains("res_model", "sort")
    def _check_fields_exist(self):
        """A sort on a field the model does not have fails the list of
        everyone who gets the view."""
        for record in self:
            if record.res_model not in self.env:
                raise ValidationError(self.env._("Unknown model: %s", record.res_model))
            sort = record._part("sort")
            names = [item["name"] for item in sort or [] if isinstance(item, dict) and isinstance(item.get("name"), str)]
            unknown = [name for name in names if not record._known_field(name)]
            if unknown:
                raise ValidationError(self.env._("Unknown fields in sort: %s", ", ".join(unknown)))

    @api.constrains("columns", "sort", "filter", "group_by", "detail")
    def _check_shape(self):
        for record in self:
            columns, sort, filter_, group_by, detail = (record._part(part) for part in VIEW_PARTS)
            if detail is not None and detail not in DETAIL_LEVELS:
                raise ValidationError(self.env._("detail must be 1 (titles), 2 (titles and text) or 3 (everything)."))
            if columns is not None and not (
                isinstance(columns, list)
                and all(
                    isinstance(col, dict)
                    and isinstance(col.get("name"), str)
                    and col["name"]
                    and set(col) <= {"name", "visible", "width"}
                    and isinstance(col.get("visible", True), bool)
                    and ("width" not in col or isinstance(col["width"], (int, float)))
                    for col in columns
                )
                and len({col["name"] for col in columns}) == len(columns)
            ):
                raise ValidationError(self.env._("columns must be a list of {name, visible, width}."))
            if sort is not None and not (
                isinstance(sort, list)
                and all(
                    isinstance(item, dict)
                    and isinstance(item.get("name"), str)
                    and item["name"]
                    and set(item) <= {"name", "asc"}
                    and isinstance(item.get("asc", True), bool)
                    for item in sort
                )
            ):
                raise ValidationError(self.env._("sort must be a list of {name, asc}."))
            if filter_ is not None and not (isinstance(filter_, list) and all(map(self._facet_ok, filter_))):
                raise ValidationError(self.env._("filter must be a list of filter, field or domain facets."))
            if group_by is not None and not (
                isinstance(group_by, list)
                and all(isinstance(name, str) and name for name in group_by)
            ):
                raise ValidationError(self.env._("group_by must be a list of field names."))

    def _to_dict(self):
        self.ensure_one()
        view = {part: self._part(part) for part in VIEW_PARTS if self._part(part) is not None}
        if "sort" in view:
            # Stored before the check above, or the field is gone since.
            view["sort"] = [item for item in view["sort"] if self._known_field(item["name"])]
        return view

    def _find(self, res_model, view_type, shared):
        return self.search(
            [
                ("user_id", "=", False if shared else self.env.uid),
                ("res_model", "=", res_model),
                ("view_type", "=", view_type),
            ],
            limit=1,
        )

    @api.model
    def get_user_views(self):
        """{res_model: {view_type: {mine, shared}}} for the current user; a
        missing side is None. The web client shows mine when present, else
        shared. Not named get_views: that is Odoo's view loader, which this
        shadowed (opening pan.view in any view raised a TypeError)."""
        result = {}
        for record in self.search(["|", ("user_id", "=", self.env.uid), ("user_id", "=", False)]):
            side = result.setdefault(record.res_model, {}).setdefault(
                record.view_type, {"mine": None, "shared": None}
            )
            side["shared" if not record.user_id else "mine"] = record._to_dict()
        return result

    @api.model
    def _session_views(self):
        """get_user_views() for session_info, which must never fail the page
        load. Hosting pulls new code before the module upgrade runs, and a
        restart in between serves it: the code then knows a column the
        database does not have yet (as `detail` in 19.0.1.11), and reading
        any view fails. Until the upgrade has run the web client gets no
        views."""
        try:
            with self.env.cr.savepoint():
                return self.get_user_views()
        except psycopg2.Error:
            self.env.invalidate_all(flush=False)
            _logger.warning("pan.view cannot be read until pan_style_pro is upgraded; the web client gets no views.")
            return {}

    @api.model
    def save(self, res_model, values, view_type="list", shared=False):
        """Create or update a view on a model: the current user's own, or with
        ``shared`` everyone's (administrators only, by record rule).

        ``values`` holds any subset of columns, sort, filter, group_by and detail; parts
        left out keep their stored value, a part set to None is cleared.
        Returns the view as get_views() would.
        """
        unknown = set(values) - set(VIEW_PARTS)
        if unknown:
            raise ValidationError(self.env._("Unknown view parts: %s", ", ".join(sorted(unknown))))
        record = self._find(res_model, view_type, shared)
        if record:
            record.write(values)
        else:
            record = self.create(
                {
                    "user_id": False if shared else self.env.uid,
                    "res_model": res_model,
                    "view_type": view_type,
                    **values,
                }
            )
        return record._to_dict()

    @api.model
    def reset(self, res_model, view_type="list", shared=False):
        """Forget a view: the current user's own, or with ``shared`` everyone's."""
        self._find(res_model, view_type, shared).unlink()
        return True
