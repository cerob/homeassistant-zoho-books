# Development

This repository uses [`uv`](https://docs.astral.sh/uv/) and targets Python 3.14, the Python version required by Home Assistant 2026.10 and later.

## Set up the environment

Create `.venv` and install the test, lint, and type-check dependencies:

```bash
uv sync
```

## Run checks

```bash
# Ruff linter and formatter checks
uv run ruff check .
uv run ruff format --check .

# Strict mypy type checking
uv run mypy custom_components/zoho_books tests

# Test suite with branch coverage
uv run pytest --cov=custom_components.zoho_books --cov-report=term-missing
```

## Run a test instance with Docker

Start a Home Assistant container that mounts the integration read-only and stores its configuration in `.ha-dev`:

```bash
mkdir -p .ha-dev

docker run -d \
  --name ha-dev \
  --stop-timeout 60 \
  -p 127.0.0.1:8123:8123 \
  --mount "type=bind,source=$PWD/.ha-dev,target=/config" \
  --mount "type=bind,source=$PWD/custom_components/zoho_books,target=/config/custom_components/zoho_books,readonly" \
  ghcr.io/home-assistant/home-assistant:stable
```

After changing the code, restart the container:

```bash
docker restart ha-dev
```

Follow the logs:

```bash
docker logs --tail 100 -f ha-dev
```

To get debug logs from the integration, add this to `.ha-dev/configuration.yaml` and restart:

```yaml
logger:
  default: info
  logs:
    custom_components.zoho_books: debug
```

## Related documentation

- [extending.md](extending.md): how to add sensors and Zoho Books modules.
- [technical-reference.md](technical-reference.md): entities, calculations, and authentication details.
- [api-usage.md](api-usage.md): API request budget and Zoho limits.
- [data-centers.md](data-centers.md): supported Zoho data centers and endpoints.
