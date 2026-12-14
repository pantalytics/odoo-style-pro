# App banner

`pan_style_pro/static/description/banner.png` is rendered from `banner.html`
(1120 x 560, Murecho and the icon from the module itself):

```bash
cd tools/banner
node -e "const {chromium}=require('playwright');(async()=>{const b=await chromium.launch();const p=await b.newPage({viewport:{width:1120,height:560}});await p.goto('file://'+process.cwd()+'/banner.html');await p.waitForTimeout(500);await p.screenshot({path:'../../pan_style_pro/static/description/banner.png'});await b.close()})()"
```
