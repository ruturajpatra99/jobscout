# Job Search Agent

A self-hosted job search agent. You describe your skills once in a YAML file;
every run fetches fresh listings from public job boards and ATS APIs, filters
out roles that don't fit, scores the rest against your skills, and writes a
ranked shortlist to Markdown, Excel and CSV.

No accounts, no subscriptions, no data leaving your machine (except the fetches
themselves). Everything runs locally on your schedule.

```
fetch  ->  filter  ->  score  ->  save  ->  export
JobSpy +    dedupe     0-100     SQLite    jobs_*.md / .xlsx / .csv
ATS APIs    age        match     history   + latest.* shortcuts
            experience
```

## What you get

- **Multi-source fetching** — LinkedIn, Indeed, Glassdoor, Naukri, ZipRecruiter
  via the `python-jobspy` package (no keys), plus Greenhouse and Lever company
  boards through their public APIs. Optional Adzuna / JSearch / SerpAPI if you
  have keys.
- **Fit filters** — drops senior-only titles, stale postings, jobs with no real
  apply link, and duplicates.
- **Skill scoring** — declare your own skill groups with your own weights; get a
  0–100 score per job with the matched and missing skills listed.
- **No repeats** — jobs are deduped against a local SQLite database, so each run
  surfaces things you haven't seen. Mark a job applied and it disappears from
  future exports for good.
- **Three formats** — a Markdown table you can read in any editor, a formatted
  Excel workbook with a score heat-map and clickable apply links, and a CSV for
  your own tooling.

## Requirements

- Python 3.11 or newer (11 is what this is tested against; 12 works)
- Windows, macOS or Linux
- ~5 minutes of setup

## Install

```powershell
git clone <this-repo-url> get_placed
cd get_placed
python -m venv .venv
.\.venv\Scripts\Activate.ps1        # Windows PowerShell
```

On macOS/Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
```

Then install the dependencies:

```powershell
pip install -r requirements.txt
```

## Configure

Two files, both ignored by git.

### 1. `config.yaml` — your search

```powershell
copy config.example.yaml config.yaml      # Windows
cp config.example.yaml config.yaml        # macOS/Linux
```

Open it and change four things. [config.example.yaml](config.example.yaml)
documents every key.

```yaml
experience_months: 12        # your experience, in months (12 = 1 year)
max_posting_age_days: 7      # ignore older postings

job_titles:
  search_terms:              # titles to search for
    - "Software Engineer"
    - "Backend Developer"

locations:
  - "Berlin"                 # whatever the job sites understand
  - "Remote"

skills:                      # your skills, in groups you name yourself
  core:
    skills: ["Python", "SQL", "Git"]
    weight: 3
  frameworks:
    skills: ["Django", "FastAPI"]
    weight: 2
```

Only `experience_months` and `max_posting_age_days` are required. Skill
category names are entirely free-form — the scorer follows whatever you declare,
and weights are relative (only their ratio matters). Matching is whole-word, so
`"R"` won't match inside `"reporting"`.

### 2. `.env` — API keys, if any

```powershell
copy .env.example .env
```

You can skip this entirely: JobSpy, Greenhouse and Lever need no keys. Fill in
`ADZUNA_*`, `JSEARCH_API_KEY` or `SERPAPI_KEY` only if you want those sources.
Never put keys in `config.yaml`.

### 3. `data/resume/` — Resume storage (Optional)

Place your resume file here to automatically extract skills and experience for matching:

```powershell
copy my_resume.pdf data/resume/
```

> **⚠️ SECURITY WARNING:** If you intend to push this repository to a public git hosting site (like GitHub), **do NOT** store your actual, sensitive resume files in this folder. This directory is intentionally included in `.gitignore` to prevent accidental commits of personal data. If you upload a file here, keep it strictly local to your machine.

**Resume Parsing:** Use `--resume PATH` to specify a resume file. The parser extracts skills that match your `config.yaml` skills list and reports them with higher weight. It also estimates your years of experience from the resume content. Currently supports plain text and PDF files.

```powershell
python -m src.run_pipeline --resume data/resume/my_resume.pdf
```

## Run

```powershell
python -m src.run_pipeline
```

First run takes a few minutes (it's scraping, not querying an API). You'll see
five steps in the log:

```
Step 1/5: Fetching jobs from sources...
Step 2/5: Applying filters...
Step 3/5: Scoring jobs against your skills...
Step 4/5: Saving to database...
Step 5/5: Exporting results...
```

Try these while getting set up:

```powershell
python -m src.run_pipeline --dry-run        # fetch + filter + score, no files written
python -m src.run_pipeline --log-level DEBUG
python -m src.run_pipeline --config my_other_search.yaml
python -m src.run_pipeline --log-file run.log
```

## Reading the output

Files land in `output/`. `latest.md` / `latest.xlsx` / `latest.csv` always point
at the newest run; timestamped copies are kept alongside.

| Column | Meaning |
|---|---|
| **Score** | 0–100. 70% weighted skill match, 30% experience fit. |
| **Matched Skills** | Which of your declared skills appeared in the posting. |
| **Missing Skills** | What you have listed that this job didn't mention — read this column to see what to add to your CV. |
| **Exp** | The range the posting states, if any. |
| **Apply** | Direct link to the application. |

The Excel file has the score column heat-mapped red→green, frozen headers and
auto-filters, so sorting a 200-row shortlist is one click.

**Every run exports your whole unapplied backlog, not just today's finds** —
jobs from a week ago you haven't marked applied are still there, still ranked.

## Tracking what you applied to

This is the part that keeps the tool useful over months.

```powershell
# After applying to a job, using its source + source_id from the CSV
python -m src.run_pipeline --mark-applied linkedin "4012345678"

# What have I already applied to?
python -m src.run_pipeline --list-applied
```

Marked jobs are excluded from every later export. Both subcommands read
`db_path` from `--config` (default `config.yaml`), so use the same config file
you run the pipeline with.

The history lives in `data/jobs.db`. Delete that file for a clean slate —
nothing else depends on it, but you will lose your applied list.

## Sources

| Source | Keys | How to enable | Notes |
|---|---|---|---|
| JobSpy (LinkedIn, Indeed, Glassdoor, Naukri, ZipRecruiter, …) | none | `sources.jobspy.sites` | Scrapes public search pages. Most sites block aggressively after a few hundred results — keep `results_wanted` modest. Indeed in particular fails often; don't rely on it alone. |
| Greenhouse | none | `sources.greenhouse.companies` | Company slugs from `jobs.greenhouse.io/<slug>` or `<company>.greenhouse.io`. Real postings, direct apply links. Very reliable. |
| Lever | none | `sources.lever.companies` | Slugs from `jobs.lever.co/<slug>`. Also reliable. |
| Adzuna | `.env` | `sources.adzuna.enabled: true` | Aggregator with a free API tier. |
| JSearch | `.env` | `sources.jsearch.enabled: true` | RapidAPI. |
| SerpAPI | `.env` | `sources.serpapi.enabled: true` | Google Jobs. |

Greenhouse and Lever are the highest signal-to-noise per request: you list the
companies you actually want to work for and get their real openings. If JobSpy
returns nothing, enable those instead of fighting the scrapers.

> Adzuna, JSearch and SerpAPI are configured here for forward compatibility —
> their fetchers are not implemented in this version. JobSpy, Greenhouse and
> Lever work today.

## How scoring works

For each job, the text searched is `title + description`.

1. Each skill group scores `(matched skills / your skills in that group) × 100`.
2. Groups are averaged by their `weight` → a weighted skill score.
3. Separately, the experience requirement is scored: inside the stated range
   `100`, within a year outside it `80`, further out it falls off; no stated
   requirement `70`; a senior title hit by your keyword list `10`.
4. Final score = `0.7 × skills + 0.3 × experience`, clamped to 0–100.

There's no ML and no LLM — it's transparent, and the same input always gives
the same ranking. If a score looks wrong, the reason is visible in the
Matched/Missing Skills columns.

## Tuning

**Too few results?** Widen `job_titles.search_terms`, add a location, raise
`max_posting_age_days` to 14, or bump `results_wanted`.

**Too much noise?** Your `locations` list matters more than anything else —
vague location strings pull in irrelevant matches. Shorter, more specific
`search_terms` help too.

**Getting rejected as under-qualified?** Lower `experience_months` slightly
below your real number; the filter is a soft fit score, but titles in
`excluded_seniority_keywords` are hard rejects.

**Too slow?** `results_wanted` is per term × per location × per site. 5 terms ×
2 locations × 3 sites × 50 = up to 1500 fetches. Trim the term list first.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `FileNotFoundError: config.yaml` | Copy `config.example.yaml` to `config.yaml` first. |
| `TypeError: __init__() got an unexpected keyword argument` | A key under `sources:` / `output:` / `logging:` is misspelled — those sections are validated strictly. |
| `No jobs fetched from any source` | Your network/VPN is blocking the scrapers, or all sites are down. Enable Greenhouse or Lever as a fallback. |
| `('Connection aborted.', RemoteDisconnected(...))` for Indeed | Indeed rate-limits hard. Remove it from `sites` or lower `results_wanted`. |
| LinkedIn returns junk / nothing | JobSpy's LinkedIn endpoint changes often. Update: `pip install -U python-jobspy`. |
| Empty exports but jobs were fetched | Everything was filtered out. Run with `--log-level DEBUG` and read the `rejected_*` counts in the summary. |
| `latest.xlsx` won't open | On Windows without Developer Mode, symlinks fall back to copies — this is normal and the file is valid. |
| Everything scores 0 | Your `skills:` categories are too niche for the postings you search, or `search_terms` don't overlap with them. |

## Tests

```powershell
pytest -q
```

Covers the date/experience parsers, filters, dedup, scoring and the SQLite
layer. No network access needed.

## Project layout

```
src/
  config.py             YAML -> typed Config dataclasses
  run_pipeline.py       the 5-step orchestrator + CLI
  sources/              fetchers; add one by subclassing BaseJobFetcher
  filters/              dedup, URL validity, posting age, experience
  scoring/              skill matching (word-boundary regex)
  storage/              SQLite schema, upsert, applied tracking
  exporters/            markdown / excel / csv
config.example.yaml     documented template — copy to config.yaml
.env.example            API key placeholders — copy to .env
tests/
```

Adding a source is one file: subclass `BaseJobFetcher`, decorate it with
`@FetcherRegistry.register("your_name")`, implement `fetch(search_params)`, and
add a section under `sources:`.

## Notes & limits

- Scraping public job pages can stop working without notice when a site changes
  its markup, and may violate a site's terms of use. Check them yourself; you're
  running this on your own machine and behalf.
- Results are never better than the search terms you give it. This is a filter
  and a ranker, not a recruiter.
- No scheduler is bundled. Run it when you want — Task Scheduler (Windows),
  cron (macOS/Linux), or just the command above.
