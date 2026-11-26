// Run on a Naukri search results page (Claude in Chrome javascript_tool).
// Set NAME first, e.g.  const NAME = 'search_remote_1';
// Saves the rows to the local receiver (`python naukri/naukri.py serve`, 127.0.0.1 only)
// and returns only a short summary. Read-only on the page; clicks nothing.
await new Promise(r => setTimeout(r, 3000));
await (async () => {
  const q = (e, s) => e.querySelector(s)?.innerText?.trim() || '';
  const rows = [...document.querySelectorAll('.srp-jobtuple-wrapper')].map(c => ({
    id: c.dataset.jobId || '',
    title: q(c, 'a.title'),
    url: (c.querySelector('a.title')?.href || '').split('?')[0],
    company: q(c, '.comp-name'),
    exp: q(c, '.expwdth'),
    salary: q(c, '.sal-wrap'),
    location: q(c, '.locWdth'),
    posted: q(c, '.job-post-day'),
    snippet: q(c, '.job-desc'),
    skills: [...c.querySelectorAll('.tags-gt li')].map(l => l.innerText.trim())
  }));
  const p = new URLSearchParams(location.search);
  const data = { wfhType: p.get('wfhType'), k: p.get('k'), total: q(document, '[class*="count-string"]'), rows };
  const r = await fetch(`http://127.0.0.1:8765/save?name=${NAME}.json`, { method: 'POST', body: JSON.stringify(data) });
  return `${NAME}: ${rows.length} rows (${data.total}) -> receiver ${r.status}`;
})()
