# Job Search Agent

A local, rule-driven job search assistant for QA / test automation roles. It runs inside **Claude Code**: the agent follows the rules in `CLAUDE.md` (see [`CLAUDE.md.example`](CLAUDE.md.example)), while small Python and JavaScript tools handle scraping, scoring, tracking, and resume generation.

The core principle is **truthfulness**. Every resume line and application answer must trace back to a verified profile. Gaps are flagged, never filled in, and nothing is submitted without the user's approval.

---

## Project Overview

The agent covers the full job search loop:

1. **Discover** job postings (Naukri.com, LinkedIn, and others).
2. **Prescreen and rank** them against a verified skills profile.
3. **Analyze** promising jobs with a structured template and weighted scoring.
4. **Tailor** a resume and draft application answers using only verified facts.
5. **Track** every job and its status in one CSV file.

All personal data (profile, resumes, applications) stays on your machine.

---

## Features

- **Verified profile as the single source of truth.** `profile/` holds the skills matrix and master profile. The tools read skill levels from it at runtime and refuse to run if the config refers to a skill that is not in the profile.
- **Truthfulness rules.** `CLAUDE.md` forbids inventing or inflating skills, metrics, or titles. Unsupported requirements are marked `⚠️ NEEDS REVIEW:` and listed in a *Gaps & Questions* section.
- **Naukri.com workflow** (`naukri/naukri.py`):
  - `urls`: builds the search URLs from a query × work-mode matrix (for example Remote → City Hybrid → City Office).
  - `serve`: a local receiver on `127.0.0.1:8765` that accepts JSON only from `https://www.naukri.com` and only with `search_*.json` / `detail_*.json` file names.
  - `ingest-search`: merges search results, removes duplicates (by Naukri ID and fuzzy company + title match against the tracker), prescreens, and writes `ranking.md`.
  - `ingest-detail`: runs the posting through an integrity check, saves the posting word for word to `jobs/discovered/`, and adds a `DISCOVERED` row to the tracker.
  - `shortlist`: creates a job folder with the posting and analysis/answer templates.
  - `status`: updates the tracker. User-only statuses (`APPROVED`, `APPLIED`, `SKIPPED`, …) are refused without `--user-confirmed`.
- **In-browser extractors** (`naukri/extract_search.js`, `naukri/extract_detail.js`): read-only scripts that run on Naukri pages in your logged-in Chrome, extract job data, and POST it to the local receiver. They never click anything. The detail extractor also detects the apply type (Naukri one-click, company site, or already applied).
- **Keyword prescreen scoring**: Technical 30% / Experience 25% / Behavioral 15% / Career alignment 30%, with Strong (75+), Good (60–74), and Stretch (below 60) categories. Location is pass/fail. Also flags salary below the expected range, unverified "gap" skills, and off-target roles (SAP, Salesforce, DevOps, etc.).
- **Application tracker**: `applications/tracker.csv` with fixed columns and 11 allowed statuses, from `DISCOVERED` to `OFFER` / `SKIPPED`.
- **Resume generator** (`scripts/md_to_resume.py`): converts a Markdown resume into an ATS-friendly **DOCX** and **PDF**.
- **Templates** for job analysis, application answers, and cover letters (`templates/`).

---

## Tech Stack

| Area | Tools |
|---|---|
| Agent runtime | [Claude Code](https://claude.com/claude-code) with `CLAUDE.md` rules; Claude in Chrome for browser work |
| Language | Python 3 (standard library: `argparse`, `csv`, `json`, `http.server`, `subprocess`) |
| Document generation | `python-docx` (DOCX), `reportlab` (PDF) |
| Browser extraction | Plain JavaScript run on the page |
| Data storage | Markdown, CSV, and JSON files (no database) |

---

## Architecture

```mermaid
flowchart LR
    A[Chrome<br/>logged-in Naukri] -- extract_search.js<br/>extract_detail.js --> B[naukri.py serve<br/>127.0.0.1:8765]
    B --> C[naukri/runs/DATE/*.json]
    C -- ingest-search --> D[ranking.md<br/>candidates.json]
    C -- ingest-detail --> E[posting_guard.py<br/>integrity check]
    E --> F[jobs/discovered/*.md]
    F -- shortlist --> G[jobs/shortlisted/JOB/]
    P[(profile/<br/>skills-matrix.md)] -. skill levels .-> D
    P -. verified facts .-> H[resume/tailored/*.md]
    H -- md_to_resume.py --> I[DOCX + PDF]
    D & F & G --> T[(applications/tracker.csv)]
```

### Folder structure

```
job-search-agent/
├── CLAUDE.md.example         # Agent rules template → copy to CLAUDE.md
├── requirements.txt
├── profile/                  # Verified source of truth (not committed)
│   ├── master-profile.md
│   ├── skills-matrix.md
│   ├── preferences.md
│   └── CHANGELOG.md
├── resume/
│   ├── source/               # Original resume files (not committed)
│   └── tailored/             # Job-specific resumes (not committed)
├── jobs/
│   ├── discovered/           # Saved postings (not committed)
│   └── shortlisted/          # One folder per shortlisted job (not committed)
├── applications/
│   └── tracker.csv           # All jobs and their status (not committed)
├── naukri/
│   ├── naukri.py             # Naukri workflow CLI
│   ├── config.json.example   # Search queries, modes, skill aliases → copy to config.json
│   ├── extract_search.js     # Search page extractor
│   ├── extract_detail.js     # Job detail page extractor
│   ├── RUNBOOK.md.example    # Step-by-step Naukri run → copy to RUNBOOK.md
│   └── runs/                 # Per-day search data (not committed)
├── scripts/
│   └── md_to_resume.py       # Markdown → DOCX + PDF
└── templates/
    ├── job-analysis-template.md
    ├── cover-letter-template.md
    └── application-answers-template.md.example   # → copy without .example
```

### Tracker statuses

| Status | Meaning | Who sets it |
|---|---|---|
| `DISCOVERED` | Job found, not evaluated | Agent |
| `SHORTLISTED` | Analyzed, worth pursuing | Agent |
| `REVIEWING` | Resume and answers being drafted | Agent |
| `READY_FOR_REVIEW` | Drafts ready for the user to check | Agent |
| `APPROVED` | User explicitly approved this application | User only |
| `APPLIED` | Application actually submitted | User confirmation only |
| `INTERVIEW` / `REJECTED` / `OFFER` | Employer outcome | From user information |
| `WITHDRAWN` | User withdrew a submitted application | From user information |
| `SKIPPED` | User decided not to pursue before applying | After user decides |

---

## Setup and Run Locally

### Prerequisites

- Python 3 (developed with Python 3.15)
- Google Chrome (for the Naukri extractors)
- [Claude Code](https://claude.com/claude-code), if you want the agent-driven workflow

### Prerequisite / Related Project: ai-job-search

The posting integrity check uses `tools/posting_guard.py` from [ai-job-search](https://github.com/ai-job-search-dev/ai-job-search), an open-source project by other authors under the MIT license. **It is not part of this repository and was not written by me.** The agent rules in `CLAUDE.md` also use that project's LinkedIn and freehire search CLIs (these need [Bun](https://bun.sh)).

Clone it next to this project so `naukri/naukri.py` can find it:

```bash
cd ..
git clone https://github.com/ai-job-search-dev/ai-job-search.git
```

```
parent-folder/
├── ai-job-search/      # third-party, MIT
└── job-search-agent/   # this project
```

### 1. Install dependencies

```bash
pip install -r requirements.txt
```

This installs `python-docx` and `reportlab`. `naukri/naukri.py` itself uses only the Python standard library.

### 2. Copy the example files

Your personal config files are git-ignored. Create them from the examples and replace every placeholder (`[Your City]`, `your-city`, `0`, `[X years]`) with your own details:

```bash
cp CLAUDE.md.example CLAUDE.md
cp naukri/config.json.example naukri/config.json
cp naukri/RUNBOOK.md.example naukri/RUNBOOK.md
cp templates/application-answers-template.md.example templates/application-answers-template.md
```

### 3. Create your private data folders

These folders are git-ignored, so create them after cloning:

```bash
mkdir -p profile resume/source resume/tailored jobs/discovered jobs/shortlisted applications
echo "Date,Company,Role,Location,Job_URL,Match_Score,Status,Resume_Version,Next_Action,Follow_Up_Date,Notes" > applications/tracker.csv
```

Then add your verified profile to `profile/`. `skills-matrix.md` must contain Markdown tables in the form `| Skill | Verified level | Evidence / Notes |`, with levels such as *Strong*, *Hands-on*, *Intermediate*, or *Basic*. Every key in `skill_aliases` in `naukri/config.json` must match a skill row name in this file.

### 4. Configure the search

In `naukri/config.json`, set:

- `experience_years`: your years of experience.
- `modes`: set `location` to your city as Naukri spells it in URLs (for example `bangalore`).
- `queries`: your target roles and skills.
- `skill_aliases`: one key per skill row in your `profile/skills-matrix.md`.
- `expected_ctc_lpa` / `significantly_low_lpa`: your salary figures in LPA (`0` turns salary flags off).

### 5. Run a Naukri search

```bash
# Terminal 1: start the local receiver
python naukri/naukri.py serve

# Terminal 2: print the search URLs
python naukri/naukri.py urls
```

Open each URL in Chrome and run `naukri/extract_search.js` on the page (prepend `const NAME = 'search_remote_1';`). Then:

```bash
python naukri/naukri.py ingest-search                         # rank results → naukri/runs/<date>/ranking.md
python naukri/naukri.py ingest-detail naukri/runs/<date>/detail_<id>.json   # after running extract_detail.js on a job page
python naukri/naukri.py shortlist <naukri_id>
python naukri/naukri.py status <naukri_id> READY_FOR_REVIEW
python naukri/naukri.py status <naukri_id> APPROVED --user-confirmed --note "Approved by user"
```

See [`naukri/RUNBOOK.md`](naukri/RUNBOOK.md) for the full step-by-step flow.

### 6. Generate a resume

```bash
python scripts/md_to_resume.py resume/tailored/2026-01-01_company_role_resume.md
```

This writes a `.docx` and a `.pdf` next to the Markdown file.

---

## Safety Rules

- The agent never invents or upgrades skills, metrics, or job titles.
- Missing or partial matches are flagged with `⚠️ NEEDS REVIEW:` for the user.
- Applications, emails, and recruiter messages are not sent without explicit approval. Any exceptions (such as criteria-based Naukri one-click apply) are written down in `CLAUDE.md` with the date the user approved them.
- `profile/` is changed only with the user's approval, and every change is dated in `profile/CHANGELOG.md`.
- The local receiver listens on `127.0.0.1` only and accepts requests only from `https://www.naukri.com`.

---

## License

This project is licensed under the [MIT License](LICENSE).
