# Adding a vendor

The builder's code is vendor-neutral. A vendor is three files of reviewed data, plus an optional example:

| File | What it holds | Who writes it |
|---|---|---|
| `vendors/<id>.json` | Policy and product definitions: allowed doc hosts, API base URL, approved GET endpoints and their scopes, datasets and required fields, paging contract, denied fields, simulated tokens, UI wording | A reviewer |
| `sources/<id>/snapshot.json` (+ `pages/`) | The official documentation pages, split into citable sections | `python -m builder.sources <id>` |
| `fixtures/<id>/synthetic_org.json` and `scenarios.json` | A synthetic account the offline mock API serves, the expected records, and failure scenarios | A reviewer |
| `examples/<id>_example_spec.json` (optional) | A hand-written specification, so the pipeline can run without a model | A reviewer |

Until the first three exist and the profile is complete, the vendor shows under "Configured but not set up yet" on the Source step with the exact list of what is missing, and loading its docs is refused with the same list. Nothing crashes.

Calendly and Slack are the two main worked examples. Read them side by side: they differ in almost every way a vendor can. Notion is the third, and shows the OpenAPI-style options below.

| | Calendly | Slack |
|---|---|---|
| Paths | REST (`/organization_memberships`) | RPC methods under a base path (`https://slack.com/api` + `/users.list`) |
| Records key | Always `collection` | Per endpoint (`members`, `channels`): `"records_field": "per_dataset"` |
| Last page | `pagination.next_page_token` is `null` | `response_metadata.next_cursor` is `""`, `null` or absent: `"end_values": [null, ""], "missing_is_end": true` |
| Errors | HTTP status codes | HTTP 200 with `{"ok": false, "error": "..."}`: `"error_envelope"` |
| Field docs | Bulleted lists with `` `name` `` | JSON response examples: `"evidence_forms": ["backtick", "json_key"]` |
| Context | `{organization_uri}` from `GET /users/me`, required on every list call | `{team_id}` from `GET /team.info`, optional |

## 1. Write the profile

Start from `vendors/slack.json`. Every key is described below; `builder/catalog.py::profile_problems` checks the required ones.

**Required**

- `vendor`: lowercase id, also the folder name everywhere else.
- `display_name`, `secret_ref` (the name of the secret, never its value), `api_base_url` (no trailing slash).
- `allowed_doc_hosts`: exact hostnames. A pasted URL is accepted only on https and one of these hosts.
- `supplied_source`: the link the vendor card fills in.
- `pages`: `{key, url, title?}` for each page to capture. Use the vendor's Markdown URLs when it offers them (Calendly, Slack and Notion all serve `<page>.md`). The builder never crawls.
- `approved_read_endpoints`: `"GET /path"` relative to `api_base_url`. The model can only use these.
- `endpoint_scopes`: the permission each endpoint needs (`null` if none). The model's spec must match it.
- `datasets`: what CloudEagle collects. Each has `label`, `admin_description`, `meaning` (sent to the model), `required_outputs`, `optional_outputs`, and optionally `icon`, `windowed: true` (must use `{window_start}`/`{window_end}`) and `require_tokens` (a context token every query must use, with the message shown if it does not).
- `credential_presets`: simulated tokens for the Test step. `full` is required; add one that lacks a scope to demonstrate the missing-scope diagnosis.

**Optional (defaults in brackets)**

- `pagination` [none]: the reviewed paging contract `{token_param, next_token_field, end_values [null], missing_is_end [false]}`. When present, a spec that disagrees is blocked at Review (`PAGINATION_MISMATCH`), before any test runs.
- `records_field` [`"shared"`]: `"per_dataset"` when each endpoint names its records key differently.
- `evidence_forms` [`["backtick"]`]: add `"json_key"` when the docs show response fields only in JSON examples, or `"yaml_key"` when they show them only as keys of an embedded OpenAPI YAML block (matched as ` name:`, with the leading space). A YAML key such as `type:` also appears as a schema keyword, so this form is weaker evidence; the human review before approval still applies.
- `object_pages` [none]: page keys that document record types shared by several endpoints (Notion's `user` page). Field evidence from these pages counts as the endpoint's own documentation.
- `permission_hints` [false]: list each endpoint's exact permission name in the prompt. Use it when the vendor has no literal scope strings (Notion's capabilities), so the name is CloudEagle's label and the model cannot know its spelling.
- `endpoint_forms` [`["full_url"]`]: how an endpoint must appear in its cited chunk. `full_url` is `GET https://api.example.com/things`. `openapi_path` is an OpenAPI operation line such as `get /v1/things` (the path below the host), which must end at a path boundary, so `/v1/users` is not proven by a chunk about `/v1/users/me`.
- `error_envelope` [none]: for vendors that report errors inside HTTP 200 bodies; maps error codes to the connector's error kinds (`unauthenticated`, `forbidden`, `rate_limited`, `bad_request`, `not_found`, `server_error`).
- `static_headers` [none]: fixed request headers the vendor requires, such as an API version header.
- `context_values`: names of values a context step may look up; each becomes a `{name}` query token.
- `denied_fields`, `denied_query_params`: data-minimisation policy.
- `ui`: `scope_note`, `context_check`, `token_help` (with `{scopes}`, `{secret_ref}`, `{vendor}`), `lab_docs` and `lab_presets` for the safeguard lab, and `forbidden_help` for vendors whose 403 response does not name the missing permission (Notion), so the diagnosis can still say what to change.

## 2. Capture the documentation

```
python -m builder.sources <id>
```

This fetches each page in `pages` with an allowlist check on every redirect, a 10 s timeout and a 1 MB cap, then writes `sources/<id>/snapshot.json` and the raw pages. Open the snapshot and check that the sections the model needs exist: the `GET https://...` line for each endpoint, the response fields, the auth header, the paging fields and the rate-limit headers. If a page is missing, add it to `pages` and capture again.

## 3. Build the fixture

Copy `fixtures/slack/`. The fixture's `api` section is the vendor's wire format, which the generic mock (`builder/mock_transport.py`) serves:

- `token_param`, `end_token`: the paging parameter and the last page's token value.
- `page_body`: one list page as a JSON template (`"$records"`, `"$next"`, `"$count"`, `"$has_more"`, `"$prev"`, `"$next_url"`, `"$prev_url"`). A route can override it.
- `headers`, `errors`: response headers, and the status and body for each error kind (`"$scope"` becomes the missing scope).

Then `routes` (records, page size, required scope, required query values, an optional time window), `context_routes`, and `expected`: the record counts, the minimum pages, the identity field and the exact expected output records. Make every dataset span at least two pages so paging is really tested. Use fabricated names and `example.test` addresses only.

`scenarios.json` lists the failures to rehearse. Keep the same set as the other vendors so the Test step looks the same: normal, rate limit (recovers), rate limit (persistent), missing field, timeout, bad response shape, duplicate row, plus anything specific to the vendor.

## 4. Check it

```
python -m unittest tests.test_vendors
```

`tests/test_vendors.py` runs every ready vendor through the same pipeline: profile completeness, example → validation → render → every scenario, the missing-scope diagnosis, and no other vendor's name in its prompt or code. Then generate live once (Nemotron on OpenRouter is free) and fix whatever the validator reports. Its findings usually point at a missing documentation page or a profile rule that is too strict.
