"""Static self-check for the production compose + hardened images (WP0B).

Read-only: it parses ``infra/docker-compose.prod.yml`` and the two Dockerfiles
and asserts the production contract. It never talks to Docker and never
reads a secret file.

Usage:
    python scripts/check_prod_config.py
Exit code 0 = all checks pass, 1 = at least one FAIL (printed).
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

try:
    import yaml
except ModuleNotFoundError:  # pragma: no cover - environment guard
    print("FAIL: PyYAML is required (pip install pyyaml)")
    raise SystemExit(1)

ROOT = Path(__file__).resolve().parents[1]
COMPOSE = ROOT / "infra" / "docker-compose.prod.yml"
API_DOCKERFILE = ROOT / "infra" / "docker" / "api.Dockerfile"
WEB_DOCKERFILE = ROOT / "infra" / "docker" / "web.Dockerfile"
NGINX_CONF = ROOT / "infra" / "docker" / "nginx.conf"
WEB_ENTRYPOINT = ROOT / "infra" / "docker" / "web-entrypoint.sh"

REQUIRED_VAR = re.compile(r"^\$\{[A-Z0-9_]+:\?.+\}$")
# Only checked against values that are actually assigned to a variable - never
# against the raw file text, so a comment mentioning one of these words does
# not trip the check.
FORBIDDEN_LITERAL = ("devpassword", "changeme", "password123")

failures: list[str] = []


def check(condition: bool, message: str) -> None:
    if not condition:
        failures.append(message)


def read(path: Path) -> str:
    """Read a file, reporting a missing one as a failure instead of raising."""

    if not path.exists():
        failures.append(f"{path.relative_to(ROOT)} does not exist")
        return ""
    return path.read_text(encoding="utf-8")


def dockerfile_stages(text: str) -> dict[str, str]:
    """Map stage name -> the Dockerfile text of that stage."""

    stages: dict[str, str] = {}
    name: str | None = None
    body: list[str] = []
    for line in text.splitlines():
        match = re.match(r"^FROM\s+\S+\s+AS\s+(\S+)\s*$", line, re.IGNORECASE)
        if match:
            if name is not None:
                stages[name] = "\n".join(body)
            name = match.group(1)
            body = []
            continue
        if re.match(r"^FROM\s", line, re.IGNORECASE):
            if name is not None:
                stages[name] = "\n".join(body)
            name = None
            body = []
            continue
        body.append(line)
    if name is not None:
        stages[name] = "\n".join(body)
    return stages


def required_env(service: dict, key: str) -> None:
    value = service.get("environment", {}).get(key)
    check(
        isinstance(value, str) and bool(REQUIRED_VAR.match(value)),
        f"service {service.get('_name')}: {key} must use ${{VAR:?message}} (got {value!r})",
    )


def main() -> int:
    # --- compose file exists and parses ---------------------------------
    if COMPOSE.exists():
        compose_text = COMPOSE.read_text(encoding="utf-8")
        compose = yaml.safe_load(compose_text) or {}
    else:
        # Keep running so a RED run reports *every* missing contract instead
        # of only the first one.
        compose_text = ""
        compose = {}
        failures.append(f"{COMPOSE.relative_to(ROOT)} does not exist")
    services = compose.get("services", {})

    for name, service in services.items():
        service["_name"] = name

    # --- service set ----------------------------------------------------
    check(
        set(services) == {"db", "migrate", "api", "scheduler", "smoke", "web"},
        "service set must be exactly db/migrate/api/scheduler/smoke/web "
        f"(got {sorted(services)})",
    )
    check(
        "alert-collector" not in services,
        "the local alert-collector must not be part of the production stack",
    )
    # Targeted: no *service* may be a collector, rather than forbidding the
    # word anywhere in the file (a comment may legitimately mention it).
    check(
        not [name for name in services if "collector" in name],
        "no service in the production stack may be a collector",
    )

    db = services.get("db", {})
    migrate = services.get("migrate", {})
    api = services.get("api", {})
    scheduler = services.get("scheduler", {})
    web = services.get("web", {})

    # --- no published host ports, api internal only ----------------------
    for name, service in (("db", db), ("api", api), ("scheduler", scheduler),
                          ("web", web)):
        check(
            "ports" not in service,
            f"service {name} must not publish a host port (the platform proxy "
            "reaches the service on the compose network)",
        )
    check(
        "8000" in [str(p) for p in api.get("expose", [])],
        "api must expose 8000 internally",
    )
    check(
        "80" in [str(p) for p in web.get("expose", [])],
        "web must expose 80 for the platform proxy",
    )

    # --- required env, no demo defaults ---------------------------------
    for key in ("DATABASE_URL", "LLM_PROVIDER", "LLM_MODEL", "LLM_API_KEY",
                "INGEST_API_KEY", "OPERATOR_API_KEY"):
        required_env(api, key)
    required_env(migrate, "DATABASE_URL")
    required_env(scheduler, "OPERATOR_API_KEY")
    for key in ("DASHBOARD_BASIC_AUTH_USER", "DASHBOARD_BASIC_AUTH_PASSWORD"):
        required_env(web, key)
    for key in ("POSTGRES_DB", "POSTGRES_USER", "POSTGRES_PASSWORD"):
        required_env(db, key)

    # Alerting: the Telegram group is the primary destination, so the bot
    # token and the chat id are mandatory on both services that build the
    # production Settings. The webhook stays optional.
    for service in (api, migrate):
        for key in ("ALERT_TELEGRAM_BOT_TOKEN", "ALERT_TELEGRAM_CHAT_ID"):
            required_env(service, key)
        webhook = str(service.get("environment", {}).get("ALERT_WEBHOOK_URL", ""))
        check(
            webhook == "" or webhook.startswith("${"),
            f"service {service.get('_name')}: ALERT_WEBHOOK_URL must stay "
            f"optional (got {webhook!r})",
        )

    # Ticket configuration is optional by default but must pass through to both
    # services that construct production Settings.
    for service in (api, migrate):
        environment = service.get("environment", {})
        provider = str(environment.get("TICKET_PROVIDER", ""))
        check(
            provider == "${TICKET_PROVIDER:-none}",
            f"service {service.get('_name')}: TICKET_PROVIDER must default to none",
        )
        for key in (
            "TICKET_WEBHOOK_URL",
            "TICKET_WEBHOOK_AUTH_HEADER",
            "TICKET_WEBHOOK_AUTH_VALUE",
            "TICKET_INCIDENT_BASE_URL",
        ):
            value = str(environment.get(key, ""))
            check(
                value.startswith("${") and value.endswith(":-}"),
                f"service {service.get('_name')}: {key} must stay optional",
            )
        check(
            str(environment.get("TICKET_TIMEOUT_SECONDS", ""))
            == "${TICKET_TIMEOUT_SECONDS:-5}",
            f"service {service.get('_name')}: TICKET_TIMEOUT_SECONDS must default to 5",
        )

    # The installed package does not live next to the migration scripts, so
    # the readiness check needs the absolute path.
    for service in (api, migrate):
        location = str(service.get("environment", {}).get("ALEMBIC_SCRIPT_LOCATION", ""))
        check(
            location.startswith("/"),
            f"service {service.get('_name')}: ALEMBIC_SCRIPT_LOCATION must be an "
            f"absolute path (got {location!r})",
        )

    check(
        api.get("environment", {}).get("APP_ENV") == "production",
        "api must run with APP_ENV=production",
    )
    check(
        str(api.get("environment", {}).get("INVESTIGATION_AUTO_TRIGGER")).lower()
        == "true",
        "api must run with INVESTIGATION_AUTO_TRIGGER=true in production",
    )
    check(
        str(migrate.get("environment", {}).get("APP_ENV")).lower() == "production",
        "migrate must run with APP_ENV=production",
    )

    # A hard-coded mock provider would defeat the production validator, so the
    # provider/model variables must be required variables, never literals.
    for service, key in ((api, "LLM_PROVIDER"), (api, "LLM_MODEL"),
                         (migrate, "LLM_PROVIDER"), (migrate, "LLM_MODEL")):
        value = str(service.get("environment", {}).get(key, ""))
        check(
            REQUIRED_VAR.match(value) is not None,
            f"service {service.get('_name')}: {key} must be a required variable, "
            f"never a literal (got {value!r})",
        )

    # Demo credentials are checked against the values actually assigned to a
    # variable, not against the raw file text: a comment may mention them.
    for name, service in services.items():
        for key, value in (service.get("environment") or {}).items():
            if not isinstance(value, str):
                continue
            for literal in FORBIDDEN_LITERAL:
                check(
                    literal not in value.lower(),
                    f"service {name}: {key} must not contain the demo literal "
                    f"{literal!r}",
                )

    # --- dependency gates -----------------------------------------------
    check(
        api.get("depends_on", {}).get("migrate", {}).get("condition")
        == "service_completed_successfully",
        "api must wait for migrate to complete successfully",
    )
    check(
        migrate.get("depends_on", {}).get("db", {}).get("condition")
        == "service_healthy",
        "migrate must wait for a healthy db",
    )
    check(
        scheduler.get("depends_on", {}).get("api", {}).get("condition")
        == "service_healthy",
        "scheduler must wait for a healthy api",
    )
    check(
        "/health/ready" in str(api.get("healthcheck", {}).get("test", "")),
        "api healthcheck must probe /health/ready",
    )
    check(
        "/healthz" in str(web.get("healthcheck", {}).get("test", "")),
        "web healthcheck must probe /healthz",
    )

    # --- restart policies, persistence ----------------------------------
    for name, service in (("db", db), ("api", api), ("scheduler", scheduler),
                          ("web", web)):
        check(
            service.get("restart") == "unless-stopped",
            f"service {name} must use restart: unless-stopped",
        )
    check(
        migrate.get("restart") in ("no", '"no"', False),
        "migrate is a one-shot job and must not restart",
    )
    check(
        bool(db.get("volumes")),
        "db must use a persistent volume",
    )

    # --- external network -----------------------------------------------
    networks = compose.get("networks", {})
    external = [
        name for name, spec in networks.items()
        if isinstance(spec, dict) and spec.get("external")
    ]
    check(
        bool(external),
        "the compose file must declare an external network",
    )
    for name in external:
        spec = networks[name]
        check(
            "INVESTIGATOR_NETWORK_NAME" in str(spec.get("name", "")),
            f"external network {name} must be named from INVESTIGATOR_NETWORK_NAME",
        )
        check(
            name in api.get("networks", {}),
            f"api must join the external network {name}",
        )
        check(
            name not in db.get("networks", []),
            f"db must not join the external network {name}",
        )

    # --- API image: runtime only, non-root -------------------------------
    api_dockerfile = read(API_DOCKERFILE)
    api_stages = dockerfile_stages(api_dockerfile)
    check(
        "runtime" in api_stages,
        "api.Dockerfile must declare a `runtime` stage",
    )
    check(
        api.get("build", {}).get("target") == "runtime",
        "the production compose must build the api `runtime` stage",
    )
    runtime = api_stages.get("runtime", "")
    check("[dev]" not in runtime, "the api runtime stage must not install the dev extra")
    for banned in ("tests", "eval", "scenarios", "packages"):
        check(
            not re.search(rf"^COPY\s+.*\b{banned}\b", runtime, re.M),
            f"the api runtime stage must not COPY {banned}/ into the image",
        )
    check(
        re.search(r"^USER\s+(?!root)\S+", runtime, re.M) is not None,
        "the api runtime stage must run as a non-root user",
    )
    check(
        re.search(
            r"^RUN\s+.*(?:install\s+-d[^\n]*-o\s+app[^\n]*-g\s+app|"
            r"mkdir[^\n]*/var/lib/investigator-smoke[^\n]*&&[^\n]*chown[^\n]*app:app)"
            r"[^\n]*/var/lib/investigator-smoke",
            runtime,
            re.M,
        )
        is not None,
        "the api runtime stage must create /var/lib/investigator-smoke owned by app",
    )
    check(
        "alembic" in runtime and "migrations" in runtime,
        "the api runtime stage must ship the Alembic migration assets",
    )
    check(
        "run_scheduler" in runtime and "run_smoke" in runtime,
        "the api runtime stage must ship the scheduler and smoke runner scripts",
    )
    scripts_copies = re.findall(r"^COPY\s+([^\n]*scripts[^\n]*)$", runtime, re.M)
    allowed_scripts = {
        "scripts/run_scheduler.py",
        "scripts/run_smoke.py",
        "scripts/__init__.py",
    }
    copied_scripts = {
        token
        for line in scripts_copies
        for token in line.split()
        if token.startswith("scripts/")
    }
    check(
        copied_scripts == allowed_scripts,
        "the api runtime stage must ship exactly run_scheduler.py, "
        "run_smoke.py, and scripts/__init__.py from scripts/ "
        f"(found {sorted(copied_scripts)})",
    )

    # --- web image: non-root + basic auth entrypoint ---------------------
    web_dockerfile = read(WEB_DOCKERFILE)
    web_stages = dockerfile_stages(web_dockerfile)
    check(
        "prod" in web_stages,
        "web.Dockerfile must declare a `prod` stage",
    )
    check(
        web.get("build", {}).get("target") == "prod",
        "the production compose must build the web `prod` stage",
    )
    prod = web_stages.get("prod", "")
    check(
        re.search(r"^USER\s+(?!root)\S+", prod, re.M) is not None,
        "the web prod stage must run as a non-root user",
    )
    check(
        "web-entrypoint.sh" in prod,
        "the web prod stage must use the dashboard auth entrypoint",
    )
    check(
        "nginx.conf" in prod,
        "the web prod stage must install the hardened nginx config",
    )
    # The entrypoint hashes the dashboard password at startup; the base image
    # ships no hashing tool, so it must be installed explicitly and asserted
    # at build time.
    check(
        re.search(r"^RUN\s+apk add[^\n]*openssl", prod, re.M) is not None,
        "the web prod stage must install openssl explicitly (apk add)",
    )
    check(
        re.search(r"command -v openssl", prod) is not None,
        "the web prod stage must assert at build time that openssl is available",
    )

    # --- nginx: auth everywhere except /healthz --------------------------
    nginx_text = read(NGINX_CONF)
    check(
        "auth_basic" in nginx_text,
        "nginx config must enable auth_basic",
    )
    check(
        re.search(r"location\s*=\s*/healthz\s*\{[^}]*auth_basic\s+off", nginx_text, re.S)
        is not None,
        "the /healthz location must disable basic auth",
    )
    check(
        "include /tmp/nginx-auth/*.conf;" in nginx_text,
        "nginx config must include the generated auth snippet",
    )
    check(
        len(re.findall(r"auth_basic\s+off", nginx_text)) == 1,
        "only /healthz may be served without basic auth",
    )
    check(
        "resolver" in nginx_text,
        "nginx config must resolve the api upstream at request time",
    )
    check(
        "try_files $uri =404;" in nginx_text,
        "missing hashed assets must stay 404",
    )
    for ingest_path in (
        "/api/v1/telemetry/logs",
        "/api/v1/telemetry/metrics",
        "/api/v1/deployments",
    ):
        ingest_location = re.search(
            rf"location\s*=\s*{re.escape(ingest_path)}\s*\{{(.*?)\n    \}}",
            nginx_text,
            re.S,
        )
        check(
            ingest_location is not None,
            f"nginx must declare an exact internal-only ingest location for {ingest_path}",
        )
        if ingest_location is not None:
            check(
                re.search(
                    r"if\s*\(\$request_method\s*=\s*POST\)\s*\{\s*return\s+404;\s*\}",
                    ingest_location.group(1),
                    re.S,
                )
                is not None,
                f"public proxy must reject POST {ingest_path}",
            )

    # --- entrypoint: fail closed, never log the credential ----------------
    entry_text = read(WEB_ENTRYPOINT)
    check(
        "DASHBOARD_BASIC_AUTH_USER" in entry_text
        and "DASHBOARD_BASIC_AUTH_PASSWORD" in entry_text,
        "the entrypoint must read both dashboard credentials from the environment",
    )
    check(
        "exit 1" in entry_text,
        "the entrypoint must exit non-zero when a credential is missing",
    )
    check(
        re.search(r"AUTH_USER.*\[!A-Za-z0-9\._~\-\]", entry_text, re.S) is not None,
        "the entrypoint must reject an unsafe dashboard username",
    )
    check(
        not re.search(r"echo[^\n]*\$DASHBOARD_BASIC_AUTH_PASSWORD", entry_text),
        "the entrypoint must never print the dashboard password",
    )

    # --- operator key injection seam (dashboard -> API mutations) ---------
    # The browser never sees the operator credential: the trusted nginx
    # container injects X-Operator-Key into every proxied /api/ request.
    required_env(web, "OPERATOR_API_KEY")

    check(
        "OPERATOR_API_KEY" in entry_text,
        "the entrypoint must read OPERATOR_API_KEY from the environment",
    )
    check(
        re.search(r"OPERATOR_API_KEY.*wc\s+-c", entry_text) is not None,
        "the entrypoint must measure the operator key length",
    )
    check(
        re.search(r"-lt\s*32", entry_text) is not None,
        "the entrypoint must reject an operator key shorter than 32 characters",
    )
    check(
        re.search(r"\[!A-Za-z0-9\._~\-\]", entry_text) is not None,
        "the entrypoint must reject an operator key outside [A-Za-z0-9._~-]",
    )
    check(
        not re.search(r"echo[^\n]*\$OPERATOR_API_KEY", entry_text),
        "the entrypoint must never print the operator key",
    )
    check(
        re.search(r"umask\s+077", entry_text) is not None,
        "the entrypoint must write the snippet with restrictive permissions",
    )
    check(
        re.search(r"chmod\s+0?700", entry_text) is not None,
        "the entrypoint must create the snippet directory with mode 0700",
    )
    check(
        re.search(r"chmod\s+0?600", entry_text) is not None,
        "the entrypoint must write the operator snippet with mode 0600",
    )

    # The nginx config must include the operator snippet *inside* the /api/
    # location, through a wildcard so the local stage (no snippet) still
    # starts. The header itself must come from the generated snippet, never
    # from a literal in this file (a comment may name the header).
    api_location = re.search(
        r"location\s+/api/\s*\{(.*?)\n    \}", nginx_text, re.S
    )
    check(
        api_location is not None,
        "nginx config must declare the /api/ location",
    )
    if api_location is not None:
        block = api_location.group(1)
        check(
            re.search(r"include\s+/tmp/nginx-auth/\*\.snippet\s*;", block) is not None,
            "the /api/ location must include the operator proxy snippet "
            "(wildcard, so a missing file stays safe)",
        )
        check(
            re.search(r"proxy_set_header\s+X-Operator-Key", block) is None,
            "the /api/ location must not hard-code the X-Operator-Key header",
        )
    check(
        re.search(r"proxy_set_header\s+X-Operator-Key", nginx_text) is None,
        "the nginx config must not set the operator header itself; it comes "
        "from the generated snippet",
    )
    check(
        re.search(r"include\s+/tmp/nginx-auth/\*\.conf\s*;", nginx_text) is not None,
        "the server level must keep the wildcard basic-auth include",
    )

    if failures:
        print(f"FAIL: {len(failures)} production-config check(s) failed")
        for item in failures:
            print(f"  - {item}")
        return 1
    print("OK: production compose + image checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
