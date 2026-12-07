// Issue #44 (rule since 28 Oct 2026): a floating panel that carries text is never see-through. Nothing behind a
// Google sheet, its sticky action row or its sticky close button may show through, in any skin, hosted in Wizard
// (transparent canvas) or opened on its own.
// Proof: paint each panel twice, once over loud text and once over an empty page in another colour, and require
// identical pixels. "hosted" is what Wizard's app client really hands the app: only its TOKENS list, set inline on
// <html> (wizard-ux web/core/app-client.js applyTheme), plus data-wz-hosted, and never --wz-panel.
// Modelled on wizard-messenger tests/opaque_overlays_browser.cjs.
// Usage: PLAYWRIGHT_PATH=/path/to/node_modules/playwright node tests/opaque_sheets_browser.cjs
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require(process.env.PLAYWRIGHT_PATH || process.env.PLAYWRIGHT_MODULE || 'playwright');

const ROOT = path.resolve(__dirname, '..');
const web = f => fs.readFileSync(path.join(ROOT, 'web', f), 'utf8');
// The app's own stylesheets, in index.html order, and the real sheet wiring (close button, grip).
const css = ['tokens.css', 'ui.css', 'standalone.css', 'styles.css'].map(web).join('\n');
const sheetJs = web('sheet.js');
// The five skins as the shell sends them (qa/skins.json), plus a light skin.
const SKINS = Object.fromEntries(Object.entries(JSON.parse(fs.readFileSync(path.join(ROOT, 'qa', 'skins.json'), 'utf8'))).map(([k, v]) => [k, v]));
SKINS['obsidian-light'] = { colorScheme: 'light', tokens: { canvas: 'transparent', base: '#ffffff', chrome: 'rgba(255,255,255,.82)', overlay: 'rgba(255,255,255,.72)',
  surface: 'color-mix(in srgb, #111111 6%, transparent)', 'surface-raised': 'color-mix(in srgb, #111111 10%, transparent)', text: '#111111', 'text-secondary': '#444444',
  'text-muted': '#777777', border: 'rgba(0,0,0,.2)', accent: '#6844aa', 'accent-soft': 'color-mix(in srgb, #6844aa 16%, transparent)', 'on-accent': '#ffffff', 'reader-surface': 'transparent' } };
assert(!JSON.stringify(SKINS).includes('panel'), 'the hosted tokens never carry --wz-panel');

const loud = Array.from({ length: 60 }, (_, i) => `<p style="margin:0;font:700 28px sans-serif;color:${i % 2 ? '#fff' : '#ff0'}">BEHIND TEXT ${i} WWWWWWWWWWWW</p>`).join('');
const under = Array.from({ length: 40 }, (_, i) => `<p class="under" style="margin:0;font:700 22px sans-serif;color:${i % 2 ? '#0ff' : '#f0f'}">SHEET TEXT ${i} WWWWWWWWWW</p>`).join('');
const inline = tokens => Object.entries(tokens).map(([k, v]) => `--wz-${k}:${v}`).join(';');
const root = (mode, skin) => mode === 'standalone' ? '' : `data-skin="${skin}" data-color-scheme="${SKINS[skin].colorScheme}" data-presentation="window" data-wz-hosted="" class="wz-hosted" style="color-scheme:${SKINS[skin].colorScheme};${inline(SKINS[skin].tokens)}"`;
const html = (mode, skin) => `<!doctype html><html ${root(mode, skin)}><head><meta name="viewport" content="width=device-width,initial-scale=1">
<style>${css}\n*,*::before,*::after,*::backdrop{animation:none!important;transition:none!important}</style></head>
<body><div id="behind">${loud}</div>
<dialog id="sheet" class="wz-sheet" aria-labelledby="t"><h2 id="t">Google account</h2>${under}
<div class="actions"><button class="wz-button secondary">Save name</button><button class="wz-button secondary danger">Disconnect</button></div></dialog>
<script>${sheetJs}</script><script>WzSheet.open(document.getElementById('sheet'));</script></body></html>`;

// name, selector, what to hide for the bare shot (the page behind, and for the sticky parts the sheet text under them)
const PANELS = [['sheet', '#sheet', false], ['action row', '#sheet > .actions:last-child', true], ['close button', '#sheet > .wz-sheet-x', true]];

async function bare(page, inside, on) {
  await page.evaluate(([inside, on]) => {
    document.getElementById('behind').style.visibility = on ? 'hidden' : '';
    document.body.style.background = on ? '#00ff00' : '#000000';
    document.documentElement.style.backgroundColor = on ? '#00ff00' : '';
    if (inside) document.querySelectorAll('#sheet .under, #sheet > h2').forEach(e => { e.style.visibility = on ? 'hidden' : ''; });
  }, [inside, on]);
}

(async () => {
  const browser = await chromium.launch(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {});
  const results = [];
  try {
    for (const viewport of [{ width: 412, height: 892 }, { width: 1100, height: 800 }]) {
      for (const scheme of ['dark', 'light']) {
        const page = await (await browser.newContext({ viewport, deviceScaleFactor: 1, colorScheme: scheme })).newPage();
        const cases = scheme === 'dark' ? [...Object.keys(SKINS).map(s => ['hosted', s]), ['standalone', 'standalone']] : [['standalone', 'standalone-light']];
        for (const [mode, skin] of cases) {
          await page.setContent(html(mode, skin));
          await page.waitForSelector('#sheet[open] > .wz-sheet-x');
          // Scroll the sheet's text under both sticky parts.
          await page.evaluate(() => { const s = document.getElementById('sheet'); s.scrollTop = Math.floor((s.scrollHeight - s.clientHeight) / 2); });
          for (const [name, sel, inside] of PANELS) {
            const b = await page.locator(sel).boundingBox();
            assert(b && b.width > 20 && b.height > 20, `${name} rendered (${mode} ${skin})`);
            // Inside the rounded corners and the borders, so only the panel's own fill is compared.
            const pad = name === 'close button' ? 9 : 14;
            const clip = { x: b.x + pad, y: b.y + pad, width: b.width - 2 * pad, height: Math.min(b.height - 2 * pad, viewport.height - b.y - pad) };
            await bare(page, inside, false);
            const over = await page.screenshot({ clip });
            await bare(page, inside, true);
            const empty = await page.screenshot({ clip });
            await bare(page, inside, false);
            const style = await page.locator(sel).evaluate(e => { const c = getComputedStyle(e); return { bg: c.backgroundColor, image: c.backgroundImage, blur: c.backdropFilter }; });
            results.push({ width: viewport.width, mode, skin, panel: name, opaque: over.equals(empty), ...style });
          }
        }
        await page.context().close();
      }
    }
  } finally { await browser.close(); }
  const bad = results.filter(r => !r.opaque);
  console.log(JSON.stringify({ checked: results.length, see_through: bad }, null, 1));
  assert(results.filter(r => r.mode === 'hosted').map(r => r.skin).includes('obsidian-light'), 'a light skin is checked hosted');
  assert.equal(bad.length, 0, 'Google sheets, their action row and close button must be fully opaque');
  console.log(`PASS opaque sheets (${results.length} panel checks)`);
})().catch(e => { console.error(e); process.exit(1); });
