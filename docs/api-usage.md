# API usage and quotas

This page explains how many Zoho Books API requests the integration makes, how that relates to Zoho's limits, and how the integration behaves when a limit is reached.

## Zoho Books API limits

_Last reviewed: December 2026. Zoho sets these limits and can change them at any time. The [Zoho Books API documentation](https://www.zoho.com/books/api/v3/introduction/#api-call-limit) is authoritative._

Limits apply per Zoho Books organization and are shared by every application that uses the organization's API, not only Home Assistant.

| Zoho Books plan | Requests per day |
| --------------- | ---------------- |
| Free            | 1,000            |
| Standard        | 2,000            |
| Professional    | 5,000            |
| Premium         | 10,000           |
| Elite           | 10,000           |
| Ultimate        | 10,000           |

Additional limits:

- **Requests per minute**: 100 per organization, on all plans.
- **Concurrent requests**: 5 on the Free plan, 10 (soft limit) on paid plans.

## Requests per polling cycle

Every polling cycle makes one request for organization metadata, plus the requests of each enabled module. The counts below assume each query fits in a single page of up to 200 records.

| Module                | Requests | Queries                                         |
| --------------------- | -------- | ----------------------------------------------- |
| Organization metadata | 1        | `GET /organizations` (always made)              |
| `invoices`            | 2        | Unpaid invoices, draft invoices                 |
| `bills`               | 3        | Open bills, overdue bills, partially paid bills |
| `banking`             | 1        | Active bank and credit card accounts            |
| `expenses`            | 2        | Expenses this month, unbilled expenses          |
| `contacts`            | 2        | Active customers, active vendors                |
| **Total**             | **11**   | With all modules enabled                        |

Each additional page of 200 records adds one request to that query. A query stops after 10 pages, so a single cycle with all modules enabled makes at most 101 requests.

Requests that are not counted above:

- Access token refreshes go to the Zoho Accounts server, not to the Zoho Books API.
- If the Zoho Books API rejects an access token with HTTP 401, the integration refreshes the token and repeats that request once.

## Estimated daily usage

Daily requests are approximately `requests per cycle x (1440 / polling interval in minutes)`. With all modules enabled and no extra pages (11 requests per cycle):

| Polling interval      | Cycles per day | Requests per day |
| --------------------- | -------------- | ---------------- |
| 5 minutes (minimum)   | 288            | 3,168            |
| 10 minutes            | 144            | 1,584            |
| 15 minutes            | 96             | 1,056            |
| 20 minutes            | 72             | 792              |
| 30 minutes (default)  | 48             | 528              |
| 60 minutes            | 24             | 264              |
| 720 minutes (maximum) | 2              | 22               |

Compare the result with your plan's daily limit, and leave headroom for other applications that use the same organization. To lower usage, increase the polling interval or disable modules you do not need in the integration options. Disabled modules make no API requests.

## Concurrency

The integration runs at most 3 module collectors at the same time (`MAX_CONCURRENT_REQUESTS` in `const.py`). The limit applies to collectors, not to individual requests: each collector runs its own queries in parallel (up to 3 for `bills` and 2 for `invoices`, `expenses`, and `contacts`). With all modules enabled, up to 7 requests can be in flight at once, which can exceed the Free plan's limit of 5 concurrent requests and trigger Zoho error code `1070`. Pages within a single query are fetched one after another.

## Rate limit handling

The integration treats the following responses as a rate limit:

- HTTP status `429`.
- Zoho error code `44` (requests per minute exceeded).
- Zoho error code `45` (daily request limit exceeded).
- Zoho error code `1070` (concurrent request limit exceeded).

When a rate limit is hit during a polling cycle, the update fails and the integration's entities become unavailable. There is no extra retry. Polling resumes on the next scheduled interval. When a rate limit is hit during setup, the setup flow reports that the Zoho API rate limit was reached and asks you to wait a minute and try again.

## Related settings

These constants in [`custom_components/zoho_books/const.py`](../custom_components/zoho_books/const.py) control API usage:

| Constant                        | Value | Meaning                                     |
| ------------------------------- | ----- | ------------------------------------------- |
| `DEFAULT_SCAN_INTERVAL_MINUTES` | 30    | Default polling interval in minutes         |
| `MIN_SCAN_INTERVAL_MINUTES`     | 5     | Lowest polling interval allowed in options  |
| `MAX_SCAN_INTERVAL_MINUTES`     | 720   | Highest polling interval allowed in options |
| `MAX_CONCURRENT_REQUESTS`       | 3     | Module collectors running at the same time  |
| `DEFAULT_PAGE_SIZE`             | 200   | Records requested per page                  |
| `MAX_PAGINATION_PAGES`          | 10    | Pages fetched per query before stopping     |
| `REQUEST_TIMEOUT_SECONDS`       | 30    | Timeout for each HTTP request               |
