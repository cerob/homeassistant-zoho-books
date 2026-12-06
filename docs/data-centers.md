# Zoho data centers

Zoho hosts each account in a single regional data center. The data center you select in Home Assistant must match the one that hosts your Zoho Books organization, because OAuth credentials and tokens are only valid in the data center that issued them.

_Last reviewed: December 2026. Zoho can add or change data centers at any time. If this page and the [Zoho Books API documentation](https://www.zoho.com/books/api/v3/introduction/#multiple-data-centers) disagree, the Zoho documentation is authoritative._

## Find your data center

Sign in to the Zoho Books web app and look at the address bar. The domain after `books.zoho` identifies the data center. For example, `books.zoho.eu` means Europe and `books.zoho.com` means United States.

## Supported data centers

The integration supports the following data centers. The endpoints are defined in `ZOHO_REGIONS` in [`custom_components/zoho_books/const.py`](../custom_components/zoho_books/const.py).

| Data center          | Zoho Books web app  | Zoho Accounts server (OAuth)    | Zoho API domain               |
| -------------------- | ------------------- | ------------------------------- | ----------------------------- |
| United States        | `books.zoho.com`    | `https://accounts.zoho.com`     | `https://www.zohoapis.com`    |
| Europe               | `books.zoho.eu`     | `https://accounts.zoho.eu`      | `https://www.zohoapis.eu`     |
| India                | `books.zoho.in`     | `https://accounts.zoho.in`      | `https://www.zohoapis.in`     |
| United Kingdom       | `books.zoho.uk`     | `https://accounts.zoho.uk`      | `https://www.zohoapis.uk`     |
| Australia            | `books.zoho.com.au` | `https://accounts.zoho.com.au`  | `https://www.zohoapis.com.au` |
| Canada               | `books.zoho.ca`     | `https://accounts.zohocloud.ca` | `https://www.zohoapis.ca`     |
| Japan                | `books.zoho.jp`     | `https://accounts.zoho.jp`      | `https://www.zohoapis.jp`     |
| Saudi Arabia         | `books.zoho.sa`     | `https://accounts.zoho.sa`      | `https://www.zohoapis.sa`     |
| United Arab Emirates | `books.zoho.ae`     | `https://accounts.zoho.ae`      | `https://www.zohoapis.ae`     |
| China                | `books.zoho.com.cn` | `https://accounts.zoho.com.cn`  | `https://www.zohoapis.com.cn` |

Notes:

- Canada uses a different Accounts server domain (`zohocloud.ca`) than its web app and API domains.
- At the time of review, the Zoho Books API introduction page lists nine data centers and does not list the United Kingdom.
- All Zoho Books API requests use the path prefix `/books/v3` on the API domain.
- When Zoho returns an `api_domain` in the token response, the integration uses that value instead of the default from the table.

## Zoho API Console

OAuth clients are created in the Zoho API Console on your data center's domain, for example `https://api-console.zoho.com/` for United States or `https://api-console.zoho.eu/` for Europe.

## Add or change a data center

1. Add or update the `ZohoRegionConfig` entry in `ZOHO_REGIONS` in `const.py`.
2. Update the table on this page.
3. Run the test suite as described in [development.md](development.md).
