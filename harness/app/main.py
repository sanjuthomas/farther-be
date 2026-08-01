from __future__ import annotations

import secrets
from pathlib import Path

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from app.auth import (
    build_authorize_redirect,
    create_pkce_pair,
    exchange_code_for_tokens,
    extract_roles_from_access_token,
    require_admin_session,
)
from app.checksum import CHECKSUM_ALGORITHM, sha256_file
from app.config import Settings, load_settings
from app.feed_generator import generate_zip
from app.webhook_client import post_feed_arrived

templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))


def create_app(settings: Settings | None = None) -> FastAPI:
    app_settings = settings or load_settings()
    app = FastAPI(title="Farther Feed Harness", version="0.1.0")
    app.add_middleware(
        SessionMiddleware,
        secret_key=app_settings.session_secret,
        same_site="lax",
        https_only=False,
    )
    app.state.settings = app_settings

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/", response_class=HTMLResponse)
    async def index(request: Request) -> HTMLResponse:
        session = request.session
        if not session.get("access_token"):
            return templates.TemplateResponse(
                request,
                "login.html",
                {"title": "Farther Feed Harness"},
            )
        return templates.TemplateResponse(
            request,
            "index.html",
            {
                "title": "Farther Feed Harness",
                "username": session.get("username", "admin"),
                "roles": session.get("roles", []),
                "result": None,
                "error": None,
            },
        )

    @app.get("/login")
    async def login(request: Request) -> RedirectResponse:
        settings = request.app.state.settings
        state = secrets.token_urlsafe(24)
        verifier, challenge = create_pkce_pair()
        request.session["oauth_state"] = state
        request.session["code_verifier"] = verifier
        return RedirectResponse(build_authorize_redirect(settings, state, challenge))

    @app.get("/auth/callback")
    async def auth_callback(request: Request, code: str | None = None, state: str | None = None):
        settings = request.app.state.settings
        expected_state = request.session.get("oauth_state")
        code_verifier = request.session.get("code_verifier")
        if not code or not state or state != expected_state or not code_verifier:
            return templates.TemplateResponse(
                request,
                "login.html",
                {"title": "Farther Feed Harness", "error": "Invalid OAuth callback state."},
                status_code=400,
            )

        token_payload = await exchange_code_for_tokens(settings, code, code_verifier)
        access_token = token_payload.get("access_token")
        if not access_token:
            return templates.TemplateResponse(
                request,
                "login.html",
                {"title": "Farther Feed Harness", "error": "No access token returned by Keycloak."},
                status_code=401,
            )

        roles = extract_roles_from_access_token(access_token)
        request.session.clear()
        request.session["access_token"] = access_token
        request.session["refresh_token"] = token_payload.get("refresh_token")
        request.session["id_token"] = token_payload.get("id_token")
        request.session["roles"] = roles
        request.session["username"] = "admin" if "admin" in roles else "user"
        return RedirectResponse("/", status_code=302)

    @app.post("/logout")
    async def logout(request: Request) -> RedirectResponse:
        settings = request.app.state.settings
        id_token = request.session.get("id_token")
        request.session.clear()
        if id_token:
            from urllib.parse import urlencode

            query = urlencode(
                {
                    "id_token_hint": id_token,
                    "post_logout_redirect_uri": settings.harness_public_base_url,
                }
            )
            return RedirectResponse(f"{settings.oidc_logout_url}?{query}", status_code=302)
        return RedirectResponse("/", status_code=302)

    @app.post("/generate", response_class=HTMLResponse)
    async def generate(request: Request, client_count: int = Form(...)) -> HTMLResponse:
        settings = request.app.state.settings
        session_user = require_admin_session(request)
        error = None
        result = None

        try:
            if client_count < 1 or client_count > 10_000:
                raise ValueError("Enter a client count between 1 and 10000.")

            generated = generate_zip(client_count, Path(settings.output_dir))
            checksum = sha256_file(generated.zip_path)
            absolute_path = str(generated.zip_path.resolve())
            response = await post_feed_arrived(
                settings.ingest_api_base_url,
                session_user["access_token"],
                absolute_path,
                checksum,
            )
            result = {
                "zip_path": absolute_path,
                "client_count": generated.client_count,
                "checksum": checksum,
                "checksum_algorithm": CHECKSUM_ALGORITHM,
                "webhook_status": response.status_code,
                "webhook_body": response.text,
            }
            if response.status_code >= 400:
                error = f"Webhook failed with HTTP {response.status_code}"
        except Exception as exc:  # noqa: BLE001 - surface to UI for harness
            error = str(exc)

        return templates.TemplateResponse(
            request,
            "index.html",
            {
                "title": "Farther Feed Harness",
                "username": session_user["username"],
                "roles": session_user["roles"],
                "result": result,
                "error": error,
            },
            status_code=400 if error and result is None else 200,
        )

    return app


app = create_app()
