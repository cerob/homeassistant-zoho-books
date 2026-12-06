# Technical reference

This page describes how the integration models Zoho Books data in Home Assistant and how each value is calculated. For the code structure and how to add new sensors or modules, see [extending.md](extending.md).

## Integration metadata

| Property               | Value                           |
| ---------------------- | ------------------------------- |
| Domain                 | `zoho_books`                    |
| Integration type       | `service`                       |
| IoT class              | `cloud_polling`                 |
| Platforms              | `sensor`                        |
| Dependencies           | `application_credentials`       |
| Python requirements    | None                            |
| Minimum Home Assistant | 2026.10.0 (from `hacs.json`)    |
| Zoho API               | Zoho Books API v3 (`/books/v3`) |

## Config entries and unique IDs

- Each config entry tracks one Zoho Books organization. Its unique ID is the Zoho `organization_id`, so the same organization cannot be added twice.
- Organization sensors use the unique ID `{organization_id}_{sensor_key}`.
- Bank account sensors use the unique ID `{organization_id}_{account_id}_{sensor_key}`.

## Devices

| Device       | Identifier                       | Manufacturer                             | Model                                   | Created for                             |
| ------------ | -------------------------------- | ---------------------------------------- | --------------------------------------- | --------------------------------------- |
| Organization | `{organization_id}`              | Zoho Corporation                         | `Zoho Books ({plan})`, or `Zoho Books`  | Each config entry                       |
| Bank account | `{organization_id}_{account_id}` | Bank name from Zoho, or Zoho Corporation | Account type, for example `Credit Card` | Each active bank or credit card account |

Both device types are service devices. Bank account devices are linked to the organization device. The configuration URL of every device opens the organization in the Zoho Books web app of the configured data center.

## Organization sensors

| Name                       | Key                                | Module     | Unit                  | Device class | State class   | Enabled by default |
| -------------------------- | ---------------------------------- | ---------- | --------------------- | ------------ | ------------- | ------------------ |
| Outstanding receivables    | `outstanding_receivables`          | `invoices` | Organization currency | `monetary`   | `total`       | Yes                |
| Overdue receivables        | `overdue_receivables`              | `invoices` | Organization currency | `monetary`   | `total`       | Yes                |
| Unpaid invoices            | `unpaid_invoices_count`            | `invoices` | None                  | None         | `measurement` | Yes                |
| Overdue invoices           | `overdue_invoices_count`           | `invoices` | None                  | None         | `measurement` | Yes                |
| Draft invoices             | `draft_invoices_count`             | `invoices` | None                  | None         | `measurement` | No                 |
| Outstanding payables       | `outstanding_payables`             | `bills`    | Organization currency | `monetary`   | `total`       | Yes                |
| Overdue payables           | `overdue_payables`                 | `bills`    | Organization currency | `monetary`   | `total`       | Yes                |
| Open bills                 | `open_bills_count`                 | `bills`    | None                  | None         | `measurement` | Yes                |
| Overdue bills              | `overdue_bills_count`              | `bills`    | None                  | None         | `measurement` | Yes                |
| Total cash balance         | `total_cash_balance`               | `banking`  | Organization currency | `monetary`   | `total`       | Yes                |
| Uncategorized transactions | `uncategorized_transactions_count` | `banking`  | None                  | None         | `measurement` | Yes                |
| Expenses this month        | `expenses_this_month`              | `expenses` | Organization currency | `monetary`   | `total`       | Yes                |
| Unbilled expenses          | `unbilled_expenses`                | `expenses` | Organization currency | `monetary`   | `total`       | No                 |
| Active customers           | `active_customers_count`           | `contacts` | None                  | None         | `measurement` | No                 |
| Active vendors             | `active_vendors_count`             | `contacts` | None                  | None         | `measurement` | No                 |

Monetary sensors use the organization's ISO 4217 currency code as their unit and the organization's price precision as their suggested display precision. **Expenses this month** sets `last_reset` to the start of the current month.

## Bank account sensors

| Name                       | Key                                       | Unit             | Device class | State class   | Enabled by default |
| -------------------------- | ----------------------------------------- | ---------------- | ------------ | ------------- | ------------------ |
| Balance                    | `bank_account_balance`                    | Account currency | `monetary`   | `total`       | Yes                |
| Uncategorized transactions | `bank_account_uncategorized_transactions` | None             | None         | `measurement` | No                 |

**Balance** reports the account's balance in its own currency, rounded to the account's price precision. Its suggested display precision is the organization's price precision.

## State attributes

| Sensor                  | Attributes                                                                                                                                          |
| ----------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------- |
| Outstanding receivables | `currency_symbol`, `unpaid_invoices_count`                                                                                                          |
| Overdue receivables     | `currency_symbol`, `overdue_invoices_count`                                                                                                         |
| Outstanding payables    | `currency_symbol`, `open_bills_count`                                                                                                               |
| Overdue payables        | `currency_symbol`, `overdue_bills_count`                                                                                                            |
| Total cash balance      | `currency_symbol`, `active_accounts_count`                                                                                                          |
| Expenses this month     | `currency_symbol`, `expenses_count`, `period_start`                                                                                                 |
| Unbilled expenses       | `currency_symbol`, `unbilled_count`                                                                                                                 |
| Balance (bank account)  | `account_type`, `bank_name`, `base_currency_balance`, `base_currency_code`, `bank_statement_balance`, `is_primary_account`, `masked_account_number` |

`active_accounts_count` counts all active bank and credit card accounts, including accounts that are not part of the total cash balance.

## How values are calculated

All monetary values are calculated with `Decimal` arithmetic and rounded half up to the organization's price precision. Price precision is clamped to the range 0 to 6.

### Invoices

- Queries `GET /invoices` with `status=unpaid` and with `status=draft`.
- Unpaid invoices with status `draft`, `void`, or `paid`, or with a base-currency balance of zero or less, are skipped.
- **Outstanding receivables** is the sum of the remaining balances. **Unpaid invoices** is their count.
- An invoice is overdue when its status is `overdue`, or when its `due_date` is before today. **Overdue receivables** and **Overdue invoices** cover those invoices.
- **Draft invoices** is the number of invoices returned by the draft query.

### Bills

- Queries `GET /bills` with `filter_by=Status.Open`, `Status.Overdue`, and `Status.PartiallyPaid`, then removes duplicates by `bill_id`.
- The same skip rules and overdue rule as for invoices apply.
- **Outstanding payables** and **Open bills** cover all remaining bills. **Overdue payables** and **Overdue bills** cover the overdue subset.

### Banking

- Queries `GET /bankaccounts` with `filter_by=Status.Active`.
- One bank account device is created for each active account in the response.
- **Total cash balance** is the sum of the base-currency balances of accounts with type `bank` or `cash`. Credit card accounts are not included.
- **Uncategorized transactions** (organization) is the sum of uncategorized transactions over all active accounts, including credit cards.

### Expenses

- **Expenses this month** queries `GET /expenses` with `date_start` set to the first day of the current month and `date_end` set to today, and sums the expense totals.
- **Unbilled expenses** queries `GET /expenses` with `filter_by=Status.Unbilled` and sums the expense totals.

### Contacts

- Queries `GET /contacts` with `filter_by=Status.Active`, once with `contact_type=customer` and once with `contact_type=vendor`, and counts the results.

### Pagination

Every list query requests 200 records per page and follows Zoho's `page_context.has_more_page` flag for up to 10 pages. Records beyond 2,000 per query are not included in totals or counts. When the limit is reached, a debug message is logged. See [api-usage.md](api-usage.md) for the request cost.

## Multi-currency handling

Organization-level monetary totals are reported in the organization's base currency. For each document or account:

1. If Zoho provides a base-currency amount (`bcy_balance` for invoices, bills, and bank accounts, `bcy_total` for expenses), that value is used.
2. Otherwise, if the record's currency differs from the organization's currency, the amount is multiplied by the record's `exchange_rate` when it is greater than zero.
3. The result is rounded to the organization's price precision.

The conversion relies on exchange rates stored in Zoho Books. The integration does not fetch live exchange rates.

## Dates and time zones

"Today" (for overdue checks) and the start of the month (for **Expenses this month**) are calculated in the organization's time zone when Zoho returns a valid IANA time zone name. Otherwise, the Home Assistant time zone is used.

## Availability

- When a polling cycle fails (authentication, rate limit, or connection error), all entities of the config entry become unavailable until the next successful cycle.
- When the token lacks the OAuth scope for a module, only that module's sensors become unavailable. A warning naming the missing scope is logged once, and other modules keep updating.
- A bank account sensor becomes unavailable when its account is no longer returned as active, or when the `banking` module fails.
- Bank accounts added in Zoho Books are discovered on the next polling cycle without a restart.

## OAuth scopes

| Scope                     | Used by                             | Required     |
| ------------------------- | ----------------------------------- | ------------ |
| `ZohoBooks.settings.READ` | Organization discovery and metadata | During setup |
| `ZohoBooks.invoices.READ` | `invoices` module                   | No           |
| `ZohoBooks.bills.READ`    | `bills` module                      | No           |
| `ZohoBooks.banking.READ`  | `banking` module                    | No           |
| `ZohoBooks.expenses.READ` | `expenses` module                   | No           |
| `ZohoBooks.contacts.READ` | `contacts` module                   | No           |

Browser login always requests all six scopes. With Zoho Self-Client, the scopes are whatever you entered when generating the grant code.

If `ZohoBooks.settings.READ` is unavailable after setup, the integration keeps using the organization name and currency stored at setup time. The price precision then defaults to 2.

## Authentication

- **Browser login** uses the Home Assistant [Application Credentials](https://www.home-assistant.io/integrations/application_credentials/) integration and Home Assistant's OAuth 2.0 session handling. The authorization request includes `access_type=offline` and `prompt=consent` so Zoho returns a refresh token. The redirect URI is `https://my.home-assistant.io/redirect/oauth`.
- **Zoho Self-Client** exchanges a grant code once for a refresh token, or validates an existing refresh token. The client ID, client secret, and token are stored in the config entry. The access token is refreshed when it expires within 30 seconds.
- Token requests go to the Accounts server of the selected data center. See [data-centers.md](data-centers.md).
- If the Zoho Books API returns HTTP 401, the access token is refreshed and the request is repeated once. If authentication still fails, or Zoho rejects the refresh token, Home Assistant starts a reauthentication flow.
- During reauthentication, the new token must have access to the same organization, otherwise the flow aborts with `wrong_account`.

## Privacy and security

- The integration only requests `.READ` scopes and only sends `GET` requests to the Zoho Books API.
- Full bank account numbers are never stored in entity states or attributes. `masked_account_number` keeps only the last four characters, for example `****9823`.
- Diagnostics redact the following keys wherever they appear: `client_id`, `client_secret`, `credential_value`, `token`, `access_token`, `refresh_token`, `code`, `email`, `account_number`, and `routing_number`.
