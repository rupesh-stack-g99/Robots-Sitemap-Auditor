/**
 * Sitemap checker: finds 404 pages and duplicate URLs.
 * Sheet columns: A = Projects, B = Website URL, C = SEO Team Lead
 * Results are added after your last used column; details go to "Sitemap Issues".
 */
const CFG = {
  ISSUES: 'Sitemap Issues',
  QUEUE: '_SitemapQueue',
  BATCH: 40,                  // URLs checked in parallel
  MAX_RUN_MS: 4 * 60 * 1000,  // pause before Google's 6-minute limit
  MAX_SITEMAPS: 200,          // child sitemaps read per website
  IGNORE_TRAILING_SLASH: true, // treat /page and /page/ as duplicates
  GREEN: '#b7e1cd',
  RED: '#f4c7c3'
};

const HEADERS = ['Sitemap URL', 'Total URLs', '404 Pages', 'Duplicate URLs',
                 'Other Errors', 'Status', 'Last Checked'];

function onOpen() {
  SpreadsheetApp.getUi().createMenu('Sitemap Checker')
    .addItem('Check all websites', 'startCheck')
    .addItem('Stop', 'stopCheck')
    .addToUi();
}

/** Starts a fresh check. Run this from the tab that lists your projects. */
function startCheck() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const main = ss.getActiveSheet();
  if (main.getRange('B1').getDisplayValue().trim() !== 'Website URL') {
    SpreadsheetApp.getUi().alert('Open the tab where B1 is "Website URL", then run again.');
    return;
  }
  stopCheck();

  // Find the result columns, or add them after the last used column
  const top = main.getRange(1, 1, 1, main.getLastColumn()).getDisplayValues()[0];
  let col = top.indexOf(HEADERS[0]) + 1;
  if (!col) col = main.getLastColumn() + 1;
  const extra = col + HEADERS.length - 1 - main.getMaxColumns();
  if (extra > 0) main.insertColumnsAfter(main.getMaxColumns(), extra);
  main.getRange(1, col, 1, HEADERS.length).setValues([HEADERS])
    .setBackground('#b45f06').setFontColor('#ffffff').setFontWeight('bold');
  if (main.getLastRow() > 1) {
    main.getRange(2, col, main.getLastRow() - 1, HEADERS.length).clearContent().setBackground(null);
  }

  const issues = ss.getSheetByName(CFG.ISSUES) || ss.insertSheet(CFG.ISSUES);
  issues.clear();
  issues.appendRow(['Project', 'SEO Team Lead', 'Issue', 'URL', 'Found in Sitemap', 'Details']);
  issues.getRange('A1:F1').setFontWeight('bold');
  issues.setFrozenRows(1);
  ss.setActiveSheet(main);

  PropertiesService.getDocumentProperties()
    .setProperties({ sheetId: String(main.getSheetId()), col: String(col), row: '2' });
  runCheck();
}

/** Does the work, and resumes by itself until every row is done. */
function runCheck() {
  const lock = LockService.getDocumentLock();
  if (!lock.tryLock(1000)) return;

  const started = Date.now();
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const props = PropertiesService.getDocumentProperties();
  const main = ss.getSheets().find(s => String(s.getSheetId()) === props.getProperty('sheetId'));
  if (!main) { lock.releaseLock(); return; }

  scheduleResume_(7); // safety net in case Google cuts this run off
  const col = Number(props.getProperty('col'));
  const queue = ss.getSheetByName(CFG.QUEUE) || ss.insertSheet(CFG.QUEUE).hideSheet();
  let row = Number(props.getProperty('row'));

  while (row <= main.getLastRow() && Date.now() - started < CFG.MAX_RUN_MS) {
    const [project, site, lead] = main.getRange(row, 1, 1, 3).getDisplayValues()[0];
    let job = JSON.parse(props.getProperty('job') || 'null');

    if (site.trim() && !job) {
      const tries = Number(props.getProperty('tries') || 0) + 1;
      props.setProperty('tries', String(tries));
      main.getRange(row, col + 5).setValue('Reading sitemap...');
      SpreadsheetApp.flush();
      try {
        if (tries > 3) throw new Error('Sitemap too large or too slow');
        job = buildJob_(site.trim(), project, lead, ss, queue);
        props.setProperty('job', JSON.stringify(job));
      } catch (e) {
        main.getRange(row, col + 5, 1, 2).setValues([['Failed: ' + e.message, new Date()]]);
        main.getRange(row, col + 5).setBackground(CFG.RED);
      }
    }

    if (job) {
      while (job.done < job.unique && Date.now() - started < CFG.MAX_RUN_MS) {
        const size = Math.min(CFG.BATCH, job.unique - job.done);
        const batch = queue.getRange(job.done + 1, 1, size, 2).getValues();
        const codes = getStatuses_(batch.map(r => r[0]));
        const found = [];
        codes.forEach((code, i) => {
          if (code === 200) return;
          const is404 = code === 404 || code === 410;
          if (is404) job.n404++; else job.other++;
          found.push([project, lead, is404 ? '404 Page' : 'Other Error',
                      batch[i][0], batch[i][1], code ? 'HTTP ' + code : 'No response']);
        });
        addIssues_(ss, found);
        job.done += size;
        props.setProperty('job', JSON.stringify(job));
        main.getRange(row, col + 5).setValue(`Checking ${job.done}/${job.unique}`);
        SpreadsheetApp.flush();
      }
      if (job.done < job.unique) break; // out of time, continue next run

      const clean = !job.n404 && !job.dup && !job.other && !job.failed;
      const status = clean ? 'OK' : job.failed ? 'Some sitemaps unreadable' : 'Issues found';
      main.getRange(row, col, 1, HEADERS.length).setValues([[
        job.sitemap, job.total, job.n404, job.dup, job.other, status, new Date()
      ]]);
      const colour = ok => ok ? CFG.GREEN : CFG.RED;
      main.getRange(row, col + 2, 1, 4).setBackgrounds([[
        colour(!job.n404), colour(!job.dup), colour(!job.other), colour(status === 'OK')
      ]]);
    }

    row++;
    props.setProperty('row', String(row));
    props.deleteProperty('job');
    props.deleteProperty('tries');
  }

  if (row > main.getLastRow()) {
    deleteTriggers_();
    ss.deleteSheet(queue);
    ss.toast('Sitemap check complete');
  } else {
    scheduleResume_(1);
  }
  lock.releaseLock();
}

function stopCheck() {
  deleteTriggers_();
  const props = PropertiesService.getDocumentProperties();
  ['row', 'job', 'tries'].forEach(k => props.deleteProperty(k));
}

/** Reads all sitemaps, logs duplicates and queues the unique URLs. */
function buildJob_(site, project, lead, ss, queue) {
  if (!/^https?:\/\//i.test(site)) site = 'https://' + site;
  const pending = findSitemaps_(site);
  if (!pending.length) throw new Error('No sitemap found');

  const main = pending[0];
  const seen = new Set();
  const urls = new Map();
  const broken = [];
  let total = 0;

  while (pending.length && seen.size < CFG.MAX_SITEMAPS) {
    const sm = pending.shift();
    if (seen.has(sm)) continue;
    seen.add(sm);

    const xml = readSitemap_(sm);
    if (!xml) {
      broken.push([project, lead, 'Sitemap Error', sm, main, 'Could not read sitemap']);
      continue;
    }
    const locs = (xml.match(/<loc>[\s\S]*?<\/loc>/gi) || []).map(t =>
      t.replace(/<\/?loc>|<!\[CDATA\[|\]\]>/gi, '').replace(/&amp;/g, '&').trim()
    ).filter(u => u && !/\.kml(\?|#|$)/i.test(u)); // skip .kml files

    if (/<sitemapindex/i.test(xml)) {
      pending.push(...locs);
      continue;
    }
    locs.forEach(u => {
      total++;
      const key = normalise_(u);
      if (!urls.has(key)) urls.set(key, { url: u, maps: new Map() });
      const maps = urls.get(key).maps; // sitemap -> times listed in it
      maps.set(sm, (maps.get(sm) || 0) + 1);
    });
  }

  if (!total) throw new Error('No URLs found in sitemap');

  const list = [...urls.values()];
  // Duplicate = listed 2+ times inside the SAME sitemap file
  const dups = [];
  list.forEach(i => i.maps.forEach((count, sm) => {
    if (count > 1) {
      dups.push([project, lead, 'Duplicate URL', i.url, sm, `Listed ${count} times`]);
    }
  }));
  addIssues_(ss, broken.concat(dups));

  queue.clear();
  if (queue.getMaxRows() < list.length) {
    queue.insertRowsAfter(queue.getMaxRows(), list.length - queue.getMaxRows());
  }
  queue.getRange(1, 1, list.length, 2)
    .setValues(list.map(i => [i.url, [...i.maps.keys()].join('\n')]));

  return { sitemap: main, total: total, unique: list.length, done: 0,
           dup: dups.length, n404: 0, other: 0, failed: broken.length };
}

/** Looks in robots.txt first, then the usual sitemap locations. */
function findSitemaps_(site) {
  if (/\.xml(\.gz)?$/i.test(site)) return [site];
  const origin = site.match(/^https?:\/\/[^\/?#]+/i)[0];

  const robots = fetch_(origin + '/robots.txt');
  if (robots && robots.getResponseCode() === 200) {
    const listed = (robots.getContentText().match(/^\s*sitemap:\s*\S+/gim) || [])
      .map(line => line.replace(/^\s*sitemap:\s*/i, ''))
      .filter(u => readSitemap_(u));
    if (listed.length) return listed;
  }
  const guess = ['/sitemap.xml', '/sitemap_index.xml', '/wp-sitemap.xml']
    .map(p => origin + p).find(u => readSitemap_(u));
  return guess ? [guess] : [];
}

function readSitemap_(url) {
  const res = fetch_(url);
  if (!res || res.getResponseCode() !== 200) return null;
  let text = res.getContentText();
  if (/\.gz$/i.test(url) && !/<(urlset|sitemapindex)/i.test(text)) {
    try {
      text = Utilities.ungzip(res.getBlob().setContentType('application/x-gzip')).getDataAsString();
    } catch (e) { return null; }
  }
  return /<(urlset|sitemapindex)/i.test(text) ? text : null;
}

function fetch_(url) {
  try {
    return UrlFetchApp.fetch(url, { muteHttpExceptions: true });
  } catch (e) {
    return null;
  }
}

/** Returns one HTTP status code per URL (0 = no response). */
function getStatuses_(urls) {
  try {
    return UrlFetchApp.fetchAll(urls.map(u => ({ url: u, muteHttpExceptions: true })))
      .map(r => r.getResponseCode());
  } catch (e) {
    // One bad URL fails the whole batch, so check them one by one
    return urls.map(u => {
      const r = fetch_(u);
      return r ? r.getResponseCode() : 0;
    });
  }
}

function normalise_(url) {
  let u = url.split('#')[0]
    .replace(/^https?:\/\/[^\/?]+/i, host => host.toLowerCase());
  if (CFG.IGNORE_TRAILING_SLASH) u = u.replace(/\/+(?=\?|$)/, '');
  return u;
}

function addIssues_(ss, rows) {
  if (!rows.length) return;
  const sheet = ss.getSheetByName(CFG.ISSUES);
  sheet.insertRowsAfter(sheet.getLastRow(), rows.length);
  sheet.getRange(sheet.getLastRow() + 1, 1, rows.length, 6).setValues(rows).setBackground(null);
  sheet.getRange(sheet.getLastRow() - rows.length + 1, 3, rows.length, 1)
    .setBackground(CFG.RED);
}

function scheduleResume_(minutes) {
  deleteTriggers_();
  ScriptApp.newTrigger('runCheck').timeBased().after(minutes * 60 * 1000).create();
}

function deleteTriggers_() {
  ScriptApp.getProjectTriggers()
    .filter(t => t.getHandlerFunction() === 'runCheck')
    .forEach(t => ScriptApp.deleteTrigger(t));
}
