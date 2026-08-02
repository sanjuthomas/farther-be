# Keycloak

Identity provider for the local stack. Realm export: [`realm-export.json`](realm-export.json).

| | |
|---|---|
| URL | http://localhost:8083 |
| Realm | `farther` |
| Admin console | http://localhost:8083 (Keycloak admin UI) |
| App login user | `admin` / `admin` (realm role `admin`) |

## Clients

| Client | Grant | Used by |
|---|---|---|
| `harness` | Authorization Code + PKCE (password grant enabled for local smoke only) | Harness UI + token automation |
| `ops-console` | Authorization Code + PKCE | Ops Console UI / API |
| `portfolio-ui` | Authorization Code + PKCE | Portfolio UI (`http://localhost:8095`) |
| (resource server) | JWT validation via issuer | `ingest-api` |

## Notes

- Public issuer for browsers and harness token refresh: `http://localhost:8083/realms/farther`
- Inside Docker, JWKS may be fetched via `http://keycloak:8080/...`
- Only realm role `admin` may call the ingest webhook and use the ops APIs
