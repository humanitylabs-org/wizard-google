// wizard-social#17: Wizard Social's "Switch on YouTube" opens this app at ?start=service&service=youtube. The owner
// must land on exactly that step: one sheet whose button switches YouTube on for the account that lacks it (and runs
// Google's one-time consent), never the home page with "go find it" text. A service id it doesn't know opens nothing.
// Runs the real app against its fake Google (qa/preview.py, scenario `connected`: two accounts, YouTube off).
// Usage: PLAYWRIGHT_PATH=/path/to/node_modules/playwright node tests/service_deeplink_browser.cjs
'use strict';
const assert = require('node:assert/strict');
const path = require('node:path');
const net = require('node:net');
const { spawn } = require('node:child_process');
const { chromium } = require(process.env.PLAYWRIGHT_PATH || process.env.PLAYWRIGHT_MODULE || 'playwright');

const ROOT = path.resolve(__dirname, '..');
const freePort = () => new Promise(resolve => { const s = net.createServer().listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => resolve(p)); }); });

(async () => {
  const port = await freePort();
  const server = spawn('python3', [path.join(ROOT, 'qa', 'preview.py'), '--port', String(port), '--scenario', 'connected'], { stdio: ['ignore', 'pipe', 'inherit'] });
  await new Promise((resolve, reject) => { server.stdout.on('data', d => { if (String(d).includes('preview')) resolve(); }); server.on('exit', reject); });
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ viewport: { width: 412, height: 900 } });
    const opened = [];
    page.context().on('page', p => opened.push(p));
    await page.goto(`http://127.0.0.1:${port}/?start=service&service=youtube`);
    const sheet = page.locator('#sheet');
    await sheet.locator('h2', { hasText: 'Switch on YouTube' }).waitFor();
    const buttons = sheet.locator('.actions button');
    assert.deepEqual(await buttons.allInnerTexts(), ['On sam@gmail.com', 'On sam@studio.example']); // both accounts lack YouTube
    await buttons.first().click();
    await page.waitForTimeout(1500);
    assert.ok(opened.length === 1, 'the button runs Google\'s one-time consent for YouTube (a sign-in tab opens)');
    assert.match(opened[0].url(), /scope=[^&]*youtube|accounts\.google\.com|about:blank/);

    const again = await browser.newPage({ viewport: { width: 412, height: 900 } });
    await again.goto(`http://127.0.0.1:${port}/?start=service&service=nope`); // not a service: home, no sheet
    await again.locator('.wz-list.account').first().waitFor();
    assert.equal(await again.locator('#sheet').evaluate(d => d.open), false);
    console.log('service deep link: ok');
  } finally {
    await browser.close();
    server.kill();
  }
})().catch(e => { console.error(e); process.exit(1); });
