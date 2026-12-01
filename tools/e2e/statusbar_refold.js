// Playwright check that the statusbar refolds when the chatter resizer changes
// the form width (#104). Needs Odoo 19 on localhost:8069 (db with sale +
// pan_style_pro, admin/admin, user language nl_NL) and sale.order 1 in state
// "sent". Run: node tools/e2e/statusbar_refold.js. Screenshots land in ./shots/.
const {chromium}=require('playwright');const S=".";let fails=0;
const ok=(c,m)=>{console.log((c?'PASS ':'FAIL ')+m);if(!c)fails++;};
(async()=>{const b=await chromium.launch();
for (const W of [1400,1500,1920]){
const p=await (await b.newContext({viewport:{width:W,height:900}})).newPage();
const errs=[];p.on('pageerror',e=>errs.push(e.message));
await p.goto('http://localhost:8069/web/login'); await p.fill('#login','admin'); await p.fill('#password','admin');
await p.click('button[type=submit]'); await p.waitForURL(/odoo/);
await p.evaluate(()=>localStorage.removeItem('pan_chatter_ratio'));
await p.goto('http://localhost:8069/odoo/sales/1'); await p.waitForSelector('.o_statusbar_status'); await p.waitForTimeout(1500);
const st=()=>p.evaluate(()=>{const r=document.querySelector('.o_statusbar_status');const f=r.querySelector(':scope > :not(.d-none)');return {wrap:r.getBoundingClientRect().height>f.getBoundingClientRect().height+1,n:[...r.querySelectorAll('button')].filter(e=>e.offsetParent).length}});
let s=await st(); ok(!s.wrap,`${W} load: one row (${s.n} buttons)`);
await p.locator('.o_form_statusbar').screenshot({path:`${S}/shots/fix-${W}-load.png`});
const fv=await (await p.$('.o_form_view')).boundingBox(); const hb=await (await p.$('.pan-chatter-resize-handle')).boundingBox();
for (const r of [0.3,0.8,0.45]){
  const h=await (await p.$('.pan-chatter-resize-handle')).boundingBox();
  await p.mouse.move(h.x+h.width/2,h.y+h.height/2+40);await p.mouse.down();await p.mouse.move(fv.x+fv.width*r,450,{steps:10});await p.mouse.up();await p.waitForTimeout(300);
  s=await st(); ok(!s.wrap,`${W} drag to ${r}: one row (${s.n} buttons)`); if(r===0.8&&W===1920) ok(s.n===3,"1920 wide again: all 3 steps back");
  await p.locator('.o_form_statusbar').screenshot({path:`${S}/shots/fix-${W}-${r}.png`});
}
ok(errs.length===0,`${W} no JS errors ${errs}`);
}
await b.close();process.exit(fails?1:0);})();
