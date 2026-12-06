# Zoho Books

The **Zoho Books** integration connects Home Assistant to [Zoho Books](https://www.zoho.com/books/), the online accounting software from Zoho. It provides sensors for your organization's receivables, payables, bank and credit card balances, expenses, and contacts.

Use it to keep an eye on your business finances from a dashboard, or to build automations. For example, get a notification when an invoice becomes overdue, or when your cash balance drops below a threshold.

The integration has read-only access to Zoho Books. It cannot create, change, or delete anything in your account.

## Use cases

- Show outstanding and overdue receivables and payables on a dashboard.
- Get notified when invoices or bills become overdue.
- Track the balance of each bank and credit card account.
- Follow your expenses for the current month.
- Get a reminder when bank transactions are waiting to be categorized.

## Prerequisites

1. A Zoho Books organization, and a Zoho account with access to it.
2. Home Assistant 2026.10 or later.
3. Your Zoho data center. Sign in to the Zoho Books web app and look at the address bar: `books.zoho.eu` means Europe, `books.zoho.com` means United States, and so on. See [supported data centers](docs/data-centers.md).
4. OAuth credentials from the Zoho API Console. Choose one of the two methods below.

The integration needs the following Zoho OAuth scopes. Copy this list when Zoho asks for scopes:

```text
ZohoBooks.settings.READ,ZohoBooks.invoices.READ,ZohoBooks.bills.READ,ZohoBooks.banking.READ,ZohoBooks.expenses.READ,ZohoBooks.contacts.READ
```

### Method 1: Zoho Self-Client

Use this method if Home Assistant is only reachable on your local network, or if you prefer not to set up an OAuth redirect.

1. Sign in to the Zoho API Console for your data center, for example [api-console.zoho.com](https://api-console.zoho.com/) for United States or [api-console.zoho.eu](https://api-console.zoho.eu/) for Europe.
2. Select **Add Client**, then select **Self Client**.
3. On the **Client Secret** tab, copy the **Client ID** and **Client Secret**.
4. On the **Generate Code** tab, fill in the form:
   - **Scope**: paste the scope list above.
   - **Time Duration**: select `10 minutes`.
   - **Scope Description**: enter `Home Assistant`.
5. Select **Create**. If Zoho asks you to select a portal or organization, select your Zoho Books organization.
6. Copy the generated grant code. The code expires after the selected duration, so continue with [Configuration](#configuration) right away.

### Method 2: Browser login

Use this method if you prefer to sign in to Zoho in your browser. It uses the [Application Credentials](https://www.home-assistant.io/integrations/application_credentials/) integration and [My Home Assistant](https://my.home-assistant.io/) for the redirect.

1. Sign in to the Zoho API Console for your data center.
2. Select **Add Client**, then select **Server-based Applications**.
3. Under **Authorized Redirect URIs**, enter `https://my.home-assistant.io/redirect/oauth`.
4. Create the client, then copy the **Client ID** and **Client Secret**.
5. In Home Assistant, go to **Settings** > **Devices & services**. Select the three dots menu in the top right, then select **Application credentials**.
6. Select **Add application credential**, select **Zoho Books**, and enter the Client ID and Client Secret.

## Installation

[![Set up in Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=zoho_books)

This is a custom integration. Install it with [Marketplace](https://hacs.xyz/) (formerly HACS) or manually.

### Marketplace (HACS)

1. Open **Marketplace** in Home Assistant.
2. Open the top-right menu, select **Custom repositories**, and add `https://github.com/cerob/homeassistant-zoho-books` with category **Integration**.
3. Install **Zoho Books** and restart Home Assistant.

</details>

### Automation: Warn when the cash balance is low

Get a notification when your total cash balance drops below an amount you choose.

- **Trigger**: Numeric state of **Total cash balance** below 5000
- **Action**: Persistent notification: Create

<details>
<summary>YAML example for a low cash balance warning</summary>

Replace `sensor.example_ltd_total_cash_balance` with the entity ID of your **Total cash balance** sensor, and `5000` with your threshold.

```yaml
alias: "Warn about low cash balance"
triggers:
  - trigger: numeric_state
    entity_id: sensor.example_ltd_total_cash_balance
    below: 5000
actions:
  - action: persistent_notification.create
    data:
      title: "Low cash balance"
      message: >-
        The total cash balance is {{ trigger.to_state.state }}
        {{ trigger.to_state.attributes.unit_of_measurement }}.
```

</details>

## Data updates

The integration polls Zoho Books every 30 minutes by default. You can change the interval in the [options](#options). Each update only requests data for the enabled modules.

Bank and credit card accounts that you add in Zoho Books appear in Home Assistant after the next update, without a restart.

Zoho limits the number of API requests per organization per day, depending on your Zoho Books plan. With the default settings, the integration stays below the daily limit of the Free plan. For the number of requests per update and the current Zoho limits, see [API usage](docs/api-usage.md).

## Known limitations

- The integration is read-only. It provides sensors only and has no actions.
- Amounts in other currencies are converted to the organization's currency using the exchange rates recorded in Zoho Books. Live exchange rates are not used.
- Each total is calculated from at most 2,000 records per category, for example 2,000 unpaid invoices. Records beyond that are not counted.
- Disabling a module does not delete the sensors that were created for it earlier. They remain as unavailable entities until you delete them.

## Troubleshooting

When you report an issue, include the integration's diagnostics. Go to the integration entry, select the three dots menu, then select **Download diagnostics**. Credentials, tokens, email addresses, and account numbers are removed from the file.

<details>
<summary>Setup fails with "Zoho rejected these credentials"</summary>

#### Description

Zoho did not accept the Client ID, Client Secret, or token. Common causes are:

- The selected data center is not the one that hosts your Zoho Books organization.
- The grant code expired or was already used. A grant code can only be used once.
- The Client ID or Client Secret was copied incorrectly.

#### Resolution

1. Check your data center as described in [Prerequisites](#prerequisites).
2. Generate a new grant code in the Zoho API Console.
3. Start the setup again and enter the new code right away.

</details>

<details>
<summary>Setup stops with "The token is missing ZohoBooks.settings.READ"</summary>

#### Description

The grant code or refresh token was created without the `ZohoBooks.settings.READ` scope. The integration needs this scope to find your organizations.

#### Resolution

Generate a new grant code with the full scope list from [Prerequisites](#prerequisites), and start the setup again.

</details>

<details>
<summary>Sensors of one module are unavailable while others work</summary>

#### Description

The credentials do not include the OAuth scope for that module, for example `ZohoBooks.banking.READ`. The Home Assistant log contains a warning that names the missing scope. This can happen with Zoho Self-Client when the grant code was created with fewer scopes.

#### Resolution

1. [Remove the integration](#removing-the-integration).
2. Generate a new grant code with the full scope list from [Prerequisites](#prerequisites).
3. Add the integration again.

If you do not need the module, disable it in the [options](#options) instead.

</details>

<details>
<summary>All sensors become unavailable from time to time</summary>

#### Description

Updates fail when Zoho Books cannot be reached or when the Zoho API rate limit is reached. The Home Assistant log shows the reason. The sensors recover on the next successful update.

#### Resolution

If the log mentions the rate limit:

1. Increase the polling interval, or disable modules you do not need, in the [options](#options).
2. Check whether other applications use the API of the same organization.

See [API usage](docs/api-usage.md) to estimate the number of requests.

</details>

<details>
<summary>Home Assistant asks to reauthenticate</summary>

#### Description

Zoho no longer accepts the stored refresh token, for example because access was revoked or the client was deleted in the Zoho API Console.

#### Resolution

1. Go to **Settings** > **Devices & services**. The Zoho Books entry is shown as needing attention. Select it to start reauthentication.
2. For **Browser Login**, sign in to Zoho again. For **Zoho Self-Client**, generate a new grant code and enter it. The data center, Client ID, and Client Secret are prefilled.

You must sign in with a Zoho account that has access to the same organization.

</details>

<details>
<summary>Browser Login stops with "No external callback URL is configured"</summary>

#### Description

Home Assistant could not determine a URL to use for the OAuth redirect.

#### Resolution

Use **Zoho Self-Client** instead, or make sure the [My Home Assistant](https://www.home-assistant.io/integrations/my/) integration is enabled. It is part of the default configuration.

</details>

## Removing the integration

This integration follows standard integration removal.

1. Go to **Settings** > **Devices & services** and select **Zoho Books**.
2. Next to the organization entry, select the three dots menu, then select **Delete**.

After removing the integration, you can also:

- Uninstall **Zoho Books** in Marketplace, or delete the `custom_components/zoho_books` folder, then restart Home Assistant.
- Delete the client in the Zoho API Console to revoke the access you granted to Home Assistant.
- If you used **Browser Login**, delete the Zoho Books entry under **Application credentials**.

## Documentation

- [Supported data centers](docs/data-centers.md)
- [API usage and quotas](docs/api-usage.md)
- [Technical reference](docs/technical-reference.md)
- [Development](docs/development.md)
- [Extending the integration](docs/extending.md)

## License and Disclaimer

MIT. See [LICENSE](LICENSE).

This is an **unofficial community project.** It is not affiliated with or endorsed by Zoho Corporation or the Home Assistant project. Zoho and Zoho Books are trademarks of Zoho Corporation Private Limited. Third-party trademarks belong to their owners and are not covered by this project's license.
