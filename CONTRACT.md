# Calendly connector contract (resolved from official docs)

**Retrieved:** 2026-12-15T22:03Z UTC (2026-12-16 local) by HTTPS GET of the official per-page Markdown (`<page>.md`) on `developer.calendly.com`.
**Snapshot:** `sources/calendly/snapshot.json` (SHA-256 per page, 123 heading-level evidence chunks) and verbatim pages in `sources/calendly/pages/`.
**Supplied source:** `https://developer.calendly.com/api-docs/4b402d5ab3edd-calendly-developer` now redirects (HTTP 200 after redirect) to `https://developer.calendly.com/api-docs/overview/api/reference` (Fern-hosted docs; the original Stoplight page ID is no longer used). The site's `llms.txt` index lists the `.md` page per endpoint.

| Page key | URL |
|---|---|
| me | https://developer.calendly.com/api-docs/calendly-api/users/get-current-user.md |
| memberships | https://developer.calendly.com/api-docs/calendly-api/organizations/list-organization-memberships.md |
| events | https://developer.calendly.com/api-docs/calendly-api/scheduled-events/list-scheduled-events.md |
| activity_log | https://developer.calendly.com/api-docs/calendly-api/activity-log/list-activity-log-entries.md |
| rate_limits | https://developer.calendly.com/api-docs/overview/rate-limits.md |
| pat | https://developer.calendly.com/docs/authentication/how-to-authenticate-with-personal-access-tokens.md |
| scopes | https://developer.calendly.com/docs/authentication/scopes.md |
| org_reporting | https://developer.calendly.com/docs/api-guides/track-and-report-on-all-scheduled-events-across-your-organization.md |

## Auth and access prerequisites
- `Authorization: Bearer <token>`, either an OAuth 2.0 or a Personal Access Token (evidence `memberships#authentication`, `events#authentication`).
- PATs are created in Calendly under Profile → Developer → Personal access tokens. The token is shown once, a user can hold up to 10, and "if you are an organization admin, the tokens that you create give access to Calendly data for everyone in your organization" (`pat#create-a-personal-access-token`).
- Scopes (`scopes#scope-catalog`): `users:read` → `GET /users/me`; `organizations:read` → `GET /organization_memberships`; `scheduled_events:read` → `GET /scheduled_events`.
- Org-wide events need **admin/owner** privilege (`events#list-events`).

## Endpoints used

| Purpose | Method + path | Key params | Records | Evidence |
|---|---|---|---|---|
| Context: org URI | `GET /users/me` | none | `resource.current_organization` | `me#get-current-user`, `me#200`, `me#user` |
| Users | `GET /organization_memberships` | `organization` (filter to all users in org), `page_token`, `count` (default 20) | `collection[]` of OrganizationMembership; user under `.user` | `memberships#list-organization-memberships`, `#query-parameters`, `#organizationmembership`, `#organizationmembershipuser` |
| Usage = scheduled events | `GET /scheduled_events` | `organization` (admin/owner), `min_start_time`, `max_start_time` (UTC), `status` (optional), `page_token`, `count` | `collection[]` of Event | `events#list-events`, `#query-parameters`, `#event`, `#eventeventmembershipsitems`, `#eventinviteescounter` |

## Field mappings (catalog output ← source path)
**users:** `user_uri ← user.uri`, `name ← user.name`, `email ← user.email`, `role ← role`, `membership_created_at ← created_at`, `timezone ← user.timezone`.
**scheduled_events:** `event_uri ← uri`, `name ← name` (nullable per docs), `status ← status` (active|canceled), `start_time ← start_time`, `end_time ← end_time`, `host_user_uris ← event_memberships[].user`, `event_type ← event_type`, `invitees_active ← invitees_counter.active`.

## Pagination
Cursor token: response `pagination.next_page_token` (null = last page) → request `page_token`. Response also has `next_page` URL (`memberships#pagination`, `events#pagination`). Default page size 20. **No documented maximum `count`**, so the connector leaves it at the default.

## Rate limits (`rate_limits#*`)
500 requests/user/minute on paid plans, 50 on free. A 429 carries `X-RateLimit-Limit`, `X-RateLimit-Remaining: 0`, `X-RateLimit-Reset` (seconds, "typically 60"). A `Retry-After` header is documented only for the Delete Contact limit; when present it takes precedence. The docs recommend exponential backoff or retry-after logic.

## Meaning and limits of "users" and "usage"
- *Users* = organization members (memberships). It doesn't include invitees or external guests.
- *Usage* = scheduled events (meetings booked with org members) whose **start time** is in the requested UTC window, org-wide. It is **not** logins, seat activity, or time-in-app. Canceled events are included and labelled by `status`.
- With `user` alone, `/scheduled_events` returns only the caller's own events. Org-wide data needs the `organization` param plus an admin/owner token.
- `GET /activity_log_entries` exists but "requires an Enterprise subscription" and is an audit log. It is deliberately not used.

## Unresolved / unverified
- Maximum page size (`count`) isn't documented. We use the default.
- Whether `max_start_time` is inclusive or exclusive isn't stated. The mock treats it as exclusive. Results at the exact boundary are unverified.
- Rate limits were verified from docs only. No live 429 was observed.
- No live call to the Calendly API was made, because no vendor credentials are used by design. Response shapes come from documented types only.
- The documented example `OrganizationMembershipUser` includes `time_notation`, which isn't in the type list. We don't use it.
