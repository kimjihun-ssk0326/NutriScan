const { chromium } = require('playwright'); const fs = require('fs'); const path = require('path');
const RES = '/home/user/kimjihun-ssk0326/nutriscan/frontend/android/app/src/main/res';
const dens = { mdpi: 1, hdpi: 1.5, xhdpi: 2, xxhdpi: 3, xxxhdpi: 4 };
const read = f => fs.readFileSync(f, 'utf8');
(async () => {
  const b = await chromium.launch();
  const shot = async (html, w, h, file, transparent = true) => {
    const p = await b.newPage({ viewport: { width: w, height: h }, deviceScaleFactor: 1 });
    await p.setContent(`<html><body style="margin:0;background:transparent">${html}</body></html>`);
    await p.screenshot({ path: file, omitBackground: transparent, clip: { x: 0, y: 0, width: w, height: h } });
    await p.close();
  };
  const sized = (svg, s) => svg.replace('<svg ', `<svg width="${s}" height="${s}" style="display:block" `);
  for (const [d, k] of Object.entries(dens)) {
    await shot(sized(read('legacy.svg'), 48*k), 48*k, 48*k, `${RES}/mipmap-${d}/ic_launcher.png`);
    await shot(sized(read('legacy-round.svg'), 48*k), 48*k, 48*k, `${RES}/mipmap-${d}/ic_launcher_round.png`);
    await shot(sized(read('fg.svg'), 108*k), 108*k, 108*k, `${RES}/mipmap-${d}/ic_launcher_foreground.png`);
  }
  // splash: icon + wordmark on the app background colour
  const splash = (w, h) => {
    const s = Math.round(Math.min(w, h) * 0.22);
    return `<div style="width:${w}px;height:${h}px;background:#f7faf8;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:${Math.round(s*.18)}px">
      ${sized(read('logo-icon.svg'), s)}
      <div style="font-family:Inter,sans-serif;font-weight:800;font-size:${Math.round(s*.42)}px;letter-spacing:-.5px;color:#172b22">Nutri<span style="color:#18a363">Scan</span></div></div>`;
  };
  for (const dir of fs.readdirSync(RES).filter(n => n.startsWith('drawable'))) {
    const f = path.join(RES, dir, 'splash.png'); if (!fs.existsSync(f)) continue;
    const buf = fs.readFileSync(f); const w = buf.readUInt32BE(16), h = buf.readUInt32BE(20);
    await shot(splash(w, h), w, h, f, false);
  }
  // preview sheet
  const prev = `<div style="display:flex;gap:24px;align-items:center;padding:20px;background:#dfe5e1">
    <img src="${RES}/mipmap-xxxhdpi/ic_launcher.png" width="96"><img src="${RES}/mipmap-xxxhdpi/ic_launcher_round.png" width="96">
    <div style="width:96px;height:96px;border-radius:50%;overflow:hidden;background:#fff"><img src="${RES}/mipmap-xxxhdpi/ic_launcher_foreground.png" width="144" style="margin:-24px"></div>
    ${sized(read('favicon.svg'), 16)} ${sized(read('favicon.svg'), 32)}
    <img src="${RES}/drawable-port-xxhdpi/splash.png" height="260"></div>`;
  const p = await b.newPage({ viewport: { width: 760, height: 300 }, deviceScaleFactor: 1 });
  await p.goto('file:///'); await p.setContent(prev); await p.waitForTimeout(300);
  await p.screenshot({ path: 'preview.png' }); await b.close();
})();
