# AI Integration Builder (deliverable 3)

Point the builder at a vendor's official API docs and choose the datasets you need. Gemini writes a **structured connector specification** with documentation evidence. The builder validates it, renders a reviewed Python client from a fixed template, runs that client against a mock of the vendor API on synthetic data, and only then allows a read-only preview to be approved.

Three vendors work end to end. **Calendly**: users (organization memberships) and usage (scheduled events, org-wide, UTC time window). **Slack**: users (including deactivated accounts and bots) and public channels. **Notion**: workspace members and bots. Paste a link from `developer.calendly.com`, `docs.slack.dev` or `developers.notion.com`, or pick the vendor card on the first step.

- Calendly contract and evidence: [CONTRACT.md](CONTRACT.md)
- Design tokens and components: [docs/DESIGN.md](docs/DESIGN.md)

## Run it on your laptop

Needs Python 3.11 or newer. There is nothing to install.

```powershell
python -m app.setup            # one time: saves your Gemini key to .env (optional, see below)
python -m app.server --open    # opens http://127.0.0.1:8765
```
Windows shortcut: double-click [start.bat](start.bat).

Without a key the whole flow still works using the **hand-written example** or a **saved Gemini output**. Only the "Generate with Gemini" button needs a key.

### Connect Gemini (free)

1. Create a key at [Google AI Studio](https://aistudio.google.com/api-keys).
2. In AI Studio > Projects, check that **the key's own project** shows **Set up billing** under Billing Tier (no billing account attached). The app cannot check this for you.
3. Run `python -m app.setup`. It asks for the key with a hidden prompt (or reuses the one already in `.env`), asks you to confirm step 2, writes `.env` (git-ignored) and checks that the key can see the model. That check reads metadata and generates nothing.
4. Restart the app. The Generate step tells you exactly what is still missing if Gemini stays off.

The default model is `gemini-3.1-flash-lite`. To try another, add `GEMINI_MODEL=...` to `.env`. It must support structured output and `thinkingLevel`. A larger model may be more accurate, but may not have free quota; this app refuses live calls until you confirm the Free Tier for the key (D21). Every attempt is saved under `generations/` and the key is never written there.

## Using the app

1. **Documentation**: load the curated official pages (saved copy, or refreshed from the site).
2. **Data**: pick Users and/or Usage. The optional "Advanced: test the safeguards" panel hides documentation sections from Gemini, so you can watch the builder refuse a connector it can't back with evidence. Leave it alone for a real run.
3. **Generate**: one Gemini request. No automatic retries, no fallback model. Or replay a saved output, or use the example.
4. **Review**: every endpoint, field, permission and rule with clickable documentation evidence, plus the generated Python. If Gemini's output is blocked, **Fix with Gemini** sends the validator's exact findings back as one extra request (at most 2 per connector). The result is validated from scratch, and the page shows precisely what changed (usually only citations). A saved fix can be replayed without a request. The **Versions** panel lists every connector generated for this documentation and dataset selection (the last 10): compare any version with the current one (specification changes and a code diff), or restore one. A restored version comes back as a new version and must be tested again; creating a version cancels the previous approval, and changing the documentation or datasets clears the history.
5. **Test**: the actual generated code runs in an isolated process with the network off, against a mock API. Try the failure scenarios and the recovery fix.
6. **Approve**: allowed only if the latest test on this exact version and credential passed. The server enforces this (HTTP 409 otherwise).

The right-hand panel always shows the release checks and the safeguards in force. The sun/moon button in the top bar switches between light and dark mode (it follows your system at first and remembers your choice). Animations respect the system's reduce-motion setting.

## Deploy online

The app is a single Python process with no dependencies, so any host that runs a container works.

**Vercel:** configured (`api/index.py`, `vercel.json`); read [docs/DEPLOY_VERCEL.md](docs/DEPLOY_VERCEL.md) first, because serverless instances keep sessions only in memory. For an always-on host use Render or any container host.

**Render (blueprint included):**
1. Create an empty repository on GitHub (no README or .gitignore). This folder is already a git repository with every file staged and `.env` excluded.
2. From this folder: set your identity if git asks (`git config user.name "..."` and `git config user.email "..."`), then
   ```
   git commit -m "AI Integration Builder"
   git remote add origin https://github.com/<you>/<repo>.git
   git push -u origin main
   ```
3. Render > New > Blueprint > pick the repository. Render reads `render.yaml` and asks for two values: `GEMINI_API_KEY` (copy it from your local `.env`) and `GEMINI_FREE_TIER_CONFIRMED` (the last 4 characters of the key, entered only after you checked the key's project in AI Studio).
4. Render creates `APP_PASSWORD` itself. Find it under the service's Environment tab and share it with reviewers. The browser asks for it with any username.
5. Open the service URL. The first request after the free plan has been idle can take about a minute, and visitor sessions reset when it sleeps.

**Any container host:**
```
docker build -t integration-builder .
docker run -p 8765:8765 -e GEMINI_API_KEY=... -e GEMINI_FREE_TIER_CONFIRMED=... -e APP_PASSWORD=... integration-builder
```

| Variable | Purpose | Default |
|---|---|---|
| `GEMINI_API_KEY`, `GEMINI_FREE_TIER_CONFIRMED` | Live generation (see above) | unset |
| `GEMINI_MODEL` | Override the model | `gemini-3.1-flash-lite` |
| `AUTH0_DOMAIN`, `AUTH0_CLIENT_ID`, `AUTH0_CLIENT_SECRET`, `AUTH_SECRET`, `APP_BASE_URL` | Sign-in with Google or email through Auth0; approvals record who approved. Set all five or none ([docs/AUTH0.md](docs/AUTH0.md)) | off |
| `LIVE_GENERATIONS_PER_USER_PER_HOUR` | With Auth0: live model calls each person may start per hour; `0` = no per-person cap | `3` |
| `APP_PASSWORD` | Password for the whole app (HTTP Basic, any username), used only when Auth0 is off. `/healthz` stays open | none |
| `LIVE_GENERATIONS_PER_HOUR` | Server-wide cap on live Gemini calls; `0` = unlimited | `10` |
| `HOST`, `PORT` | Bind address and port (the Dockerfile sets `HOST=0.0.0.0`) | `127.0.0.1`, `8765` |
| `SESSION_TTL_MINUTES`, `MAX_SESSIONS` | Idle expiry and cap for visitor sessions | `120`, `200` |

Before you share a public URL:
- **Turn on Auth0 sign-in or set `APP_PASSWORD`.** Without either, anyone with the link can spend your model quota. The server prints a warning at start-up.
- Run **one instance**. Sessions are in memory, one per visitor cookie.
- Free hosts have ephemeral disks, so `generations/` and `runs/` reset on restart. To keep a replayable Gemini output in the deployment, do one live run locally and commit its `generations/<attempt>` folder.
- Use HTTPS (hosts provide it). The session cookie is marked `Secure` when the proxy reports HTTPS.

## Tests

```powershell
python -m unittest        # about 20 s, offline, no key needed
```
They cover the builder (source allowlist, evidence and policy validation, deterministic rendering, injection attempts), the generated client (pagination, retries, timeouts, odd JSON shapes, redaction), the approval gate, the Gemini adapter (request shape, 22 failure cases, replay), and the web layer (static files and path traversal, headers, per-visitor sessions, password, hosted-mode origin rules, quota, `.env` handling). `tests/test_vendors.py` runs every ready vendor through the same pipeline and every failure scenario. No test contacts Google, OpenRouter or a vendor.

Model evaluation (cases written before any run, graded offline from saved outputs):
```powershell
python -m evals.run_evals
python -m evals.run_evals --live E2_users_only      # each live case costs one free-tier request
python -m evals.run_evals --provider openrouter --live S1_slack_both_datasets   # Slack, on the free Nemotron model
```

## Layout
```
app/        server.py (HTTP, sessions, auth, headers), state.py (gating), sessions.py, limits.py, config.py, setup.py
app/static/ index.html, css/styles.css (light + dark tokens, motion), js/ (ES modules: store, steps, theme, views/*), fonts/ (Geist, self-hosted)
builder/    sources.py (allowlisted fetch + chunking), catalog.py, spec.py, generate.py, providers/gemini.py,
            validate.py, render.py + templates/, mock_transport.py, harness*.py, envfile.py
vendors/    one profile per vendor   fixtures/  synthetic account + failure scenarios   examples/  hand-written specs
sources/    captured official docs with provenance   evals/  cases + grader   tests/  offline tests
generations/ one folder per live attempt (created on first use)   runs/  per-test evidence (newest 300 kept)
```

## Generic vs vendor-specific

All code is vendor-neutral. A vendor is data: a reviewed profile (`vendors/<id>.json`), a documentation snapshot (`sources/<id>/`), a synthetic test account (`fixtures/<id>/`) and, optionally, a hand-written example spec (`examples/`). The profile carries everything that differs between APIs: approved endpoints and scopes, datasets and required fields, the paging contract (parameter, token path, what "last page" looks like), errors reported inside HTTP 200 bodies, how field names appear in the docs, simulated tokens and UI wording.

Calendly and Slack differ in almost every way a vendor can (REST vs RPC paths, one records key vs one per endpoint, `null` vs empty-string last page, status codes vs `ok: false`, field lists vs JSON examples), and both run through the same prompt, validator, template, mock API and tests. Calendly's prompt, schema and saved replays are byte-identical to the single-vendor version; a test pins that.

| Vendor | Status | Datasets |
|---|---|---|
| Calendly | Ready | Users, scheduled events |
| Slack | Ready | Users, channels |
| Notion | Ready | Users (members and bots; Notion leaves guests out) |
| GitHub, Stripe | Profile only: listed as "not set up yet" with what is missing | – |

To add one, follow [docs/ADDING_A_VENDOR.md](docs/ADDING_A_VENDOR.md). A vendor that is configured but incomplete is listed with the exact missing pieces and refused cleanly. Notion shows what a third vendor needed: its reference pages describe endpoints as OpenAPI operations (`get /v1/users`) and fields as YAML keys, so the profile opts into the `openapi_path` endpoint form and the `yaml_key` evidence form. Its pages and databases are not offered, because Notion lists them only through `POST /v1/search` and connectors here may only make GET requests.

## Known gaps
- Live Gemini is **partly proven**: Google accepts the schema and three live generations completed (about 16 to 21 s each), but the latest is still blocked by one missing citation. "Fix with Gemini" is built and verified offline and against a stand-in provider, but its four live requests all hit Google's HTTP 503 "high demand", so a real fix has not been seen yet (D30).
- No real Calendly or Slack call was made (by design); rate-limit, error and paging shapes come from the docs.
- The container build and a hosted deployment were not run on the machine this was written on.
- Version history lives in the server's memory with the rest of the session, so on Vercel, where requests can reach different instances, a visitor can occasionally lose it.
- Connecting to a vendor with OAuth (instead of a token) isn't implemented. The page list is curated per vendor. State is in memory.
