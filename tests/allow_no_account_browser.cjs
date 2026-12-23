// wizard-os#1818: Allow on an app's request never opens an empty "which account?" sheet. With only Quick connect
// accounts (Composio's, which can't be shared with other apps) it says why and offers the sign-in; with several
// accounts signed in here it lists exactly those. Runs the real app against its fakes (qa/preview.py).
// Usage: PLAYWRIGHT_PATH=/path/to/node_modules/playwright node tests/allow_no_account_browser.cjs
'use strict';
const assert = require('node:assert/strict');
const path = require('node:path');
const net = require('node:net');
const { spawn } = require('node:child_process');
const { chromium } = require(process.env.PLAYWRIGHT_PATH || process.env.PLAYWRIGHT_MODULE || 'playwright');

const ROOT = path.resolve(__dirname, '..');
const freePort = () => new Promise(resolve => { const s = net.createServer().listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => resolve(p)); }); });

async function preview(scenario) {
  const port = await freePort();
  const server = spawn('python3', [path.join(ROOT, 'qa', 'preview.py'), '--port', String(port), '--scenario', scenario], { stdio: ['ignore', 'pipe', 'inherit'] });
  await new Promise((resolve, reject) => { server.stdout.on('data', d => { if (String(d).includes('preview')) resolve(); }); server.on('exit', reject); });
  return { port, server };
}

(async () => {
  const quick = await preview('composio-ask'), own = await preview('connected');
  const browser = await chromium.launch();
  try {
    for (const width of [412, 1440]) {
      // 1. Only Quick connect accounts, Social asks for YouTube: an explanation and a way, not an empty picker.
      const page = await browser.newPage({ viewport: { width, height: 900 } });
      await page.goto(`http://127.0.0.1:${quick.port}/`);
      const card = page.locator('.wz-card.ask', { hasText: 'Social wants to' });
      await card.locator('button', { hasText: 'Allow' }).click();
      const sheet = page.locator('#sheet');
      await sheet.locator('h2', { hasText: 'Social needs a Google sign-in' }).waitFor();
      const text = await sheet.innerText();
      assert.match(text, /Social asks for YouTube/);
      assert.match(text, /Quick connect, which can't be shared with other apps/);
      assert.doesNotMatch(text, /which account\?/);
      assert.deepEqual(await sheet.locator('.actions button').allInnerTexts(), ['Sign in to Google', 'Decline', 'Not now']);
      await sheet.locator('button', { hasText: 'Not now' }).click();
      await page.waitForTimeout(300);
      assert.equal(await sheet.evaluate(d => d.open), false);
      assert.equal(await card.count(), 1, 'Not now keeps the request waiting');
      await card.locator('button', { hasText: 'Allow' }).click();
      await sheet.locator('button', { hasText: 'Sign in to Google' }).click();
      await sheet.locator('h2', { hasText: 'How Wizard signs in to Google' }).waitFor(); // sign-in not set up yet: the way to set it up
      await page.close();
    }

    // 2. Two accounts signed in here: the picker lists exactly them, and choosing one allows.
    const page = await browser.newPage({ viewport: { width: 412, height: 900 } });
    await page.goto(`http://127.0.0.1:${own.port}/`);
    await page.locator('.wz-card.ask', { hasText: 'Music wants to' }).locator('button', { hasText: 'Allow' }).click();
    const sheet = page.locator('#sheet');
    await sheet.locator('h2', { hasText: 'Music: which account?' }).waitFor();
    const rows = await sheet.locator('.wz-row, button.row, .row').allInnerTexts();
    assert.ok(rows.some(r => r.includes('sam@gmail.com')) && rows.some(r => r.includes('sam@studio.example')), rows.join(' | '));
    await sheet.getByText('sam@gmail.com').first().click();
    await page.locator('.wz-card.ask', { hasText: 'Music wants to' }).waitFor({ state: 'detached' });
    console.log('allow with no shareable account: ok');
  } finally {
    await browser.close();
    quick.server.kill(); own.server.kill();
  }
})().catch(e => { console.error(e); process.exit(1); });
