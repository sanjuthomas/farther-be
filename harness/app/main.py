from __future__ import annotations

import asyncio
import json
import secrets
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from app.auth import (
    build_authorize_redirect,
    create_pkce_pair,
    ensure_fresh_admin_session,
    exchange_code_for_tokens,
    extract_roles_from_access_token,
    require_admin_session,
)
from app.checksum import CHECKSUM_ALGORITHM, sha256_file
from app.config import Settings, load_settings
from app.evals import GOLDEN_CASES, EvalRunner
from app.evals.cases import all_labels, cases_for_section
from app.feed_generator import generate_zip
from app.health import check_dependencies
from app.landing_upload import save_zip_to_landing
from app.load_runner import LoadTestRunner
from app.stress_runner import StressTestRunner
from app.webhook_client import post_feed_arrived

templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))


def _index_context(
    settings: Settings,
    *,
    username: str,
    roles: list,
    result=None,
    error=None,
    upload_result=None,
    upload_error=None,
) -> dict:
    return {
        "title": "Farther Feed Harness",
        "username": username,
        "roles": roles,
        "result": result,
        "error": error,
        "upload_result": upload_result,
        "upload_error": upload_error,
        "eval_cases": [
            {
                "case_id": case.case_id,
                "name": case.name,
                "description": case.description,
                "section": case.section,
                "labels": list(case.labels),
            }
            for case in GOLDEN_CASES
        ],
        "integration_labels": all_labels(section="integration"),
        "dlq_labels": all_labels(section="dlq"),
        "health_ui_links": settings.health_ui_links(),
    }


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

    @app.get("/api/dependencies/health")
    async def dependencies_health(request: Request) -> dict:
        require_admin_session(request)
        return await check_dependencies(request.app.state.settings)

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
            _index_context(
                request.app.state.settings,
                username=session.get("username", "admin"),
                roles=session.get("roles", []),
            ),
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
        request.session.clear()
        from urllib.parse import urlencode

        # Match ops-console / portfolio-ui: client_id + trailing-slash redirect so
        # Keycloak's post.logout.redirect.uris pattern (http://localhost:8081/*) accepts it
        # and shows the logout confirmation UI.
        query = urlencode(
            {
                "client_id": settings.keycloak_client_id,
                "post_logout_redirect_uri": f"{settings.harness_public_base_url.rstrip('/')}/",
            }
        )
        return RedirectResponse(f"{settings.oidc_logout_url}?{query}", status_code=302)

    @app.post("/generate", response_class=HTMLResponse)
    async def generate(request: Request, client_count: int = Form(...)) -> HTMLResponse:
        settings = request.app.state.settings
        error = None
        result = None
        session_user = {
            "username": request.session.get("username", "admin"),
            "roles": request.session.get("roles") or [],
        }

        try:
            session_user = await ensure_fresh_admin_session(
                request,
                settings,
                force_refresh=True,
            )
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
        except HTTPException as exc:
            error = str(exc.detail)
        except Exception as exc:
            error = str(exc)

        if not request.session.get("access_token"):
            return RedirectResponse("/login", status_code=302)

        return templates.TemplateResponse(
            request,
            "index.html",
            _index_context(
                request.app.state.settings,
                username=session_user["username"],
                roles=session_user["roles"],
                result=result,
                error=error,
            ),
            status_code=400 if error and result is None else 200,
        )

    @app.post("/upload", response_class=HTMLResponse)
    async def upload(
        request: Request,
        zip_file: Annotated[UploadFile, File()],
    ) -> HTMLResponse:
        settings = request.app.state.settings
        upload_error = None
        upload_result = None
        session_user = {
            "username": request.session.get("username", "admin"),
            "roles": request.session.get("roles") or [],
        }

        try:
            session_user = await ensure_fresh_admin_session(
                request,
                settings,
                force_refresh=True,
            )
            original_filename = zip_file.filename
            saved = await save_zip_to_landing(zip_file, Path(settings.output_dir))
            checksum = sha256_file(saved)
            absolute_path = str(saved.resolve())
            response = await post_feed_arrived(
                settings.ingest_api_base_url,
                session_user["access_token"],
                absolute_path,
                checksum,
            )
            upload_result = {
                "zip_path": absolute_path,
                "original_filename": original_filename,
                "checksum": checksum,
                "checksum_algorithm": CHECKSUM_ALGORITHM,
                "webhook_status": response.status_code,
                "webhook_body": response.text,
            }
            if response.status_code >= 400:
                upload_error = f"Webhook failed with HTTP {response.status_code}"
        except HTTPException as exc:
            upload_error = str(exc.detail)
        except Exception as exc:
            upload_error = str(exc)

        if not request.session.get("access_token"):
            return RedirectResponse("/login", status_code=302)

        return templates.TemplateResponse(
            request,
            "index.html",
            _index_context(
                request.app.state.settings,
                username=session_user["username"],
                roles=session_user["roles"],
                upload_result=upload_result,
                upload_error=upload_error,
            ),
            status_code=400 if upload_error and upload_result is None else 200,
        )

    @app.get("/evals/run")
    async def run_evals(request: Request, section: str = "integration") -> StreamingResponse:
        settings = request.app.state.settings
        suite_section = (section or "integration").strip().lower()
        if suite_section not in {"integration", "dlq"}:
            suite_section = "integration"
        cases = cases_for_section(suite_section)

        async def event_stream():
            try:
                session_user = await ensure_fresh_admin_session(
                    request,
                    settings,
                    force_refresh=True,
                )
            except HTTPException as exc:
                payload = {
                    "type": "log",
                    "timestamp": "",
                    "payload": {
                        "message": (
                            f"AUTH ERROR: {exc.detail}. Log out and log in again, then retry."
                        )
                    },
                }
                yield f"event: log\ndata: {json.dumps(payload)}\n\n"
                done = {
                    "type": "done",
                    "timestamp": "",
                    "payload": {"auth_error": True, "detail": str(exc.detail)},
                }
                yield f"event: done\ndata: {json.dumps(done)}\n\n"
                return

            runner = EvalRunner(
                access_token=session_user["access_token"],
                ingest_api_base_url=settings.ingest_api_base_url,
                output_dir=Path(settings.output_dir),
                portfolio_database_url=settings.portfolio_database_url or None,
                ops_database_url=settings.ops_database_url or None,
                ops_console_base_url=settings.ops_console_base_url or None,
                cases=cases,
            )
            async for event in runner.run():
                data = json.dumps(event.to_dict())
                yield f"event: {event.type}\ndata: {data}\n\n"
                await asyncio.sleep(0)

        return StreamingResponse(
            event_stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.get("/load/run")
    async def run_load(request: Request, client_count: int = 100) -> StreamingResponse:
        settings = request.app.state.settings

        async def event_stream():
            try:
                session_user = await ensure_fresh_admin_session(
                    request,
                    settings,
                    force_refresh=True,
                )
            except HTTPException as exc:
                payload = {
                    "type": "log",
                    "timestamp": "",
                    "payload": {
                        "message": (
                            f"AUTH ERROR: {exc.detail}. Log out and log in again, then retry."
                        )
                    },
                }
                yield f"event: log\ndata: {json.dumps(payload)}\n\n"
                done = {
                    "type": "done",
                    "timestamp": "",
                    "payload": {"auth_error": True, "detail": str(exc.detail)},
                }
                yield f"event: done\ndata: {json.dumps(done)}\n\n"
                return

            if not settings.portfolio_database_url:
                payload = {
                    "type": "log",
                    "timestamp": "",
                    "payload": {"message": "LOAD FAILED: PORTFOLIO_DATABASE_URL not configured"},
                }
                yield f"event: log\ndata: {json.dumps(payload)}\n\n"
                yield (
                    "event: done\ndata: "
                    + json.dumps(
                        {
                            "type": "done",
                            "timestamp": "",
                            "payload": {"ok": False, "error": "missing portfolio DSN"},
                        }
                    )
                    + "\n\n"
                )
                return

            try:
                runner = LoadTestRunner(
                    access_token=session_user["access_token"],
                    ingest_api_base_url=settings.ingest_api_base_url,
                    output_dir=Path(settings.output_dir),
                    portfolio_database_url=settings.portfolio_database_url,
                    ops_database_url=settings.ops_database_url or None,
                    client_count=client_count,
                )
            except ValueError as exc:
                payload = {
                    "type": "log",
                    "timestamp": "",
                    "payload": {"message": f"LOAD FAILED: {exc}"},
                }
                yield f"event: log\ndata: {json.dumps(payload)}\n\n"
                yield (
                    "event: done\ndata: "
                    + json.dumps(
                        {
                            "type": "done",
                            "timestamp": "",
                            "payload": {"ok": False, "error": str(exc)},
                        }
                    )
                    + "\n\n"
                )
                return

            async for event in runner.run():
                data = json.dumps(event.to_dict())
                yield f"event: {event.type}\ndata: {data}\n\n"
                await asyncio.sleep(0)

        return StreamingResponse(
            event_stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.get("/stress/run")
    async def run_stress(
        request: Request, client_count: int = 1000, zip_count: int = 3
    ) -> StreamingResponse:
        settings = request.app.state.settings

        async def event_stream():
            try:
                session_user = await ensure_fresh_admin_session(
                    request,
                    settings,
                    force_refresh=True,
                )
            except HTTPException as exc:
                payload = {
                    "type": "log",
                    "timestamp": "",
                    "payload": {
                        "message": (
                            f"AUTH ERROR: {exc.detail}. Log out and log in again, then retry."
                        )
                    },
                }
                yield f"event: log\ndata: {json.dumps(payload)}\n\n"
                done = {
                    "type": "done",
                    "timestamp": "",
                    "payload": {"auth_error": True, "detail": str(exc.detail)},
                }
                yield f"event: done\ndata: {json.dumps(done)}\n\n"
                return

            if not settings.portfolio_database_url:
                payload = {
                    "type": "log",
                    "timestamp": "",
                    "payload": {"message": "STRESS FAILED: PORTFOLIO_DATABASE_URL not configured"},
                }
                yield f"event: log\ndata: {json.dumps(payload)}\n\n"
                yield (
                    "event: done\ndata: "
                    + json.dumps(
                        {
                            "type": "done",
                            "timestamp": "",
                            "payload": {"ok": False, "error": "missing portfolio DSN"},
                        }
                    )
                    + "\n\n"
                )
                return

            try:
                runner = StressTestRunner(
                    access_token=session_user["access_token"],
                    ingest_api_base_url=settings.ingest_api_base_url,
                    output_dir=Path(settings.output_dir),
                    portfolio_database_url=settings.portfolio_database_url,
                    ops_database_url=settings.ops_database_url or None,
                    client_count=client_count,
                    zip_count=zip_count,
                )
            except ValueError as exc:
                payload = {
                    "type": "log",
                    "timestamp": "",
                    "payload": {"message": f"STRESS FAILED: {exc}"},
                }
                yield f"event: log\ndata: {json.dumps(payload)}\n\n"
                yield (
                    "event: done\ndata: "
                    + json.dumps(
                        {
                            "type": "done",
                            "timestamp": "",
                            "payload": {"ok": False, "error": str(exc)},
                        }
                    )
                    + "\n\n"
                )
                return

            async for event in runner.run():
                data = json.dumps(event.to_dict())
                yield f"event: {event.type}\ndata: {data}\n\n"
                await asyncio.sleep(0)

        return StreamingResponse(
            event_stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    return app


app = create_app()
