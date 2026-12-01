/** @odoo-module **/

import { onMounted, onWillUnmount } from "@odoo/owl";
import { throttleForAnimation } from "@web/core/utils/timing";
import { patch } from "@web/core/utils/patch";
import { StatusBarField } from "@web/views/fields/statusbar/statusbar_field";

// Odoo folds statusbar steps into "..." menus only on mount and on a window
// resize. Our chatter resizer (chatter_resizer.js) narrows the form after
// mount and on every drag or toggle, so the steps stayed unfolded and wrapped
// onto two rows (#104). Refold whenever the header row changes width; a
// render runs Odoo's own adjustVisibleItems through its useEffect.
patch(StatusBarField.prototype, {
    setup() {
        super.setup(...arguments);
        let observer;
        onMounted(() => {
            // The header row, not the field wrapper: that one takes the width
            // of its folded content and so never grows back.
            const header = this.rootRef.el?.closest(".o_form_statusbar");
            if (!header || typeof ResizeObserver === "undefined") {
                return;
            }
            let width = header.getBoundingClientRect().width;
            const refold = throttleForAnimation(() => this.render());
            observer = new ResizeObserver(() => {
                // Folding changes the height, never the width: no loop.
                const newWidth = header.getBoundingClientRect().width;
                if (Math.abs(newWidth - width) >= 1) {
                    width = newWidth;
                    refold();
                }
            });
            observer.observe(header);
        });
        onWillUnmount(() => observer?.disconnect());
    },
});
