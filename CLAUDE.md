# CLAUDE.md

## Project

`odoo-style-pro` — Style Pro by Pantalytics for Odoo 19 and 20 (Community + Enterprise).

Gives Odoo a modern, consumer-grade look and feel (think Linear/Vercel) using the Pantalytics brand. Four Odoo modules: `pan_style_pro` (Community-compatible base), `pan_style_pro_enterprise` (auto-install bridge for Enterprise features), `pan_style_pro_knowledge` (auto-install bridge for the public Knowledge sidebar) and `pan_style_pro_search` (smart search in every model, off by default; see docs/SMART_SEARCH.md).

## Brand tokens (source of truth: `pantalytics-brand/src/pages/kleuren.astro`)

- **Light accent:** `#5b58d8` / hover `#4a47c4` (WCAG AA on white)
- **Dark accent:** `#9b99ff` / hover `#7370ff`
- **Light bg:** `#ffffff` / secondary `#f4f5f7`
- **Dark bg:** `#001d21` / secondary `#002328`
- **Text dark-on-light:** `#001d21` / secondary `rgba(0,29,33,0.6)`
- **Text light-on-dark:** `#ffffff` / secondary `rgba(255,255,255,0.6)`
- **Font:** Murecho, one typeface: 500 headings, labels and buttons, 400 body (brand.pantalytics.com/en/typography)
- **No shadows:** elevation is a 1px border; `--pan-shadow-*` are `none`
- **Text on accent:** `--pan-accent-foreground` (white light, `#001d21` dark)
- **Prefix all tokens with:** `--pan-`

## Architecture

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for full details.

- Design tokens via CSS custom properties (`--pan-*`) on `:root`
- Dark mode tokens in `pan_style_pro_enterprise` via `web.assets_web_dark` bundle
- SCSS partials in `pan_style_pro/static/src/scss/`
- OWL patches in `pan_style_pro/static/src/js/patches/`
- Asset registration via `__manifest__.py` `assets` dict (no separate `assets.xml`)

## Module split

| Module | Depends | auto_install | Purpose |
|---|---|---|---|
| `pan_style_pro` | `web` | No | All Community-compatible styling, navbar search bar, app icons |
| `pan_style_pro_enterprise` | `pan_style_pro`, `web_enterprise` | **Yes** | Home menu patch, dark mode tokens |
| `pan_style_pro_knowledge` | `pan_style_pro_enterprise`, `website_knowledge` | **Yes** | Public Knowledge sidebar: a caret only on pages with children. One JSON route, one OWL patch, one template extension |
| `pan_style_pro_search` | `pan_style_pro`, `mail` | **Yes** | Smart search in every model: words in any order, typos (pg_trgm), best match first. Fields come from each model's search view; descriptions and chatter through a full-text index. Off until switched on in Settings > Style Pro. See [docs/SMART_SEARCH.md](docs/SMART_SEARCH.md) |

## Conventions

### Odoo module
- Module technical name: `pan_style_pro`
- Module display name: "Style Pro" (like "Mail Pro"; the company is in `author`)
- All custom CSS/SCSS must use `--pan-` prefixed tokens — never hardcode colors or fonts. Accent tints: `rgba(var(--pan-accent-rgb), x)` (lint fails on a hardcoded accent in hex or rgb)
- OWL patches use `patch()` from `@web/core/utils/patch` — never replace components wholesale
- Enterprise-only code goes in `pan_style_pro_enterprise/`

### SCSS
- Partials prefixed with `_` (e.g. `_tokens.scss`, `_components.scss`)
- No `main.scss` entry point — each partial is registered individually in `__manifest__.py`
- Icon fonts (`oi`, `fa`) must be preserved — see `_typography.scss`

### JavaScript
- OWL services accessed via `useService()` in `setup()`
- No jQuery — vanilla JS or OWL only
- Files named in snake_case

### Naming
- CSS classes: `pan-` prefix for any new classes (e.g. `.pan-navbar-search`)
- Do not prefix classes that purely override existing Odoo classes

## Branches and environments

Release route decided 1-12-2026 (vault `💻 Product/Infra/Release route per kind of project`):

- `main` is **staging**. Work in feature branches and open PRs against `main`. CloudPepper
  staging instances follow `main` and update on every push (auto-update and auto-upgrade on).
- Version branches (`19.0`, and `18.0`/`20.0` where they exist) are **production**. Update
  them only by promoting `main` into them; never commit to a version branch directly.
  Production instances do not auto-update.
- A customer in a freeze before go-live (Juffermans until 4-1-2027) gets a version-branch
  change on production only through a deliberate deploy.
- CloudPepper stores the branch and the deploy flags per instance, even though the addon
  has one id. A restore or refresh of staging turns the flags off: check them in the
  dashboard afterwards, one flag per call.

## CI

`tools/ci.sh lint` before pushing — ruff, SCSS compile, asset-path and brand-token
checks. The workflows in `.github/workflows/` only wrap these scripts. Module code
changes need a manifest version bump, per module, or CI fails.

## Related repos

| Repo | Path | Purpose |
|---|---|---|
| `pantalytics-website` | `../pantalytics-website` | Brand token source of truth |
| `pantalytics-brand` | `../pantalytics-brand` | Logo and brand assets |
| `odoo-pantalytics` | `../odoo-pantalytics` | Main Pantalytics Odoo config |
| `odoo-core` | `../odoo-core` | Custom Pantalytics addons |
| `odoo-enterprise` | `../odoo-enterprise` | Odoo 19 Enterprise source (reference) |

## What NOT to do

- Don't modify files in `odoo-enterprise` — reference only
- Don't add Tailwind or other utility CSS frameworks
- Don't use Google Fonts CDN — fonts must be self-hosted
- Don't hardcode `#9b99ff` or other brand values outside of `_tokens.scss`
- Don't add `web_enterprise` as a dependency to `pan_style_pro` — use the bridge module

## Upgrades run next to live crons

CloudPepper runs `-u` while the old service and its crons keep running, and
crons cannot be paused (confirmed by CloudPepper, 30-11-2026). Odoo upgrades in
repeatable read, so a cron writing the same rows makes PostgreSQL abort the
upgrade. The host restarts on the new code anyway, over the old schema:
`column ... does not exist` on every request (Juffermans prod, 26-11-2026).

- Bump `version` in `__manifest__.py` on every change to a module. Without a
  higher version no host runs `-u`.
- New stored field with a default on a table a cron writes: create the column
  in a pre-migrate, `ALTER TABLE t ADD COLUMN IF NOT EXISTS c <type> DEFAULT <value>`.
  PostgreSQL does that without touching rows, and Odoo then skips its own fill.
- Rewriting rows of such a table (data migration, rename, new stored compute):
  deactivate the cron first, release, check the installed version, reactivate.
- Keep per-run cron state (last run, cursors) in its own table, not on the
  business table. Make crons idempotent: jobs that came due during the restart
  run once afterwards.
- After a release with a schema change, compare `latest_version` per instance
  with the manifest. A failed upgrade also shows in CloudPepper's notification
  center.

Full rule: vault `💻 Product/Odoo/Technical/Custom module conventies.md`.
