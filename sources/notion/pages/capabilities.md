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

# Connection capabilities

> Learn about the capabilities that control what a connection can do and see in a Notion workspace.

All connections and [personal access tokens](https://developers.notion.com/guides/connections-and-tokens/personal-access-tokens.md) have associated capabilities which enforce what they can do and see in a Notion workspace.
These capabilities when put together enforce which API endpoints a connection or token can call, and what content and user related information they are able to see.
To set your connection's capabilities see the [Authorization](https://developers.notion.com/guides/authorization/overview) guide or navigate to the [Developer portal](https://app.notion.com/developers/connections). For PATs, choose capabilities when you create the token.

![The configuration form groups permissions for content, comments, and user information.](https://mintcdn.com/notion-demo/kSI9TVzPayvF1_1o/images/reference/06dcfeb-Screen_Shot_2022-07-15_at_11.48.40_AM.png?fit=max\&auto=format\&n=kSI9TVzPayvF1_1o\&q=85\&s=39659d0a5b57cb5c43367283263c0565)

A screenshot of the capability configuration screen.

> [!NOTE]
>
> **If a connection is added to a page, then the connection can access the page’s children**
>
> When a connection receives access to a Notion page or database, it can read and write to both that resource and its children.

## Content capabilities

Content capabilities affect how a connection can interact with [database objects](https://developers.notion.com/reference/database.md), [page objects](https://developers.notion.com/reference/page.md), and [block objects](https://developers.notion.com/reference/block.md) via the API. Additionally, these capabilities affect what information is exposed to a connection in API responses. To verify which capabilities are needed for an endpoint's desired behavior, please use the API references.

* **Read content**: This capability gives a connection access to read existing content in a Notion workspace. For example, a connection with only this capability is able to call [Retrieve a database](https://developers.notion.com/reference/retrieve-a-database.md) , but not [Update database](https://developers.notion.com/reference/update-a-database.md).

* **Update content**: This capability gives a connection permission to update existing content in a Notion workspace. For example, a connection with only this capability is able to call the [Update page](https://developers.notion.com/reference/patch-page.md) endpoint, but is not able to create new pages.

* **Insert content**: This capability gives a connection permission to create new content in a Notion workspace. This capability does not give the connection access to read full objects. For example a connection with only this capability is able to [Create a page](https://developers.notion.com/reference/post-page.md) but is not able to update existing pages.

*It is possible for a connection to have any combination of these content capabilities.*

## Comment capabilities

Comment capabilities dictate how a connection can interact with the [comments](https://developers.notion.com/reference/comment-object.md) on a page or block.

* **Read comments**: This capability gives the connection permission to [read comments](https://developers.notion.com/reference/list-comments.md) from a Notion page or block.

* **Insert comments**: This capability gives the connection permission to [insert comments](https://developers.notion.com/reference/create-a-comment.md) in a page or in an existing discussion.

A connection with only comment capabilities can still call [Retrieve token's bot user](https://developers.notion.com/reference/get-self.md) to learn its own bot ID.

## Agent capabilities

Agent capabilities control how a connection can use the [Notion Agent APIs](https://developers.notion.com/guides/notion-agent-apis/overview.md). A connection reaches only the Custom Agents selected in its **Agent access** tab.

* **View sessions and interact with agents**: This capability lets a connection [query agents](https://developers.notion.com/reference/notion-agent-apis/query-agents.md), [retrieve an agent](https://developers.notion.com/reference/notion-agent-apis/retrieve-agent.md), and start, continue, and read sessions with [Create or update a session](https://developers.notion.com/reference/notion-agent-apis/update-session.md). When a Custom Agent is shared with the connection, this capability also lets the connection assign it in a [people property](https://developers.notion.com/reference/page-property-values.md#people) or mention it in [rich text](https://developers.notion.com/reference/rich-text.md#user-mention-type-object). Either action can start an agent run.

* **Edit selected agents**: This capability lets a connection [update](https://developers.notion.com/reference/notion-agent-apis/update-agent.md) a selected Custom Agent, including its status. On its own, it doesn't let a connection read agents, read sessions, or chat. It also doesn't let a connection delete an agent, change a credit limit, or read sessions it didn't create. Only a personal access token or the Admin API can delete an agent or change its credit limit. A public connection can request it only if it's installed in a single workspace.

Personal access tokens can have both agent capabilities.

## User capabilities

A connection can request different levels of user capabilities, which affect how [user objects](https://developers.notion.com/reference/user.md) are returned from the Notion API:

* **No user information**: Selecting this option prevents a connection from requesting any information about users. User objects will not include any information about the user, including name, profile image, or their email address.
* **User information without email addresses**: Selecting this option ensures that User objects will include all information about a user, including name and profile image, but omit the email address.
* **User information with email addresses**: Selecting this option ensures that User objects will include all information about the user, including name, profile image, and their email address.

User capabilities control what user objects show, and they grant access to [List all users](https://developers.notion.com/reference/get-users.md) and [Retrieve a user](https://developers.notion.com/reference/get-user.md).

## Capability behaviors and best practices

For public connections, users will need to re-authenticate with a connection if the capabilities are changed in the time since the user last authenticated with the connection.

To learn more about setting your connection's capabilities refer to the [Authorization](https://developers.notion.com/guides/authorization/overview) guide.

In general, you want to request minimum capabilities that your connection needs in order to function. The fewer capabilities you request, the more likely a workspace admin will be able to install your connection.

For example:

* If your connection is solely bringing data into Notion (creating new pages, or adding blocks), your connection only needs **Insert content** capabilities.
* If your connection is reading data to export it out of Notion, your connection will only need **Read content** capabilities.
* If your connection is simply updating a property on a page or an existing block, your connection will only need **Update content** capabilities.
