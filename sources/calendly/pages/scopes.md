> Calendly developer docs. For page Markdown, append .md to any URL.
> Index: https://developer.calendly.com/llms.txt
> API catalog: https://developer.calendly.com/.well-known/api-catalog
> OpenAPI: https://developer.calendly.com/openapi/calendly-api.yaml
> OAuth authorization server: https://calendly.com/.well-known/oauth-authorization-server
> MCP protected resource: https://mcp.calendly.com/.well-known/oauth-protected-resource
> Scheduling MCP endpoint: https://mcp.calendly.com
> Docs search MCP: https://developer.calendly.com/_mcp/server

# Authorization Scopes

## Overview

Authorization scopes define the permissions that an application requests when accessing Calendly APIs on behalf of a user. Scopes control which Calendly resources your integration can read or modify. When a user installs your app, the scopes you request determine what actions your app is permitted to perform.

Scopes follow these rules:

**Read vs Write**

* Read scopes allow safe retrieval of data.
* Write scopes allow creation, modification, or deletion of data.

**Hierarchy**

* A **`:write`** scope implicitly includes the corresponding **`:read`** scope within the same domain.

**Webhooks**

* Webhook subscriptions must be scoped by the event family you want to receive. Your app must be granted the related read scopes to receive webhook event payloads.

## Scope Catalog

| **Category**              | **Scope**                      | **Description**                                                                                     | **Provides access to**                                                                                                                                                                                                                                                    |
| ------------------------- | ------------------------------ | --------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Scheduling**            | `availability:read`            | Retrieve user and event-type availability.                                                          | `GET /user_busy_times` `GET /user_availability_schedules` `GET /user_availability_schedules/{uuid}` `GET /user_meeting_limits` `GET /user_holidays` `GET /event_type_availability_schedules`                                                                              |
|                           | `availability:write`           | Create and update availability schedules for users and event types, and update user meeting limits. | `POST /user_availability_schedules` `PATCH /user_availability_schedules/{uuid}` `PATCH /user_meeting_limits` `PATCH /event_type_availability_schedules` `PATCH /user_holidays/{key}`                                                                                      |
|                           | `event_types:read`             | Retrieve event type details and available times.                                                    | `GET /event_types` `GET /event_types/{uuid}` `GET /event_type_available_times` `GET /event_type_memberships`                                                                                                                                                              |
|                           | `event_types:write`            | Create or update event types.                                                                       | `POST /event_types` `PATCH /event_types/{uuid}` `POST /one_off_event_types`                                                                                                                                                                                               |
|                           | `locations:read`               | Retrieve configured meeting locations.                                                              | `GET /locations`                                                                                                                                                                                                                                                          |
|                           | `routing_forms:read`           | Retrieve routing forms and submissions.                                                             | `GET /routing_forms` `GET /routing_forms/{uuid}` `GET /routing_form_submissions` `GET /routing_form_submissions/{uuid}`                                                                                                                                                   |
|                           | `shares:read`                  | Retrieve single-use scheduling links (Shares).                                                      | `GET /shares`                                                                                                                                                                                                                                                             |
|                           | `shares:write`                 | Create, customize, update, and delete a single-use scheduling link from an existing event type.     | `POST /shares` `PATCH /shares/{uuid}` `DELETE /shares/{uuid}`                                                                                                                                                                                                             |
|                           | `scheduled_events:read`        | Retrieve scheduled events and event invitee information.                                            | `GET /scheduled_events` `GET /scheduled_events/{uuid}` `GET /scheduled_events/{uuid}/invitees` `GET /scheduled_events/{event_uuid}/invitees/{invitee_uuid}` `GET /invitee_no_shows/{uuid}`                                                                                |
|                           | `scheduled_events:write`       | Create event invitees, cancel events or mark invitees as no-show.                                   | `POST /invitees` `POST /scheduled_events/{uuid}/cancellation` `POST /invitee_no_shows` `DELETE /invitee_no_shows/{uuid}`                                                                                                                                                  |
|                           | `scheduling_links:write`       | Create a single-use scheduling link from an existing event type without any customization.          | `POST /scheduling_links`                                                                                                                                                                                                                                                  |
| **User management**       | `groups:read`                  | Retrieve group details and relationships.                                                           | `GET /groups` `GET /groups/{uuid}` `GET /group_relationships` `GET /group_relationships/{uuid}`                                                                                                                                                                           |
|                           | `organizations:read`           | Retrieve organization data, memberships, invitations, and teams.                                    | `GET /organizations/{uuid}` `GET /organization_memberships` `GET /organization_memberships/{uuid}` `GET /organizations/{uuid}/invitations` `GET /organizations/{org_uuid}/invitations/{uuid}` `GET /teams` `GET /teams/{team_uuid}`                                       |
|                           | `organizations:write`          | Invite or remove users from an organization.                                                        | `POST /organizations/{uuid}/invitations` `DELETE /organizations/{org_uuid}/invitations/{uuid}` `DELETE /organization_memberships/{uuid}`                                                                                                                                  |
|                           | `users:read`                   | Retrieve user information.                                                                          | `GET /users/{uuid}` `GET /users/me`                                                                                                                                                                                                                                       |
| **Webhooks**              | `webhooks:read`                | Retrieve webhook subscriptions and sample payloads.                                                 | `GET /webhook_subscriptions` `GET /webhook_subscriptions/{webhook_uuid}` `GET /sample_webhook_data`                                                                                                                                                                       |
|                           | `webhooks:write`               | Create or delete webhook subscriptions.                                                             | `POST /webhook_subscriptions` `DELETE /webhook_subscriptions/{webhook_uuid}`                                                                                                                                                                                              |
| **Security & Compliance** | `activity_log:read`            | View organization activity.                                                                         | `GET /activity_log_entries`                                                                                                                                                                                                                                               |
|                           | `data_compliance:write`        | Delete invitee or event data.                                                                       | `POST /data_compliance/deletion/events` `POST /data_compliance/deletion/invitees`                                                                                                                                                                                         |
|                           | `outgoing_communications:read` | Retrieve a list of outgoing SMS and email communications.                                           | `GET /outgoing_communications`                                                                                                                                                                                                                                            |
| **Contacts**              | `contacts:read`                | Retrieve Contact details.                                                                           | `GET /contacts` `GET /contacts/{uuid}` `GET /contacts/custom_field_definitions` `GET /contacts/custom_field_definitions/{uuid}` `GET /contact_lists` `GET /contact_lists/{uuid}` `GET /notes` `GET /notes/{uuid}`                                                         |
|                           | `contacts:write`               | Create, update, and delete Contacts.                                                                | `POST /contacts` `PATCH /contacts/{uuid}` `DELETE /contacts/{uuid}` `POST /contacts/custom_field_definitions` `POST /contact_lists` `PATCH /contact_lists/{uuid}` `POST /contact_lists/{uuid}/memberships` `POST /contact_lists/{uuid}/memberships/removal` `POST /notes` |
| **Notetaker**             | `meeting_recaps:read`          | Retrieve recap summaries, action items, discussions, and transcripts.                               | `GET /meeting_recaps` `GET /meeting_recaps/{uuid}` `GET /meeting_recaps/{uuid}/transcript`                                                                                                                                                                                |
|                           | `meeting_recaps:write`         | Update or delete meeting recaps.                                                                    | `PATCH /meeting_recaps/{uuid}` `DELETE /meeting_recaps/{uuid}`                                                                                                                                                                                                            |

## Required Scopes Per Endpoint

Each API endpoint in the reference includes a "Required scopes" section that tells you which Auth scopes must be granted for the request to succeed. Example callout:

> **Note**
>
> #### Required scopes: `scheduled_events:read`

When a request is missing required scopes, the API returns an error indicating insufficient permissions.

## Choosing Scopes

When your app initiates an OAuth flow, it should request the minimum set of scopes needed for your use cases. Overly broad scopes can lead to unnecessary user friction at install time. Review your integration's features and map them to the scopes in the catalog above.

### Example: Syncing basic scheduling data into a third party system

* **`scheduled_events:read`** — Required to read scheduled meetings, invitees, and their status.
* **`webhooks:write`** (optional) — Recommended for near real time updates. Not required if the integration relies on polling.

## Troubleshooting

### Missing scope error

If you receive a 403 error indicating missing scopes:

* Verify that the scopes requested during installation include all required by the endpoint you are calling.
* Confirm that the user granted all requested scopes (users can decline scopes during install).
* For existing installs, you may need to reauthorize the app to request additional scopes.

### Webhooks not delivering events

* Check that `webhooks:write` is granted.
* Confirm that your subscription includes the event family you want to receive.
* Ensure that the related domain read scopes are also granted.

## Backward Compatibility

* Legacy OAuth apps and Personal Access Tokens issued before the introduction of scoped permissions retain full access to available endpoints by default.
* For newly created OAuth apps and new Personal Access Tokens, no API access is granted until scopes are explicitly requested and approved.
* When a legacy token is refreshed, it is automatically migrated to the scoped token format. This migration happens transparently and does not require the user to reauthorize the application.

## Sample Authorization URL

Replace `CLIENT_ID` and `REDIRECT_URI` with your values:

```http
https://auth.calendly.com/oauth/authorize
?client_id=CLIENT_ID
&redirect_uri=REDIRECT_URI
&response_type=code
&scope=scheduled_events:read webhooks:write
```

List scopes separated by spaces. Only include the scopes your app needs.