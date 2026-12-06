.PHONY: install install-browser anon headed-anon headed-all smoke read api app write all lint doctor login clean

# One suite, many tenants:  JIRA_ENV=staging make read
ENV ?=
ENV_PREFIX = $(if $(ENV),JIRA_ENV=$(ENV),)

# No Playwright browser download: the suite drives your installed Google Chrome.
install:
	uv sync

# Optional escape hatch for machines without Chrome (CI images, bare containers).
install-browser:
	uv run playwright install chromium

# Headed runs: watch the real Chrome window drive itself.
# Equivalent to prefixing any pytest command with JIRA_HEADLESS=0.
headed-anon:
	$(ENV_PREFIX) JIRA_HEADLESS=0 JIRA_SLOW_MO=120 uv run pytest -m anon -v

headed-all:
	$(ENV_PREFIX) JIRA_HEADLESS=0 JIRA_SLOW_MO=120 uv run pytest -v

anon:
	$(ENV_PREFIX) uv run pytest -m anon -v

smoke:
	$(ENV_PREFIX) uv run pytest -m smoke -v

read:
	$(ENV_PREFIX) uv run pytest -m "auth and read" -v

api:
	$(ENV_PREFIX) uv run pytest -m api -v

app:
	$(ENV_PREFIX) uv run pytest -m app -v

write:
	$(ENV_PREFIX) JIRA_ALLOW_WRITE=1 uv run pytest -m write -v

# Unattended-safe sweep: read-only layers only, no mutations.
all:
	$(ENV_PREFIX) uv run pytest -v

lint:
	uv run ruff check .
	uv run pytest --collect-only -q

login:
	uv run python scripts/login.py

doctor:
	$(ENV_PREFIX) uv run python scripts/doctor.py

clean:
	rm -rf artifacts .auth/traces .auth/video .pytest_cache .ruff_cache
