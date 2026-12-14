# Opportunity Radar

A personal tracker for freelance, contract, part-time and internship opportunities from Reddit and GitHub. It collects posts, scores them against your CV profiles and sends qualifying matches to ntfy. The local dashboard shows opportunities, CVs, notification history and Gemini usage.

## What is here

- FastAPI backend and a simple command-line pipeline.
- SQLite storage with a versioned schema.
- Reddit OAuth plus GitHub REST and GraphQL collectors.
- Gemini classification, location checks and CV matching.
- Authenticated encryption for uploaded CVs and extracted profiles.
- Retryable ntfy notifications with duplicate protection.
- Responsive Next.js dashboard and an hourly GitHub Actions workflow.

## Run locally

1. Install Python 3.11 or newer and Node.js 20.9 or newer.
2. Create and activate a Python virtual environment (`py -m venv .venv` then `.\.venv\Scripts\Activate.ps1` in PowerShell; use `python -m venv .venv` then `source .venv/bin/activate` on macOS/Linux) and install with `python -m pip install -r backend/requirements.txt`.
3. Copy `.env.example` to `.env` and set a fresh `CV_ENCRYPTION_KEY` (see Security below).
4. Import your CV as described below, then run `python scripts/run_pipeline.py` from the project root.
5. Start the API in one terminal: `uvicorn app.main:app --app-dir backend --reload`.
6. In another terminal, run `cd frontend`, `npm install`, and `npm run dev`. Open `http://localhost:3000`.

Collectors skip themselves when credentials are missing. The local API has no login and is intended for localhost only; do not expose port 8000 to a network.

## Configuration and credentials

Set Reddit OAuth credentials from a Reddit app that has approved API access. In Actions, GitHub's built-in `GITHUB_TOKEN` is used for public search and the private state branch; no personal token is needed. Local public search works without a token but has a smaller rate limit. Create a Gemini API key in Google AI Studio and confirm your project can use the selected model on the free tier. The app uses the stateless Interactions API and does not configure billing or switch models. Check project limits and eligibility in AI Studio because they vary and can change. You can set the optional `GEMINI_MAX_CALLS_PER_DAY`, `GEMINI_MAX_CALLS_PER_MINUTE`, and `GEMINI_MAX_TOKENS_PER_MINUTE` values from the model limits shown for your project; the app will pace calls and pause when a request would exceed them. It also pauses and retries later if Gemini reports a quota error.

Create a private ntfy topic and set `NTFY_TOPIC`. If you protect the topic with an access token, set `NTFY_TOKEN`. Keep secrets out of the topic name.

## Add a CV safely

Run `python scripts/generate_key.py` once and save the key in a password manager. Put it in local `.env` as `CV_ENCRYPTION_KEY`, then run `python scripts/import_cv.py --name "Python CV" --file "C:\path\to\cv.pdf"`. The script extracts text locally, encrypts the original PDF and structured profile with authenticated encryption, and stores only ciphertext for those CV fields. To classify and match opportunities, the app sends the structured profile summary to Google's Gemini API. Do not configure a Gemini key if you do not want profile data sent to Google. Never upload the original PDF to the source branch.

The importer supports multiple named CVs. The dashboard also lets you add and remove profiles. Scanned image PDFs without selectable text need OCR before import.

## GitHub Actions

1. Create an empty **private** GitHub repository. From this folder, initialize and push the code (`git init -b main`, `git add .`, `git commit -m "Build Opportunity Radar"`, `git remote add origin <your-private-repo-url>`, then `git push -u origin main`).
2. Add repository Actions secrets: `CV_ENCRYPTION_KEY`, `REDDIT_CLIENT_ID`, `REDDIT_CLIENT_SECRET`, `GEMINI_API_KEY`, `NTFY_TOPIC`, and optionally `NTFY_TOKEN`. The workflow's `GITHUB_TOKEN` is provided by GitHub. Optional repository variables: `REDDIT_USER_AGENT`, `GEMINI_MODEL`, the three `GEMINI_MAX_*` quota values, `NTFY_BASE_URL`, and `MATCH_THRESHOLD`.
3. Import the CV locally, then run `python scripts/seed_state.py`. This pushes the SQLite database and encrypted CV files to a separate `tracker-state` branch. Each workflow run restores and updates that branch. Never place plaintext CVs on either branch.
4. Check the included GitHub Actions usage for your account plan before enabling the schedule. The scanner uses one short Ubuntu job per hour; included compute and storage vary by plan.

In Actions, select **Opportunity Scanner** and use **Run workflow** for a manual run. Scheduled runs use minute 17 each hour and can be delayed by GitHub. Workflow concurrency prevents overlapping runs from changing the same SQLite file. The state branch's Git history acts as a backup; check its size periodically and prune old history if needed.

## Classification rules

Freelance and contract roles are not geographically restricted. Internships must be physically located in Kerala, or fully remote, explicitly paid, and open to Kerala applicants. Match score is separate from AI confidence and legitimacy. Suspicious, spam and ineligible opportunities are not notified. Scores at or above `MATCH_THRESHOLD` are sent to ntfy; lower scores remain saved.

## Tests

From the project root, install test dependencies with `python -m pip install -r backend/requirements-dev.txt`, then run `python -m pytest`. Collector, Gemini and notification tests use mocked responses and do not call external APIs.
