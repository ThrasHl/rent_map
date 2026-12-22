'use strict';
// Keep Playwright's temporary profiles and installed browser binaries local to this checkout.
const fs = require('node:fs');
const path = require('node:path');
const work = path.resolve(__dirname, '..', 'work');
fs.mkdirSync(work, {recursive: true});
process.env.PLAYWRIGHT_BROWSERS_PATH ||= path.join(work, 'pw-browsers');
for (const key of ['TMPDIR', 'TEMP', 'TMP']) process.env[key] = work;
const {chromium, firefox} = require('playwright-core');

async function launchBrowser() {
  const engine = process.env.RENT_BROWSER || (process.platform === 'win32' ? 'msedge' : 'chromium');
  switch (engine) {
    case 'firefox':
      return firefox.launch({headless: true});
    case 'chromium':
      return chromium.launch({channel: 'chromium', headless: true});
    case 'msedge':
    case 'chrome':
      return chromium.launch({channel: engine, headless: true});
    default:
      throw Error('RENT_BROWSER 必须为 msedge、chrome、chromium 或 firefox');
  }
}
module.exports = {launchBrowser};
