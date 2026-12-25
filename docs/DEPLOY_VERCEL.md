# Deploying to Vercel

The repository is set up for Vercel: `api/index.py` serves the whole app as one Python function, `vercel.json` sends every path to it and allows up to 300 s per request (a live model generation takes 2 to 3 minutes), and `.vercelignore` keeps tests and secrets out of the upload. There is nothing to install: the app uses only the Python standard library.

## Steps

1. Push this repository to GitHub.
2. In Vercel: **Add New > Project**, import the repository. Leave the framework preset on **Other** and the build and output settings empty. Do not pick the **Python** preset: it makes Vercel ignore `api/index.py` and run an auto-detected entry file instead (the app then answers every request with 403). `vercel.json` sets `"framework": null` to force this, but if the dashboard still shows Python, change it under Settings > Build and Deployment > Framework Preset and redeploy.
3. Under **Settings > Environment Variables**, add the values below for Production (and Preview if you use it). Never commit them.
4. Deploy, then open `/healthz` (should print `ok`) and the home page.

| Variable | Value |
|---|---|
| `AUTH0_DOMAIN`, `AUTH0_CLIENT_ID`, `AUTH0_CLIENT_SECRET`, `AUTH_SECRET`, `APP_BASE_URL` | Turn on sign-in with Google or email, and record who approves each connector. See [AUTH0.md](AUTH0.md). Set all five or none. |
| `APP_PASSWORD` | Used only when Auth0 isn't set up. A password you choose; the browser asks for it (any username). Set Auth0 or this, or anyone with the link can spend your model quota. |
| `OPENROUTER_API_KEY` | Optional. Nemotron on OpenRouter; only `:free` models are used. |
| `GEMINI_API_KEY` | Optional. Gemini, Free Tier only. |
| `GEMINI_FREE_TIER_CONFIRMED` | The last 4 characters of the Gemini key, after checking its project has no billing account. |
| `LIVE_GENERATIONS_PER_HOUR` | Optional cap on live model calls (default 10). |

With no keys the app still works: the hand-written examples and the saved replays need no model.

## What to expect

- **Sessions live in memory.** Vercel may run each request on a different instance. While one instance stays warm (typical for one person clicking through the steps) everything works. If a request lands on a fresh instance, your progress is gone and the wizard starts again from step 1. The same applies to the hourly live-call cap, which is counted per instance.
- **Files are temporary.** Test evidence and new model attempts are written to `/tmp`, which Vercel clears. The saved attempts committed in `generations/` are shipped with the app and replay normally.
- **Long requests.** A live generation can run for about 3 minutes. Vercel's Hobby plan allows long durations only with Fluid Compute turned on (Settings > Functions); if a generation is cut off, use the saved replay or a Pro plan.
- **Not verified on Vercel itself.** This was tested by running the same entry point locally with Vercel's conditions simulated (non-local host name, read-only code folder, `/tmp` output). It has not been deployed.

## If sessions dropping is a problem

The app keeps one wizard per visitor in process memory by design. For a shared or long-running deployment, use the container: `render.yaml` and the `Dockerfile` run it as one always-on process where sessions persist. Vercel would need an external store (for example Redis) for the session state, which is not built.
