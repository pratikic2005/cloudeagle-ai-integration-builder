# Scaling to more vendors

All builder code is vendor-neutral. A vendor is reviewed data: a profile (`vendors/<id>.json`), a documentation snapshot (`sources/<id>/`), a synthetic test account with failure scenarios (`fixtures/<id>/`) and, optionally, a hand-written example spec (`examples/`). The full how-to is [docs/ADDING_A_VENDOR.md](docs/ADDING_A_VENDOR.md).

## Status

| Vendor | Status | What it needed beyond data |
|---|---|---|
| Calendly | Ready | Nothing: the first vendor, used to build the generic pipeline |
| Slack | Ready | Records under a different key per endpoint, errors inside HTTP 200 responses, fields shown only in JSON examples |
| Notion | Ready | Endpoints documented as OpenAPI operations, fields documented as YAML keys, a required `Notion-Version` header, a 403 that does not name the missing permission |
| GitHub, Stripe | Profile only | Listed as "not set up yet", with the exact missing pieces |

## How a pasted link finds its vendor

The host of the pasted link is matched against every profile's `allowed_doc_hosts`. Only https links on a listed host are accepted, and every redirect is checked against the same list.

## Limits of the current design

- **Read-only means GET only.** Vendors that list records through POST search endpoints (Notion's pages and databases) are left out on purpose.
- **Bearer tokens only.** OAuth flows, API keys in other headers and signed requests would each need a reviewed template change.
- **Cursor or page-token paging only.** Offset paging and `Link` headers (GitHub) are not implemented yet.
- **Curated pages.** Each profile lists the documentation pages to capture; the builder never crawls.
