> Calendly developer docs. For page Markdown, append .md to any URL.
> Index: https://developer.calendly.com/llms.txt
> API catalog: https://developer.calendly.com/.well-known/api-catalog
> OpenAPI: https://developer.calendly.com/openapi/calendly-api.yaml
> OAuth authorization server: https://calendly.com/.well-known/oauth-authorization-server
> MCP protected resource: https://mcp.calendly.com/.well-known/oauth-protected-resource
> Scheduling MCP endpoint: https://mcp.calendly.com
> Docs search MCP: https://developer.calendly.com/_mcp/server

# Track and report on all scheduled events across your organization

## Avoid pivots in your business plan when you analyze and report on your teams' scheduled events

Calendly owners and admins can report on scheduled events of teams across their organization when they generate and use a personal access token to authenticate requests they make to Calendly's API. There are two ways to report on scheduled events:

1. Make POST requests to the Calendly API to receive basic event and invitee data in real time via a webhook subscription. This method is suggested because after the webhook subscription is created, there is no further input required.

2. Make periodic GET requests to the Calendly API from your system to retrieve current event information to update your system with data from scheduled events.

The information received via either method will include UTM parameters, which help track the source of the booking. To learn more about using UTM parameters, see guide [how to track conversions](https://help.calendly.com/hc/en-us/articles/1500005575121) in our Help Center.

## What's next

* [How to receive and verify webhooks](/docs/webhooks/overview)
* [How to update your system with data from scheduled events](/docs/api-guides/update-your-system-with-data-from-scheduled-events-admins-only)