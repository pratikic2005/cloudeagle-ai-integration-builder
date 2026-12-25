# Auth0 sign-in

With Auth0 turned on, everyone signs in with Google or an email address before using the builder. Each approval then records who approved it ("Approved by Ada Lovelace"), and each person gets their own hourly cap on live model calls, on top of the server-wide cap.

Auth0's free plan is enough. The app uses only the Python standard library: it runs the OpenID Connect authorization code flow with PKCE itself, and keeps who is signed in in a signed cookie, so it works on Vercel's multiple instances.

## 1. Create the Auth0 application (about 10 minutes)

1. Sign up at [auth0.com](https://auth0.com) (free) and create a tenant. Note its domain, for example `your-tenant.us.auth0.com`.
2. Go to **Applications → Applications → Create Application**. Choose **Regular Web Applications**.
3. On the application's **Settings** tab, set:
   - **Allowed Callback URLs**: `https://cloudeagle-omega.vercel.app/auth/callback, http://localhost:8765/auth/callback`
   - **Allowed Logout URLs**: `https://cloudeagle-omega.vercel.app/, http://localhost:8765/`
   - **Allowed Web Origins**: leave empty.

   Click **Save**. If your site has a different address, use that instead.
4. On the **Connections** tab, keep **google-oauth2** (Google) and **Username-Password-Authentication** (email) switched on.
5. Copy the **Domain**, **Client ID** and **Client Secret** from the Settings tab. Don't paste them into a chat or a file in the repository.

## 2. Configure the app

Set these five values. Locally, put them in `.env` (it is git-ignored). On Vercel, add them under **Settings → Environment Variables**, then redeploy.

| Variable | Value |
|---|---|
| `AUTH0_DOMAIN` | The tenant domain, for example `your-tenant.us.auth0.com` |
| `AUTH0_CLIENT_ID` | The application's Client ID |
| `AUTH0_CLIENT_SECRET` | The application's Client Secret |
| `AUTH_SECRET` | A random value of at least 32 characters, used to sign the sign-in cookie. Generate one with `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `APP_BASE_URL` | The site's address with no trailing slash: `https://cloudeagle-omega.vercel.app`, or `http://localhost:8765` locally |
| `LIVE_GENERATIONS_PER_USER_PER_HOUR` | Optional. Live model calls each person may start per hour (default 3; 0 = no per-person cap) |

When Auth0 is on, `APP_PASSWORD` is not used, so you can delete it from Vercel.

If only some of the five values are set, or one is malformed, the server refuses every request with a message naming what is wrong. It never falls back to letting everyone in.

## 3. Check it

1. Open the site in a private window. You should land on the sign-in page.
2. Click **Continue with Google or email** and sign in.
3. Load documentation, use the example, run the test and approve. The approval card should say **Approved by** and your name.
4. Click **Sign out** in the top bar. You should return to the sign-in page.

## What is and isn't checked

- **The round trip:** the browser's `state` must match the attempt it started, the code is exchanged with a PKCE verifier that never left the server, and the ID token's issuer, audience, expiry and nonce are checked.
- **The ID token's signature isn't checked**, because that needs a crypto library. OpenID Connect allows this when, as here, the token comes straight from the provider's token endpoint over HTTPS in exchange for the client secret (Core 1.0, section 3.1.3.7).
- **Anyone with a Google or email account can sign in.** To limit who gets in, restrict sign-ups in Auth0 (for example, switch off sign-up on the email connection and invite people), or add an Auth0 Action that allows only certain email domains.
- **Sessions:** the sign-in cookie lasts 12 hours. The wizard itself still lives in the server's memory, so on Vercel it can occasionally reset; signing in again is not needed when it does.
