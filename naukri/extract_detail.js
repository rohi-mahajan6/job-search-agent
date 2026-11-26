// Run on a Naukri job detail page (job-listings-...). Read-only; clicks nothing.
// Saves to the local receiver as detail_<id>.json and returns a short summary.
// apply_type: "naukri"       = Naukri's own Apply button. CLICKING IT SUBMITS THE APPLICATION IMMEDIATELY.
//             "company_site" = redirects to an external ATS (fill there, stop before Submit).
//             "applied"      = already applied.   "unknown" = check manually.
await new Promise(r => setTimeout(r, 3000));
await (async () => {
  const t = s => document.querySelector(s)?.innerText?.trim() || '';
  const header = document.querySelector('[class*="job-header-container"]');
  const ht = s => header?.querySelector(s)?.innerText?.trim() || '';
  const btnText = [...document.querySelectorAll('button')].map(b => b.innerText.trim());
  let apply_type = 'unknown';
  const headerLines = (document.querySelector('[class*="job-header-container"]')?.innerText || '').split('\n').map(s => s.trim());
  if (btnText.some(b => /^applied$/i.test(b)) || headerLines.includes('Applied')) apply_type = 'applied';  // "Applied" renders as a span, not a button
  else if (document.querySelector('#company-site-button')) apply_type = 'company_site';
  else if (document.querySelector('#apply-button') || btnText.some(b => /^apply$/i.test(b))) apply_type = 'naukri';
  const jdEl = document.querySelector('[class*="job-desc-container"]');
  const keyskills = [...(jdEl?.querySelectorAll('[class*="key-skill"] a, [class*="key-skill"] span') || [])]
    .map(e => e.innerText.trim()).filter(Boolean);
  const data = {
    url: location.origin + location.pathname,
    id: (location.pathname.match(/-(\d{9,})$/) || [])[1] || '',
    title: ht('[class*="jd-header-title"]') || t('h1'),
    company: (ht('[class*="jd-header-comp-name"] a') || ht('[class*="jd-header-comp-name"]')).split('\n')[0],
    exp: ht('[class*="jhc__exp_"]'),
    salary: ht('[class*="jhc__salary"]'),
    // e.g. "Remote | Hiring office located in Hyderabad" or "Hybrid | [Your City], [Another City]"
    location: [ht('[class*="jhc__wfhmode_"]'), ht('[class*="jhc__loc_"]')].filter(Boolean).join(' | '),
    stats: t('[class*="jd-stats"]'),
    apply_type,
    keyskills: [...new Set(keyskills)],
    other_details: t('[class*="other-details"]'),
    description: jdEl?.innerText?.trim() || ''
  };
  let st;
  try {
    const r = await fetch(`http://127.0.0.1:8765/save?name=detail_${data.id}.json`,
      { method: 'POST', body: JSON.stringify(data), signal: AbortSignal.timeout(8000) });
    st = r.status;
  } catch (e) { st = 'ERR ' + e.name; }
  return `detail_${data.id}: ${data.company} | ${data.title} | ${data.location} | ${data.salary} | apply=${apply_type} | JD ${data.description.length} chars -> ${st}`;
})()
