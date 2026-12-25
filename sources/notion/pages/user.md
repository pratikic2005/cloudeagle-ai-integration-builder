---
agent:
  instructions: Use this search API to find relevant content across this site with keywords or natural-language queries, instead of crawling individual pages. Results are returned in Markdown.
  endpoint: https://developers.notion.com/.well-known/search?q={query}
  method: GET
  documentation: https://developers.cloudflare.com/ai-search/how-to/search-for-agents/
---

> ## Documentation Index
> Fetch the complete documentation index at: https://developers.notion.com/llms.txt
> Use this file to discover all available pages before exploring further.

# User

> The User object represents a user in a Notion workspace. Users include full workspace members, guests, and connections. You can find more information about members and guests in [this guide](https://www.notion.com/help/add-members-admins-guests-and-groups).

> [!NOTE]
>
> **Provisioning users and groups using SCIM**
>
> The SCIM API is available for workspaces in Notion's Enterprise Plan. Learn more about [using SCIM with Notion](https://www.notion.com/help/provision-users-and-groups-with-scim).

> [!NOTE]
>
> **Setting up single sign-on (SSO) with Notion**
> Single sign-on (SSO) can be configured for workspaces in Notion's Enterprise Plan. [Learn more about SSO with Notion](https://www.notion.com/help/saml-sso-configuration).

## Where user objects appear in the API

User objects appear in nearly all objects returned by the API, including:

* [Block object](https://developers.notion.com/reference/block.md) under `created_by` and `last_edited_by`.
* [Page object](https://developers.notion.com/reference/page.md) under `created_by` and `last_edited_by` and in `people` property items.
* [Database object](https://developers.notion.com/reference/database.md) under `created_by` and `last_edited_by`.
* [Rich text object](https://developers.notion.com/reference/rich-text.md), as user mentions.
* [Property object](https://developers.notion.com/reference/property-object.md) when the property is a `people` property.

In rich text and page properties, the API can return a partial user reference or a full user object. The response depends on the context and the connection's capabilities. See [Capabilities](https://developers.notion.com/reference/capabilities.md) and [Authorization](https://developers.notion.com/guides/authorization/overview).

## All users

A partial user reference contains only the fields marked with \*. A full user object contains every field in the table.

| Property | Updatable | Type | Description | Example value |
| :- | :- | :- | :- | :- |
| `object`\* | Display-only | `"user"` | Always "user" | `"user"` |
| `id`\* | Display-only | `string` (UUID) | Unique identifier for this user. | `"e79a0b74-3aba-4149-9f74-0bb5791a6ee6"` |
| `type` | Display-only | `string` (enum) | Either `"person"` or `"bot"`. | `"person"` |
| `name` | Display-only | `string \| null` | The user's display name. `null` if unavailable. | `"Avocado Lovelace"` |
| `avatar_url` | Display-only | `string \| null` | The URL of the user's avatar. `null` if unavailable. | `"https://secure.notion-static.com/e6a352a8-8381-44d0-a1dc-9ed80e62b53d.jpg"` |

## People

User objects that represent people have the `type` property set to `"person"`. These objects also have the following properties:

| Property | Updatable | Type | Description | Example value |
| :- | :- | :- | :- | :- |
| `person` | Display-only | `object` | Properties only present for non-bot users. | |
| `person.email` | Display-only | `string` | Email address of person. This is only present if a connection has user capabilities that allow access to email addresses. | `"[email protected]"` |
| `person.email_verified` | Display-only | `boolean` | Whether Notion has verified the person's email address. Returned under the same capability conditions as `person.email`. | `true` |

## Bots

A user object's `type` property is `"bot"` when the user object represents a bot. Custom Agents appear as bots in [people properties](https://developers.notion.com/reference/page-property-values.md#people) and [user mentions](https://developers.notion.com/reference/rich-text.md#user-mention-type-object). The user object's `id` identifies the bot. A bot's `avatar_url` is `null` when its icon isn't an image URL. A bot user object has the following properties:

| Property | Updatable | Type | Description | Example value |
| :- | :- | :- | :- | :- |
| `agent_id` | Display-only | `string` (UUID, optional) | ID of the Custom Agent this bot acts for. | `"ef82a3bc-58dc-47ca-8ab6-56d144d166cc"` |
| `bot` | Display-only | `object` | If you're using `GET /v1/users/me` or `GET /v1/users/{{your_bot_id}}`, then this field returns data about the bot, including `owner`, `owner.type`, and `workspace_name`. These properties are detailed below. | `{ "object": "user", "id": "9188c6a5-7381-452f-b3dc-d4865aa89bdf", "name": "Test Connection", "avatar_url": null, "type": "bot", "bot": { "owner": { "type": "workspace", "workspace": true }, "workspace_name": "Ada Lovelace’s Notion" } }` |
| `owner` | Display-only | `object` | Information about who owns this bot. | `{ "type": "workspace", "workspace": true }` |
| `owner.type` | Display-only | `string` enum | The type of owner, either `"workspace"` or `"user"`. | `"workspace"` |
| `workspace_name` | Display-only | `string` enum | If the `owner.type` is `"workspace"`, then `workspace.name` identifies the name of the workspace that owns the bot. If the `owner.type` is `"user"`, then `workspace.name` is `null`. | `"Ada Lovelace’s Notion"` |
| `workspace_id` | Display-only | `string` | ID of the bot's workspace. | `"17ab3186-873d-418f-b899-c3f6a43f68de"` |
| `workspace_limits` | Display-only | `object` | Information about the limits and restrictions that apply to the bot's workspace. | `{"max_file_upload_size_in_bytes": 5242880}` |
| `workspace_limits.max_file_upload_size_in_bytes` | Display-only | `integer` | The maximum allowable size of a [file upload](https://developers.notion.com/reference/file-upload.md), in bytes. | `5242880` |
