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

# Pagination

> Read lists of results with cursor-based pagination in the Notion API.

A paginated endpoint returns part of a list at a time. Read `has_more` to tell whether another page is available. A page can contain fewer items than you requested even when more remain.

## Requests

| Parameter | Meaning |
| :- | :- |
| `start_cursor` | Omit it on the first request. For the next page, pass the previous response's `next_cursor` unchanged. |
| `page_size` | The maximum number of items to return in one response. Most list endpoints default to 100 and accept values from 1 to 100. |

For GET requests, pass these parameters in the query string. For [search](https://developers.notion.com/reference/post-search.md) and [data source queries](https://developers.notion.com/reference/query-a-data-source.md), pass them in the POST body. Keep the same filters and sort order between requests.

## Responses

| Field | Meaning |
| :- | :- |
| `results` | The items on this page of a standard list response. |
| `has_more` | `true` if another page of results is available. |
| `next_cursor` | The cursor for the next page, or `null` at the end of a standard list. |

A standard list has `object: "list"`. Its `type` identifies the kind of result. For [paginated page properties](https://developers.notion.com/reference/property-item-object.md#paginated-values), the response also includes information about the property.

[List data source templates](https://developers.notion.com/reference/list-data-source-templates.md) returns items in `templates`. When you [create a view query](https://developers.notion.com/reference/create-view-query.md), use its `query_id` with [Get view query results](https://developers.notion.com/reference/get-view-query-results.md) to read subsequent pages.

## Paginated endpoints

The endpoint reference gives the shape of each result. Common examples include [block children](https://developers.notion.com/reference/get-block-children.md), [users](https://developers.notion.com/reference/get-users.md), [comments](https://developers.notion.com/reference/list-comments.md), [file uploads](https://developers.notion.com/reference/list-file-uploads.md), [custom emojis](https://developers.notion.com/reference/list-custom-emojis.md), and [views](https://developers.notion.com/reference/list-views.md).

## Example

Set `NOTION_API_KEY` to your token and `NOTION_BLOCK_ID` to a page or block your token can read. The curl request requests up to two children. The JavaScript SDK example follows each cursor and prints one child ID at a time.

```bash curl theme={null}
curl --get "https://api.notion.com/v1/blocks/$NOTION_BLOCK_ID/children" \
  -H "Authorization: Bearer $NOTION_API_KEY" \
  -H "Notion-Version: 2026-12-01" \
  --data-urlencode "page_size=2"
```

```javascript JavaScript SDK theme={null}
import { Client, iteratePaginatedAPI } from "@notionhq/client";

const notion = new Client({
  auth: process.env.NOTION_API_KEY,
  notionVersion: "2026-12-01",
});
for await (const block of iteratePaginatedAPI(notion.blocks.children.list, {
  block_id: process.env.NOTION_BLOCK_ID,
  page_size: 2,
})) {
  console.log(block.id);
}
```

For a large data source, a single query can reach its result limit even when `has_more` is false. See [Query large data sources](https://developers.notion.com/guides/data-apis/query-large-data-sources.md) to detect the limit and read the remaining rows.
