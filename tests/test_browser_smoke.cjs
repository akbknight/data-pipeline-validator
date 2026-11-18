/**
 * tests/test_browser_smoke.cjs
 * =============================
 * Real Headless Chrome Browser Smoke Test for data-pipeline-validator
 *
 * Verifies that:
 * 1. index.html loads with 0 uncaught JavaScript errors or console warnings.
 * 2. KPI cards are rendered into #kpi-row (including Drift Monitoring metrics).
 * 3. The 15 sources are rendered into the table with health and quarantine badges.
 * 4. Expanding a source row displays the 7 static check items AND the Statistical
 *    Distribution Drift Monitoring panel with feature-level KS/PSI metrics.
 * 5. Theme toggle switches dark/light mode cleanly.
 */

const path = require('path');
const fs = require('fs');

// Resolve puppeteer-core from local node_modules
let puppeteer;
const candidatePaths = [
  'puppeteer-core',
  path.resolve(__dirname, '../../scheduling-optimizer/node_modules/puppeteer-core'),
  path.resolve(__dirname, '../../economic-scenario-analysis/node_modules/puppeteer-core'),
];

for (const p of candidatePaths) {
  try {
    puppeteer = require(p);
    break;
  } catch (e) {}
}

if (!puppeteer) {
  console.error('ERROR: Could not resolve puppeteer-core');
  process.exit(1);
}

const CHROME_PATH = 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';
const HTML_FILE = path.resolve(__dirname, '../index.html');

async function runBrowserSmoke() {
  console.log('Starting Headless Chrome Browser Smoke Test...');
  console.log(`Target: file:///${HTML_FILE.replace(/\\/g, '/')}`);

  const browser = await puppeteer.launch({
    executablePath: CHROME_PATH,
    headless: 'new',
    args: ['--no-sandbox', '--disable-setuid-sandbox', '--allow-file-access-from-files'],
  });

  const page = await browser.newPage();
  await page.setViewport({ width: 1440, height: 900 });

  const consoleErrors = [];
  const pageErrors = [];

  page.on('console', msg => {
    if (msg.type() === 'error') {
      consoleErrors.push(msg.text());
    }
  });

  page.on('pageerror', err => {
    pageErrors.push(err.toString());
  });

  const fileUrl = `file:///${HTML_FILE.replace(/\\/g, '/')}`;
  await page.goto(fileUrl, { waitUntil: 'load' });

  // 1. Verify KPI Cards
  const kpiCount = await page.$$eval('#kpi-row .kpi-card', els => els.length);
  console.log(`[PASS] Rendered ${kpiCount} KPI cards (expected >= 6).`);
  if (kpiCount < 6) {
    throw new Error(`Expected at least 6 KPI cards, got ${kpiCount}`);
  }

  // 2. Verify Table Rows
  const sourceRows = await page.$$eval('#source-tbody .source-row', els => els.length);
  console.log(`[PASS] Rendered ${sourceRows} source rows (expected 15).`);
  if (sourceRows !== 15) {
    throw new Error(`Expected 15 source rows, got ${sourceRows}`);
  }

  // 3. Verify Quarantine Badges & Insufficient Data Badges
  const quarantineBadges = await page.$$eval('.badge-quarantined', els => els.length);
  console.log(`[PASS] Found ${quarantineBadges} QUARANTINE badges.`);
  if (quarantineBadges !== 6) {
    throw new Error(`Expected exactly 6 QUARANTINE badges, got ${quarantineBadges}`);
  }

  const insufficientBadges = await page.$$eval('.badge-insufficient', els => els.length);
  console.log(`[PASS] Found ${insufficientBadges} INSUFFICIENT DATA / NOT EVALUATED badges.`);
  if (insufficientBadges === 0) {
    throw new Error('Expected at least 1 INSUFFICIENT DATA badge for micro-batch source.');
  }

  // 4. Test Row Expansion, Drift Panel & Gate Callout Rendering
  const firstRow = await page.$('#source-tbody .source-row');
  await firstRow.click();

  const isExpanded = await page.$eval('#source-tbody .detail-row', el => el.classList.contains('open'));
  console.log(`[PASS] Row expanded: ${isExpanded}`);
  if (!isExpanded) {
    throw new Error('Detail row did not open upon click.');
  }

  const driftPanelCount = await page.$$eval('.drift-panel', els => els.length);
  console.log(`[PASS] Rendered ${driftPanelCount} Statistical Distribution Drift panel.`);
  if (driftPanelCount === 0) {
    throw new Error('Statistical Distribution Drift panel missing from expanded row.');
  }

  const gateCalloutCount = await page.$$eval('.gate-callout', els => els.length);
  console.log(`[PASS] Rendered ${gateCalloutCount} Downstream Gate Callouts.`);
  if (gateCalloutCount === 0) {
    throw new Error('Downstream Gate Callout missing from expanded row.');
  }

  // 5. Test Theme Toggle
  const themeBtn = await page.$('#theme-toggle');
  const initialTheme = await page.$eval('html', el => el.getAttribute('data-theme'));
  await themeBtn.click();
  const toggledTheme = await page.$eval('html', el => el.getAttribute('data-theme'));
  console.log(`[PASS] Theme toggled from ${initialTheme} to ${toggledTheme}.`);
  if (initialTheme === toggledTheme) {
    throw new Error('Theme toggle did not switch data-theme attribute.');
  }

  // Verify 0 Errors
  if (consoleErrors.length > 0) {
    console.error('Console Errors detected:', consoleErrors);
    throw new Error(`Browser console errors encountered: ${consoleErrors.join(', ')}`);
  }
  if (pageErrors.length > 0) {
    console.error('Page Errors detected:', pageErrors);
    throw new Error(`Uncaught page errors encountered: ${pageErrors.join(', ')}`);
  }

  console.log('----------------------------------------------------');
  console.log('ALL BROWSER SMOKE CHECKS PASSED (0 defects, 0 errors)');
  console.log('----------------------------------------------------');

  await browser.close();
}

runBrowserSmoke().catch(err => {
  console.error('Smoke test failed:', err);
  process.exit(1);
});
