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

# Authentication

> Learn how to authenticate your connection requests using bearer tokens.

Requests use the HTTP `Authorization` header to both authenticate and authorize operations. The Notion API accepts bearer tokens in this header. Bearer tokens are provided when you create an [internal connection](https://developers.notion.com/guides/connections-and-tokens/internal-connections.md), create a [personal access token](https://developers.notion.com/guides/connections-and-tokens/personal-access-tokens.md), or complete the OAuth flow for a [public connection](https://developers.notion.com/guides/connections-and-tokens/public-integrations/overview).

```curl cURL theme={null}
curl 'https://api.notion.com/v1/users' \
  -H 'Authorization: Bearer '"$NOTION_ACCESS_TOKEN"'' \
  -H "Notion-Version: 2026-12-01"
```

Inside Notion, users will see updates made by connections attributed according to the token type. Internal connections use their bot identity, public connections act for the user who authorized them, and PATs act as the user who created the token.

Using the [Notion SDK for JavaScript](https://github.com/makenotion/notion-sdk-js), a bearer token can be passed once to initialize a `Client` and the client can be used to send multiple authenticated requests.

```javascript Notion SDK for JS theme={null}
const { Client } = require('@notionhq/client');

const client = new Client({
  auth: process.env.NOTION_ACCESS_TOKEN,
  notionVersion: "2026-12-01",
});
```

Learn more in the [Authorization guide](https://developers.notion.com/guides/authorization/overview).
