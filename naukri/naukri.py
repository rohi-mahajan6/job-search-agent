#!/usr/bin/env python3
"""Naukri.com workflow helper (local only; no network access).

Browser work (search pages, detail pages, applying) happens in the user's
logged-in Chrome via Claude in Chrome, using extract_search.js / extract_detail.js.
This script handles everything after extraction:

  urls                         print the search URLs for this run (priority order)
  ingest-search [RUN_DIR]      merge search_*.json -> dedupe vs tracker -> prescreen -> ranking.md
  ingest-detail FILE.json      integrity gate -> save posting to jobs/discovered -> tracker DISCOVERED
  shortlist NAUKRI_ID          create jobs/shortlisted/<slug>/ from the saved posting + template
  status NAUKRI_ID STATUS [--note TEXT] [--user-confirmed]
  rank [RUN_DIR]               reprint the ranking

Prescreen scores are keyword heuristics to decide what to analyse first. They are
NOT the final Match_Score; that comes from the full analysis (templates/).
"""
import argparse, csv, datetime as dt, json, re, subprocess, sys
from pathlib import Path
from urllib.parse import quote, urlparse, parse_qs

ROOT = Path(__file__).resolve().parent.parent
HERE = ROOT / "naukri"
RUNS = HERE / "runs"
TRACKER = ROOT / "applications" / "tracker.csv"
SKILLS = ROOT / "profile" / "skills-matrix.md"
GUARD = ROOT.parent / "ai-job-search" / "tools" / "posting_guard.py"  # sibling clone of ai-job-search
TODAY = dt.date.today().isoformat()
CFG = json.loads((HERE / "config.json").read_text(encoding="utf-8"))

CLAUDE_STATUSES = {"DISCOVERED", "SHORTLISTED", "REVIEWING", "READY_FOR_REVIEW"}
USER_STATUSES = {"APPROVED", "APPLIED", "INTERVIEW", "REJECTED", "OFFER", "WITHDRAWN", "SKIPPED"}
LEVEL_W = {"strong": 1.0, "hands-on": 0.85, "experienced": 0.85, "intermediate": 0.7, "basic": 0.4}
FIELDS = "Date,Company,Role,Location,Job_URL,Match_Score,Status,Resume_Version,Next_Action,Follow_Up_Date,Notes".split(",")


# ---------- profile ----------
def skill_levels():
    """Read verified skill levels from profile/skills-matrix.md (read-only)."""
    levels, in_dnc = {}, False
    for line in SKILLS.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            in_dnc = "do not claim" in line.lower()
        if in_dnc or not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) < 2 or cells[0] in ("Skill", "Domain", "Tool", "Level") or set(cells[0]) <= set("-: "):
            continue
        lv = cells[1].lower().replace("*", "")
        for key, w in LEVEL_W.items():
            if lv.startswith(key):
                levels[cells[0]] = (re.split(r"[(,:]", cells[1].replace("*", ""))[0].strip(), w)
                break
    missing = [k for k in CFG["skill_aliases"] if k not in levels]
    if missing:
        sys.exit(f"config.json skill_aliases not found in skills-matrix.md: {missing}")
    return levels


def has(text, term):
    return re.search(r"(?<![a-z0-9])" + re.escape(term) + r"(?![a-z0-9])", text) is not None


# ---------- scoring ----------
def parse_exp(s):
    m = re.search(r"(\d+)\s*-\s*(\d+)", s or "")
    return (int(m.group(1)), int(m.group(2))) if m else None


def parse_salary_max(s):
    if not s or "not disclosed" in s.lower():
        return None
    nums = [float(n.replace(",", "")) for n in re.findall(r"\d+(?:\.\d+)?", s)]
    return max(nums) if nums and "lac" in s.lower() else None


def mode_of(job, search_wfh=None):
    loc = (job.get("location") or "").lower()
    if "remote" in loc:
        return "Remote", 1
    city_modes = [m for m in CFG["modes"] if m.get("location")]
    for city in dict.fromkeys(m["location"].lower() for m in city_modes):
        if city.replace("-", " ") in loc.replace("-", " "):
            wfh = 3 if "hybrid" in loc or search_wfh == "3" else 0
            m = next((m for m in city_modes if m["location"].lower() == city and m["wfhType"] == wfh), None)
            if m:
                return m["name"], m["priority"]
    if search_wfh == "2" and not loc:
        return "Remote", 1
    return "Other", 9


def prescreen(job, levels):
    text = " ".join([job.get("title", ""), job.get("snippet", ""), " ".join(job.get("skills", [])),
                     " ".join(job.get("keyskills", [])), job.get("description", "")]).lower()
    matched = {}
    for skill, aliases in CFG["skill_aliases"].items():
        if any(has(text, a) for a in aliases):
            matched[skill] = levels[skill]
    if any(has(text, a) for a in CFG["api_testing_aliases"]):
        matched.setdefault("Postman", levels["Postman"])  # API testing -> verified via Postman (Hands-on)
    gaps = [g for g, al in CFG["gap_terms"].items() if any(has(text, a) for a in al)]
    n = len(matched) + len(gaps)
    # Smoothed toward 50 so a listing with only 1-2 tags can't look like a perfect match.
    tech = (100 * sum(w for _, w in matched.values()) + 50 * 2) / (n + 2)

    exp, er = 50, parse_exp(job.get("exp"))
    yrs = CFG["experience_years"]
    if er:
        lo, hi = er
        exp = 100 if lo <= yrs <= hi + 1 else 70 if lo <= yrs + 2 and lo > yrs else 30 if lo > yrs else 70 if hi >= 4 else 40

    t = job.get("title", "").lower()
    testing = re.search(r"qa|test|sdet|quality|playwright|selenium|in test", t)
    off = [o for o in CFG["off_target_title_terms"] if has(t, o)]
    if off or not testing:
        career = 20
    elif re.search(r"manual", t) and not re.search(r"automation", t):
        career = 35
    elif re.search(r"automation|sdet|playwright|in test|selenium", t):
        career = 100
    elif re.search(r"lead", t) and re.search(r"qa|test|quality", t):
        career = 75
    elif re.search(r"qa|test|quality", t):
        career = 70
    else:
        career = 20
    behavioral = 60  # cannot be judged from a listing; neutral placeholder

    score = round(0.30 * tech + 0.25 * exp + 0.15 * behavioral + 0.30 * career)
    cat = "Strong" if score >= 75 else "Good" if score >= 60 else "Stretch"
    mode, prio = mode_of(job, job.get("_wfh"))
    smax = parse_salary_max(job.get("salary"))
    if smax is None:
        sal_flag = "not disclosed"
    elif smax < CFG["significantly_low_lpa"]:
        sal_flag = f"⚠ max {smax:g} LPA - significantly below expected {CFG['expected_ctc_lpa']}"
    elif smax < CFG["expected_ctc_lpa"]:
        sal_flag = f"max {smax:g} LPA - below expected (review)"
    else:
        sal_flag = f"max {smax:g} LPA"
    return {"prescreen": score, "category": cat, "mode": mode, "mode_priority": prio,
            "location_pass": prio < 9, "tech": round(tech), "exp_score": exp, "career": career,
            "matched": [f"{k} ({v[0]})" for k, v in matched.items()], "gaps": gaps + [f"off-target: {o}" for o in off],
            "salary_flag": sal_flag}


# ---------- tracker ----------
def read_tracker():
    with TRACKER.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def write_tracker(rows):
    with TRACKER.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)


def norm(s):
    return re.sub(r"[^a-z0-9 ]", " ", (s or "").lower()).split()


def tracker_match(job, rows):
    jid = job.get("id")
    for r in rows:
        if jid and jid in r["Job_URL"]:
            return f"in tracker ({r['Status']})"
    c, t = set(norm(job.get("company"))) - {"pvt", "ltd", "limited", "private", "technologies", "india"}, set(norm(job.get("title")))
    for r in rows:
        rc, rt = set(norm(r["Company"])), set(norm(r["Role"]))
        if c and c & rc and t and len(t & rt) / max(len(t), 1) >= 0.6:
            return f"possible duplicate of {r['Company']} / {r['Role']} ({r['Status']})"
    return ""


def slug(s, n=50):
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", (s or "").lower())).strip("-")[:n].strip("-")


# ---------- commands ----------
def cmd_urls(_):
    out = []
    for m in sorted(CFG["modes"], key=lambda m: m["priority"]):
        for q in CFG["queries"]:
            base = slug(q.replace(",", " "), 80) + "-jobs" + (f"-in-{m['location']}" if m["location"] else "")
            params = f"k={quote(q)}" + (f"&l={m['location']}" if m["location"] else "")
            params += f"&experience={CFG['experience_years']}&wfhType={m['wfhType']}&jobAge={CFG['job_age_days']}"
            for p in range(1, CFG["pages_per_query"] + 1):
                page = f"-{p}" if p > 1 else ""
                out.append({"mode": m["name"], "query": q, "url": f"https://www.naukri.com/{base}{page}?{params}"})
    print(json.dumps(out, indent=1))


def run_dir(arg):
    d = Path(arg) if arg else RUNS / TODAY
    d.mkdir(parents=True, exist_ok=True)
    return d


def cmd_ingest_search(a):
    d, levels, rows = run_dir(a.run_dir), skill_levels(), read_tracker()
    jobs = {}
    for f in sorted(d.glob("search_*.json")):
        data = json.loads(f.read_text(encoding="utf-8"))
        wfh = data.get("wfhType") or (parse_qs(urlparse(data.get("url", "")).query).get("wfhType") or [None])[0]
        for j in data["rows"]:
            j["_wfh"] = wfh
            key = j.get("id") or j.get("url")
            if key not in jobs:
                jobs[key] = j
    cands = []
    for j in jobs.values():
        j.update(prescreen(j, levels))
        j["tracker"] = tracker_match(j, rows)
        cands.append(j)
    order = {"Strong": 0, "Good": 1, "Stretch": 2}
    cands.sort(key=lambda j: (not j["location_pass"], bool(j["tracker"]), order[j["category"]], j["mode_priority"], -j["prescreen"]))
    (d / "candidates.json").write_text(json.dumps(cands, indent=1, ensure_ascii=False), encoding="utf-8")
    write_ranking(d, cands)


def write_ranking(d, cands):
    L = [f"# Naukri prescreen ranking - {d.name}", "",
         "Prescreen = keyword heuristic (Tech 30 / Exp 25 / Behavioral 15 fixed at 60 / Career 30). "
         "Not a final Match_Score. Location is pass/fail.", "",
         "| # | Prescreen | Mode | Company | Role | Exp | Salary | Posted | Gaps | Tracker | Naukri ID |",
         "|---|---|---|---|---|---|---|---|---|---|---|"]
    for i, j in enumerate(cands, 1):
        loc = j["mode"] if j["location_pass"] else f"FAIL: {j.get('location', '')}"
        L.append(f"| {i} | {j['prescreen']} {j['category']} | {loc} | {j['company']} | [{j['title']}]({j['url']}) | "
                 f"{j.get('exp', '')} | {j['salary_flag']} | {j.get('posted', '')} | {', '.join(j['gaps']) or '-'} | "
                 f"{j['tracker'] or 'new'} | {j['id']} |")
    (d / "ranking.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    new = [j for j in cands if j["location_pass"] and not j["tracker"]]
    print(f"{len(cands)} unique jobs; {len(new)} new with location pass -> {d / 'ranking.md'}")
    for j in new[:25]:
        print(f"{j['prescreen']:>3} {j['category']:<7} {j['mode']:<11} {j['company'][:28]:<28} {j['title'][:55]:<55} {j['id']}")


def cmd_rank(a):
    d, rows = run_dir(a.run_dir), read_tracker()
    cands = json.loads((d / "candidates.json").read_text(encoding="utf-8"))
    for j in cands:
        j["tracker"] = tracker_match(j, rows)  # refresh: jobs may have been ingested since
    write_ranking(d, cands)


def run_guard(text):
    p = subprocess.run([sys.executable, "-I", str(GUARD), "--text"], input=text.encode("utf-8"),
                       capture_output=True, cwd=GUARD.parent.parent)
    out = p.stdout.decode("utf-8", "replace")
    verdict = out.splitlines()[0] if out else "posting_guard: failed to run"
    cleaned = out.split("--- text ---", 1)[1].lstrip("\n") if "--- text ---" in out else text
    findings = out.split("--- findings ---", 1)[1].split("--- text ---")[0].strip() if "--- findings ---" in out else ""
    return verdict, findings, cleaned


def cmd_ingest_detail(a):
    j = json.loads(Path(a.file).read_text(encoding="utf-8"))
    levels, rows = skill_levels(), read_tracker()
    verdict, findings, jd = run_guard(j["description"])
    j.update(prescreen(j, levels))
    name = f"{TODAY}_{slug(j['company'], 30)}_{slug(j['title'])}"
    path = ROOT / "jobs" / "discovered" / f"{name}.md"
    md = [f"# {j['company']} – {j['title']}", "",
          f"- **Source URL:** {j['url']}",
          f"- **Naukri ID:** {j['id']}",
          f"- **Retrieved:** {TODAY} via Naukri.com (logged-in Chrome, Claude in Chrome)",
          f"- **Integrity gate:** `{verdict}`",
          f"- **Location / mode:** {j.get('location', '')} → {j['mode']}{'' if j['location_pass'] else ' (LOCATION FAIL)'}",
          f"- **Experience:** {j.get('exp', '')}",
          f"- **Salary:** {j.get('salary') or 'Not disclosed'} ({j['salary_flag']})",
          f"- **Stats:** {j.get('stats', '').replace(chr(10), ' | ')}",
          f"- **Apply type:** {j['apply_type']}" + ("  ⚠ Naukri 'Apply' submits immediately on click" if j["apply_type"] == "naukri" else ""),
          f"- **Key skills (Naukri):** {', '.join(j.get('keyskills', []))}", "",
          "## Prescreen (heuristic, not final)", "",
          f"- **Prescreen:** {j['prescreen']} ({j['category']}) — Tech {j['tech']}, Exp {j['exp_score']}, Career {j['career']}, Behavioral 60 (not assessed)",
          f"- **Keyword hits verified in profile:** {', '.join(j['matched']) or '-'} (`profile/skills-matrix.md`)",
          f"- **Unverified / gap terms:** {', '.join(j['gaps']) or '-'}", "",
          "## Other details", "", j.get("other_details", ""), "",
          "## Posting (verbatim)", "", jd.strip(), ""]
    if findings and "⚠" in verdict:
        md[5:5] = ["", "> ⚠ posting_guard findings — review before using this posting:", "", "```", findings, "```"]
    path.write_text("\n".join(md), encoding="utf-8")
    dup = tracker_match(j, rows)
    if dup.startswith("in tracker"):
        print(f"saved {path.name}; tracker already has this job: {dup}")
    else:
        rows.append({"Date": TODAY, "Company": j["company"], "Role": j["title"],
                     "Location": f"{j.get('location', '')} ({j['mode']})", "Job_URL": j["url"], "Match_Score": "",
                     "Status": "DISCOVERED", "Resume_Version": "", "Next_Action": "Full analysis",
                     "Follow_Up_Date": "",
                     "Notes": f"Naukri; prescreen {j['prescreen']} {j['category']}; apply={j['apply_type']}; "
                              f"salary {j['salary_flag']}; gaps: {', '.join(j['gaps']) or 'none'}"
                              + (f"; {dup}" if dup else "")})
        write_tracker(rows)
        print(f"saved {path.name}; tracker row added (DISCOVERED)")
    print(verdict)
    if "⚠" in verdict:
        print(findings)


def find_row(rows, jid):
    hits = [r for r in rows if jid in r["Job_URL"]]
    if len(hits) != 1:
        sys.exit(f"{len(hits)} tracker rows match {jid}")
    return hits[0]


def cmd_shortlist(a):
    rows = read_tracker()
    r = find_row(rows, a.id)
    src = [p for p in (ROOT / "jobs" / "discovered").glob("*.md") if a.id in p.read_text(encoding="utf-8")]
    if not src:
        sys.exit("posting not saved yet; run ingest-detail first")
    name = src[0].stem
    d = ROOT / "jobs" / "shortlisted" / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "job-description.md").write_text(src[0].read_text(encoding="utf-8"), encoding="utf-8")
    for tpl, out in [("job-analysis-template.md", "analysis.md"), ("application-answers-template.md", "application-answers.md")]:
        if not (d / out).exists():
            (d / out).write_text((ROOT / "templates" / tpl).read_text(encoding="utf-8"), encoding="utf-8")
    r["Status"], r["Next_Action"] = "SHORTLISTED", "Complete analysis; tailor resume"
    write_tracker(rows)
    print(f"shortlisted -> {d}")


def cmd_status(a):
    s = a.status.upper()
    if s not in CLAUDE_STATUSES | USER_STATUSES:
        sys.exit(f"invalid status {s}")
    if s in USER_STATUSES and not a.user_confirmed:
        sys.exit(f"{s} may only be recorded from the user's explicit confirmation; re-run with --user-confirmed")
    rows = read_tracker()
    r = find_row(rows, a.id)
    r["Status"] = s
    if a.note:
        r["Notes"] = (r["Notes"] + "; " if r["Notes"] else "") + f"{TODAY}: {a.note}"
    write_tracker(rows)
    print(f"{r['Company']} / {r['Role']} -> {s}")


def cmd_serve(a):
    """Local-only receiver (127.0.0.1) so the in-page extractors can save JSON straight to the run folder."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    d = run_dir(a.run_dir)

    class H(BaseHTTPRequestHandler):
        def cors(self):
            origin = self.headers.get("Origin", "")
            if origin == "https://www.naukri.com":
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Access-Control-Allow-Headers", "Content-Type")
                self.send_header("Access-Control-Allow-Private-Network", "true")

        def do_OPTIONS(self):
            self.send_response(204); self.cors(); self.end_headers()

        def do_POST(self):
            name = parse_qs(urlparse(self.path).query).get("name", [""])[0]
            if self.headers.get("Origin") != "https://www.naukri.com" or not re.fullmatch(r"(search|detail)_[a-z0-9_-]{1,80}\.json", name):
                self.send_response(403); self.end_headers(); return
            body = self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 5_000_000))
            json.loads(body)  # must be valid JSON
            (d / name).write_bytes(body)
            self.send_response(200); self.cors(); self.end_headers(); self.wfile.write(b"ok")
            print(f"saved {d / name} ({len(body)} bytes)", flush=True)

        def log_message(self, *args):
            pass

    print(f"receiver on http://127.0.0.1:{a.port} -> {d}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", a.port), H).serve_forever()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("urls").set_defaults(f=cmd_urls)
    p = sp.add_parser("serve"); p.add_argument("run_dir", nargs="?"); p.add_argument("--port", type=int, default=8765)
    p.set_defaults(f=cmd_serve)
    p = sp.add_parser("ingest-search"); p.add_argument("run_dir", nargs="?"); p.set_defaults(f=cmd_ingest_search)
    p = sp.add_parser("rank"); p.add_argument("run_dir", nargs="?"); p.set_defaults(f=cmd_rank)
    p = sp.add_parser("ingest-detail"); p.add_argument("file"); p.set_defaults(f=cmd_ingest_detail)
    p = sp.add_parser("shortlist"); p.add_argument("id"); p.set_defaults(f=cmd_shortlist)
    p = sp.add_parser("status"); p.add_argument("id"); p.add_argument("status")
    p.add_argument("--note"); p.add_argument("--user-confirmed", action="store_true"); p.set_defaults(f=cmd_status)
    a = ap.parse_args()
    a.f(a)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
