# farther-be

Iteration 1: generate a client-portfolio feed zip (harness) and notify a JWT-secured webhook (`ingest-api`) via Keycloak.

## Quick start

```bash
docker compose up --build
```

| URL | Service |
|---|---|
| http://localhost:8081 | Harness UI |
| http://localhost:8080/actuator/health | ingest-api health |
| http://localhost:8083 | Keycloak |

**Login:** `admin` / `admin` (realm role `admin`)

Flow: login → enter `N` → harness writes `/tmp/client-portfolio-{UTC}.zip` → POSTs webhook to ingest-api with absolute path + SHA-256 checksum.

## Local tests

```bash
# ingest-api
cd ingest-api && mvn verify

# harness
cd harness && python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pytest
```

Coverage gate: **≥ 80%** for both apps.

See [AGENTS.md](AGENTS.md) for contracts and scope boundaries.
