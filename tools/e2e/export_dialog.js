// Playwright check for #107 and #108. Needs Odoo 19 on localhost:8069 (db
// with sale + pan_style_pro, admin/admin, and a user demo/demo without
// Settings rights) with at least two sale orders.
// Run: node tools/e2e/export_dialog.js
//
// #107: select two orders, Actions > Export: the export dialog opens and
//       no JS error is raised.
// #108: the column menu tells a non-admin that everyone's view exists and
//       who sets it; an admin gets the switch instead.
const { chromium } = require("playwright");
const BASE = process.env.ODOO_URL || "http://localhost:8069";
let fails = 0;
const ok = (c, m) => { console.log((c ? "PASS " : "FAIL ") + m); if (!c) fails++; };

async function login(browser, user) {
    const page = await (await browser.newContext({ viewport: { width: 1400, height: 900 } })).newPage();
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.goto(`${BASE}/web/login`);
    await page.fill("#login", user);
    await page.fill("#password", user);
    await page.click("button[type=submit]");
    await page.waitForURL(/odoo/);
    return { page, errors };
}

async function openOrders(page) {
    await page.goto(`${BASE}/odoo/action-sale.action_orders`);
    await page.waitForSelector(".o_list_view .o_data_row");
}

(async () => {
    const browser = await chromium.launch();

    // #107, a few times: a race shows up only now and then.
    const { page, errors } = await login(browser, "admin");
    for (let i = 1; i <= 3; i++) {
        await openOrders(page);
        const boxes = page.locator(".o_data_row .o_list_record_selector input");
        await boxes.nth(0).check();
        await boxes.nth(1).check();
        await page.click(".o_control_panel button.dropdown-toggle:has-text('Actions')");
        await page.click(".o-dropdown--menu .o-dropdown-item:has-text('Export')");
        const dialog = await page.waitForSelector(".o_export_data_dialog", { timeout: 10000 }).catch(() => null);
        ok(!!dialog, `#107 run ${i}: export dialog opens`);
        if (dialog) {
            await page.keyboard.press("Escape");
            await page.waitForSelector(".o_export_data_dialog", { state: "detached" });
        }
    }
    ok(errors.length === 0, `#107 no JS errors ${errors.join(" | ")}`);

    // #108 admin: the switch, not the hint.
    await openOrders(page);
    await page.click(".o_optional_columns_dropdown_toggle");
    ok(await page.locator(".pan-view-scope-shared").count() === 1, "#108 admin sees Everyone's view switch");
    ok(await page.locator(".pan-view-scope-shared-locked").count() === 0, "#108 admin gets no lock hint");
    await page.screenshot({ path: "shots/export-admin-columns.png" });

    // #108 non-admin: the hint.
    const demo = await login(browser, "demo");
    await openOrders(demo.page);
    await demo.page.click(".o_optional_columns_dropdown_toggle");
    ok(await demo.page.locator(".pan-view-scope-shared").count() === 0, "#108 user has no Everyone's view switch");
    ok(await demo.page.locator(".pan-view-scope-shared-locked").count() === 1, "#108 user sees who sets everyone's view");
    await demo.page.screenshot({ path: "shots/export-user-columns.png" });
    ok(demo.errors.length === 0, `#108 no JS errors ${demo.errors.join(" | ")}`);

    await browser.close();
    process.exit(fails ? 1 : 0);
})();
