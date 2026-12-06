# Extending `homeassistant-zoho-books`

`homeassistant-zoho-books` is structured so you can add new sensors or whole Zoho Books API v3 modules without touching OAuth token management, HTTP retry logic, or coordinator scheduling.

## Architecture Overview

Data flows through four small layers in `custom_components/zoho_books/`:

1. **`api.py` (`ZohoBooksClient`)**: Sends authenticated GET requests with `Authorization: Zoho-oauthtoken <token>`, injects `organization_id`, handles single-retry token refresh on HTTP 401, and unrolls Zoho's `page_context` pagination via `async_list_all()`.
2. **`models.py`**: Frozen dataclasses holding parsed, base-currency-normalized data for each module, stored in `ZohoBooksSnapshot.sections`.
3. **`collectors.py` (`COLLECTOR_REGISTRY`)**: Independent async functions, one per Zoho Books domain (`invoices`, `bills`, `banking`, `expenses`, `contacts`). `ZohoBooksDataUpdateCoordinator` runs every enabled collector behind an `asyncio.Semaphore(3)` and isolates `ZohoBooksScopeError` per module.
4. **`sensor.py` (`ORGANIZATION_SENSORS` / `BANK_ACCOUNT_SENSORS`)**: Declarative `SensorEntityDescription` tuples that extract values, units, and attributes from `ZohoBooksSnapshot`.

---

## Recipe 1: Add a Sensor to an Existing Module

Suppose you want an `unbilled_expenses_count` sensor alongside the existing `unbilled_expenses` monetary sensor. `ExpensesSnapshot` in `models.py` already collects `unbilled_count`.

### 1. Declare the sensor in `sensor.py`

Append a `ZohoBooksSensorEntityDescription` entry to `ORGANIZATION_SENSORS` in `custom_components/zoho_books/sensor.py`:

```python
ZohoBooksSensorEntityDescription(
    key="unbilled_expenses_count",
    translation_key="unbilled_expenses_count",
    module=MODULE_EXPENSES,
    state_class=SensorStateClass.MEASUREMENT,
    entity_registry_enabled_default=False,
    value_fn=lambda snap: snap.expenses.unbilled_count if snap.expenses else None,
)
```

Rules worth keeping in mind for Home Assistant Core compliance:

- Monetary balances (`device_class=SensorDeviceClass.MONETARY`) must use `state_class=SensorStateClass.TOTAL` and an ISO 4217 currency code via `unit_fn=_org_currency`. Using `SensorStateClass.MEASUREMENT` with `MONETARY` triggers warnings in Home Assistant.
- Integer counts (`unpaid_invoices_count`, `open_bills_count`) use `state_class=SensorStateClass.MEASUREMENT` with no `device_class` and no arbitrary string unit.
- Set `entity_registry_enabled_default=False` for secondary or niche metrics so newly added organizations stay uncluttered by default.

### 2. Add translations and an icon

Add matching keys under `entity.sensor` in:

- `custom_components/zoho_books/strings.json`
- `custom_components/zoho_books/translations/en.json`
- `custom_components/zoho_books/icons.json` (must be lowercase `mdi:...`)

`tests/test_config_flow.py::test_translations_and_icons_parity` verifies automatically that all three files stay in sync with `ORGANIZATION_SENSORS` and `BANK_ACCOUNT_SENSORS`.

---

## Recipe 2: Add a New Zoho Books Module

Suppose you want to track open **Estimates** (`GET /books/v3/estimates`, OAuth scope `ZohoBooks.estimates.READ`).

### 1. Define module and scope constants in `const.py`

```python
MODULE_ESTIMATES: Final = "estimates"
SCOPE_ESTIMATES_READ: Final = "ZohoBooks.estimates.READ"
```

Add `MODULE_ESTIMATES` to `ALL_MODULES` (and `DEFAULT_ENABLED_MODULES` if you want it polled out of the box), and add `SCOPE_ESTIMATES_READ` to `OAUTH_SCOPES`.

Also add the label for `estimates` under `selector.enabled_modules.options` in `strings.json` and `translations/en.json` so it appears in the integration's **Configure** dialog.

### 2. Define a frozen snapshot dataclass in `models.py`

```python
@dataclass(frozen=True, kw_only=True)
class EstimatesSnapshot:
    """Aggregated open estimates in base currency."""

    sent_total: Decimal
    sent_count: int
```

Because `ZohoBooksSnapshot` stores collector outputs in a generic `sections` map and exposes `snapshot.get_section(module_key, ExpectedType)`, you do not need to modify `coordinator.py`. Optionally add a convenience property on `ZohoBooksSnapshot`:

```python
@property
def estimates(self) -> EstimatesSnapshot | None:
    """Return estimates snapshot when collected."""
    return self.get_section(MODULE_ESTIMATES, EstimatesSnapshot)
```

### 3. Register a collector in `collectors.py`

Write an async collector function using `to_base_currency` so multi-currency organizations are handled accurately:

```python
async def async_collect_estimates(
    client: ZohoBooksClient,
    organization: OrganizationSummary,
    now: datetime,
) -> EstimatesSnapshot:
    """Collect sent (open) customer estimates."""
    del now
    rows = await client.async_list_all(
        "/estimates",
        "estimates",
        params={"filter_by": "Status.Sent"},
    )
    total = Decimal("0")
    for row in rows:
        total += to_base_currency(
            row,
            amount_field="total",
            bcy_field="bcy_total",
            organization=organization,
        )
    return EstimatesSnapshot(
        sent_total=quantize_currency(total, organization.price_precision),
        sent_count=len(rows),
    )
```

Then append a `ModuleCollector` entry to `COLLECTOR_REGISTRY`:

```python
ModuleCollector(
    key=MODULE_ESTIMATES,
    required_scope=SCOPE_ESTIMATES_READ,
    enabled_by_default=True,
    collect=async_collect_estimates,
)
```

Because `ZohoBooksDataUpdateCoordinator` iterates over `COLLECTOR_REGISTRY`:

- Your collector automatically respects the `asyncio.Semaphore(3)` concurrency cap.
- Users can toggle `estimates` on or off from the Home Assistant UI (**Configure** button).
- Existing users whose OAuth tokens do not yet include `ZohoBooks.estimates.READ` will not break: the coordinator catches `ZohoBooksScopeError` on `/estimates`, logs a single clear warning naming `ZohoBooks.estimates.READ`, marks only the `estimates` sensors unavailable, and keeps all other modules running.

### 4. Add sensor descriptions and tests

Add `ZohoBooksSensorEntityDescription` entries in `sensor.py`, update `strings.json`, `translations/en.json`, and `icons.json`, and add mock `/estimates` responses in `tests/conftest.py`.

Run the full verification suite before committing:

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy custom_components/zoho_books tests
uv run pytest --cov=custom_components.zoho_books --cov-report=term-missing
```
