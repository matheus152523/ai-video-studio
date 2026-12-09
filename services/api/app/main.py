from __future__ import annotations

import json
import hashlib
import hmac
import ipaddress
import math
import os
import secrets
import stat
import mimetypes
import shutil
import sqlite3
import tempfile
import threading
import time
import zipfile
from pathlib import Path, PurePosixPath
from typing import Literal
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import BackgroundTasks, FastAPI, File, HTTPException, Query, Response, UploadFile, status
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
from starlette.background import BackgroundTask
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from .database import connect, data_directory, initialize_database
from .clip_intelligence_deterministic import (
    ENGINE_VERSION as DETERMINISTIC_RANKER_VERSION,
    RankerConfig,
    TemporalAlignmentContext,
    suggest_deterministic_highlights,
)
from .media_timeline import TimelineAlignment
from .hardware import collect_hardware
from . import local_ai
from .ai_tasks import run_local_highlight_task, run_local_metadata_task
from .audio_analysis import ANALYZER_VERSION, run_audio_analysis_task
from .visual_scene_analysis import ANALYZER_VERSION as VISUAL_ANALYZER_VERSION, run_visual_analysis_task
from .media import MAX_UPLOAD_BYTES, probe_video, render_clip, render_clip_sequence, resolve_output_dimensions, save_upload
from .transcription import run_transcription_task, setup_error as transcription_setup_error
from .asr_metadata import ASRMetadataError, validate_asr_metadata
from .semantic_search import run_local_semantic_search
from .task_scheduler import AI_TASK_SCHEDULER, run_ai_task
from .schemas import (
    AudioAnalysisCreate,
    AudioAnalysisRead,
    AudioAnalysisTaskRead,
    VisualAnalysisCreate,
    VisualAnalysisRead,
    VisualAnalysisTaskRead,
    CollectionCreate,
    CollectionRead,
    ClipCreate,
    ClipSequenceCreate,
    ClipSequenceSegment,
    ClipDraftRead,
    ClipDraftUpdate,
    ClipMetadataCreate,
    ClipMetadataRead,
    EditCommandCreate,
    EditCommandPreviewRead,
    ClipRead,
    HealthRead,
    HardwareRead,
    LocalHighlightsRead,
    MediaRead,
    MediaTimelineAlignmentRead,
    ProjectCreate,
    ProjectRead,
    ProjectUpdate,
    TaskRead,
    TranscriptRead,
    TranscriptSegmentEdit,
    TranscriptSegmentHistoryRead,
    TranscriptSegmentRevisionRead,
    TranscriptSearchHit,
    SemanticSearchCreate,
    SemanticSearchHit,
    SemanticSearchJobRead,
)

ALLOWED_ORIGINS = {
    "http://localhost:1420",
    "http://127.0.0.1:1420",
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://tauri.localhost",
    "https://tauri.localhost",
    "tauri://localhost",
}
API_TOKEN_ENV = "AI_VIDEO_STUDIO_API_TOKEN"
DEV_AUTH_BYPASS_ENV = "AI_VIDEO_STUDIO_DEV_AUTH_BYPASS"
API_SESSION_COOKIE = "ai-video-studio-session"
API_SESSION_TTL_SECONDS = 30 * 60
MAX_API_SESSIONS = 64
API_HEALTH_PATH = "/api/v1/health"
API_SESSION_PATH = "/api/v1/auth/session"


class LocalApiSessionStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._sessions: dict[bytes, float] = {}

    @staticmethod
    def _now() -> float:
        return time.monotonic()

    @staticmethod
    def _digest(token: str) -> bytes:
        return hashlib.sha256(token.encode("utf-8")).digest()

    def _purge_expired(self, now: float) -> None:
        for digest, expires_at in list(self._sessions.items()):
            if expires_at <= now:
                self._sessions.pop(digest, None)

    def create(self) -> str:
        with self._lock:
            now = self._now()
            self._purge_expired(now)
            while len(self._sessions) >= MAX_API_SESSIONS:
                self._sessions.pop(next(iter(self._sessions)))
            token = secrets.token_urlsafe(32)
            self._sessions[self._digest(token)] = now + API_SESSION_TTL_SECONDS
            return token

    def authenticate(self, token: str | None) -> bytes | None:
        if not token or len(token) > 128:
            return None
        digest = self._digest(token)
        with self._lock:
            now = self._now()
            self._purge_expired(now)
            return digest if digest in self._sessions else None

    def renew(self, digest: bytes) -> str | None:
        with self._lock:
            now = self._now()
            self._purge_expired(now)
            if self._sessions.pop(digest, None) is None:
                return None
            token = secrets.token_urlsafe(32)
            self._sessions[self._digest(token)] = now + API_SESSION_TTL_SECONDS
            return token

    def revoke(self, digest: bytes) -> None:
        with self._lock:
            self._sessions.pop(digest, None)

    def clear(self) -> None:
        with self._lock:
            self._sessions.clear()


API_SESSIONS = LocalApiSessionStore()


def _configured_api_token() -> str | None:
    token = os.environ.get(API_TOKEN_ENV)
    if (
        token is None
        or len(token) != 64
        or any(character not in "0123456789abcdef" for character in token)
    ):
        return None
    return token


def _is_loopback_client(request: Request) -> bool:
    client = request.client
    if client is None:
        return False
    if client.host == "testclient":
        return bool(getattr(request.app.state, "test_loopback_auth_bypass", False))
    try:
        address = ipaddress.ip_address(client.host)
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    return address.is_loopback


def _development_auth_bypass(request: Request) -> bool:
    return os.environ.get(DEV_AUTH_BYPASS_ENV) == "1" and _is_loopback_client(request)


def _verify_bootstrap_token(request: Request) -> None:
    expected = _configured_api_token()
    if expected is None:
        raise HTTPException(status_code=503, detail="Local API authentication is not configured")
    authorization = request.headers.get("authorization", "")
    scheme, separator, supplied = authorization.partition(" ")
    if (
        not separator
        or scheme.lower() != "bearer"
        or not supplied
        or " " in supplied
        or not hmac.compare_digest(supplied, expected)
    ):
        raise HTTPException(status_code=401, detail="Authentication required for this local operation")


def _set_api_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        API_SESSION_COOKIE,
        token,
        max_age=API_SESSION_TTL_SECONDS,
        path="/api/v1",
        secure=True,
        httponly=True,
        samesite="none",
    )


class UploadSizeGuard:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        is_project_upload = (
            scope["type"] == "http"
            and scope["method"] == "POST"
            and ((scope["path"].startswith("/api/v1/projects/") and scope["path"].endswith("/media"))
                 or scope["path"] == "/api/v1/projects/restore")
        )
        if not is_project_upload:
            await self.app(scope, receive, send)
            return

        is_backup_restore = scope["path"] == "/api/v1/projects/restore"
        upload_limit = 50 * 1024 * 1024 * 1024 if is_backup_restore else MAX_UPLOAD_BYTES
        limit_with_multipart_overhead = upload_limit + 1024 * 1024
        headers = dict(scope.get("headers", []))
        try:
            declared_size = int(headers.get(b"content-length", b"0"))
        except ValueError:
            declared_size = 0

        too_large_response = JSONResponse(
            status_code=413,
            content={"detail": "The backup upload exceeds the 50 GiB limit." if is_backup_restore else "The upload request exceeds the 5 GiB limit."},
        )
        if declared_size > limit_with_multipart_overhead:
            await too_large_response(scope, receive, send)
            return

        received_size = 0
        oversized = False
        response_sent = False

        async def limited_receive():
            nonlocal received_size, oversized, response_sent
            if oversized:
                return {"type": "http.disconnect"}
            message = await receive()
            if message["type"] == "http.request":
                received_size += len(message.get("body", b""))
                if received_size > limit_with_multipart_overhead:
                    oversized = True
                    response_sent = True
                    await too_large_response(scope, receive, send)
                    return {"type": "http.disconnect"}
            return message

        async def guarded_send(message):
            if not oversized:
                await send(message)

        await self.app(scope, limited_receive, guarded_send)


class LocalApiAuthMiddleware(BaseHTTPMiddleware):
    """Protect local API data with short-lived, process-local browser sessions."""

    async def dispatch(self, request: Request, call_next):
        method = request.method.upper()
        path = request.url.path
        if method == "OPTIONS" or (method == "GET" and path == API_HEALTH_PATH):
            return await call_next(request)

        if method == "POST" and path == API_SESSION_PATH:
            return await call_next(request)

        configured_token = os.environ.get(API_TOKEN_ENV)
        if configured_token is None and _development_auth_bypass(request):
            return await call_next(request)
        if _configured_api_token() is None:
            return JSONResponse(status_code=503, content={"detail": "Local API security is misconfigured"})

        session_digest = API_SESSIONS.authenticate(request.cookies.get(API_SESSION_COOKIE))
        if session_digest is None:
            return JSONResponse(status_code=401, content={"detail": "Authentication required for this local operation"})

        if method in {"POST", "PUT", "PATCH", "DELETE"}:
            origin = request.headers.get("origin")
            if origin not in ALLOWED_ORIGINS:
                return JSONResponse(status_code=403, content={"detail": "An authorized application origin is required"})

        request.state.api_session_digest = session_digest
        return await call_next(request)


class LocalOriginGuard(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        origin = request.headers.get("origin")
        if origin and origin not in ALLOWED_ORIGINS:
            retw4ß«h‘éì¶»§q«^vç7Fæ6R‡6VvÖVçBævWB‚'v÷&G2"ÂµÒ’ÂÆ—7B’“ ¢&—6R–çfÆ–B‚%F†R&6·W6öçF–ç2â–çfÆ–BG&ç67&—B6VvÖVçBâ"¢f÷"v÷&B–â6VvÖVçBævWB‚'v÷&G2"ÂµÒ“ ¢–b†æ÷B—6–ç7Fæ6R‡v÷&BÂF–7B¢÷"—6–ç7Fæ6R‡v÷&BævWB‚'7F'B"’Â&ööÂ¢÷"—6–ç7Fæ6R‡v÷&BævWB‚&VæB"’Â&ööÂ¢÷"æ÷B—6–ç7Fæ6R‡v÷&BævWB‚'7F'B"’Â†–çBÂfÆöB’¢÷"æ÷B—6–ç7Fæ6R‡v÷&BævWB‚&VæB"’Â†–çBÂfÆöB’¢÷"æ÷BÖF‚æ—6f–æ—FR‡v÷&E²'7F'B%Ò’÷"æ÷BÖF‚æ—6f–æ—FR‡v÷&E²&VæB%Ò¢÷"v÷&E²'7F'B%ÒÂ÷"v÷&E²&VæB%ÒÂv÷&E²'7F'B%Ð¢÷"æ÷B—6–ç7Fæ6R‡v÷&BævWB‚'FW‡B"’Â7G"’“ ¢&—6R–çfÆ–B‚%F†R&6·W6öçF–ç2–çfÆ–Bv÷&BF–ÖW7F×2â"¢†—7F÷'’Ò—FVÒævWB‚&VF—Eö†—7F÷'’"ÂµÒ¢–bæ÷B—6–ç7Fæ6R††—7F÷'’ÂÆ—7B’÷"ÆVâ††—7F÷'’’âÆVâ†—FVÕ²'6VvÖVçG2%Ò“ ¢&—6R–çfÆ–B‚%F†R&6·W6öçF–ç2–çfÆ–BG&ç67&—BVF—B†—7F÷'’â"¢6VVåö†—7F÷'•ö–æFW†W3¢6WE¶–çEÒÒ6WB‚¢f÷"VçG'’–â†—7F÷'“ ¢–b†æ÷B—6–ç7Fæ6R†VçG'’ÂF–7B¢÷"æ÷B—6–ç7Fæ6R†VçG'’ævWB‚'6VvÖVçEö–æFW‚"’Â–çB¢÷"VçG'•²'6VvÖVçEö–æFW‚%ÒÂ÷"VçG'•²'6VvÖVçEö–æFW‚%ÒãÒÆVâ†—FVÕ²'6VvÖVçG2%Ò¢÷"VçG'•²'6VvÖVçEö–æFW‚%Ò–â6VVåö†—7F÷'•ö–æFW†W0¢÷"æ÷B—6–ç7Fæ6R†VçG'’ævWB‚&7W'&VçE÷&Wf—6–öâ"’Â–çB¢÷"æ÷B—6–ç7Fæ6R†VçG'’ævWB‚'&Wf—6–öç2"’ÂÆ—7B’÷"æ÷BVçG'•²'&Wf—6–öç2%Ò“ ¢&—6R–çfÆ–B‚%F†R&6·W6öçF–ç2–çfÆ–BG&ç67&—BVF—B†—7F÷'’â"¢6VVåö†—7F÷'•ö–æFW†W2æFB†VçG'•²'6VvÖVçEö–æFW‚%Ò¢&Wf—6–öç2ÒVçG'•²'&Wf—6–öç2%Ð¢–b†ç’†æ÷B—6–ç7Fæ6R‡&Wf—6–öâÂF–7B’÷"&Wf—6–öâævWB‚'&Wf—6–öâ"’Ò÷6—F–öà¢÷"æ÷B—6–ç7Fæ6R‡&Wf—6–öâævWB‚'FW‡B"’Â7G"’÷"ÆVâ‡&Wf—6–öå²'FW‡B%Ò’âS ¢÷"æ÷B—6–ç7Fæ6R‡&Wf—6–öâævWB‚&7&VFVEöB"’Â7G"¢f÷"÷6—F–öâÂ&Wf—6–öâ–âVçVÖW&FR‡&Wf—6–öç2’¢÷"VçG'•²&7W'&VçE÷&Wf—6–öâ%ÒÂ÷"VçG'•²&7W'&VçE÷&Wf—6–öâ%ÒãÒÆVâ‡&Wf—6–öç2’“ ¢&—6R–çfÆ–B‚%F†R&6·W6öçF–ç2–çfÆ–BG&ç67&—BVF—B†—7F÷'’â"¢f÷"G&gB–âG&gG3 ¢–bæ÷B—6–ç7Fæ6R†G&gBÂF–7B’÷"G&gBævWB‚&ÖVF–ö–B"’æ÷B–âÖVF–ö–G3 ¢&—6R–çfÆ–B‚%F†R&6·W6öçF–ç2â–çfÆ–BVF—BG&gBâ"¢–b†æ÷B—6–ç7Fæ6R†G&gBævWB‚'7F'E÷6V6öæG2"’Â†–çBÂfÆöB’¢÷"æ÷B—6–ç7Fæ6R†G&gBævWB‚&VæE÷6V6öæG2"’Â†–çBÂfÆöB’¢÷"æ÷BÖF‚æ—6f–æ—FR†G&gE²'7F'E÷6V6öæG2%Ò’÷"æ÷BÖF‚æ—6f–æ—FR†G&gE²&VæE÷6V6öæG2%Ò¢÷"G&gE²'7F'E÷6V6öæG2%ÒÂ÷"G&gE²&VæE÷6V6öæG2%ÒÃÒG&gE²'7F'E÷6V6öæG2%Ð¢÷"G&gE²&VæE÷6V6öæG2%ÒâÖVF–ö'•ö–E¶G&gE²&ÖVF–ö–B%ÕÕ²&GW&F–öå÷6V6öæG2%Ð¢÷"G&gBævWB‚&7V7E÷&F–ò"Â&÷&–v–æÂ"’æ÷B–â²&÷&–v–æÂ"Â#“£b"Â#c£’"Â#£'Ð¢÷"G&gBævWB‚&f—EöÖöFR"Â&f—B"’æ÷B–â²&f—B"Â&f–ÆÂ'Ð¢÷"æ÷B—6–ç7Fæ6R†G&gBævWB‚&fö6Å÷‚"ÂãR’Â†–çBÂfÆöB’¢÷"æ÷BÖF‚æ—6f–æ—FR†G&gBævWB‚&fö6Å÷‚"ÂãR’’÷"æ÷BÃÒG&gBævWB‚&fö6Å÷‚"ÂãR’ÃÒ¢÷"æ÷B—6–ç7Fæ6R†G&gBævWB‚&fö6Å÷’"ÂãR’Â†–çBÂfÆöB’¢÷"æ÷BÖF‚æ—6f–æ—FR†G&gBævWB‚&fö6Å÷’"ÂãR’’÷"æ÷BÃÒG&gBævWB‚&fö6Å÷’"ÂãR’ÃÒ“ ¢&—6R–çfÆ–B‚%F†R&6·W6öçF–ç2â–çfÆ–BVF—BG&gBâ" ¢6VVåö–G2æ6ÆV"‚¢f÷"—FVÒ–â6Æ—3 ¢–bæ÷B—6–ç7Fæ6R†—FVÒÂF–7B“ ¢&—6R–çfÆ–B‚¢6÷W&6Uö–BÂÖVF–ö–BÒ—FVÒævWB‚&–B"’Â—FVÒævWB‚&ÖVF–ö–B"¢6—¦RÂ7F'BÂVæBÒ—FVÒævWB‚'6—¦Uö'—FW2"’Â—FVÒævWB‚'7F'E÷6V6öæG2"’Â—FVÒævWB‚&VæE÷6V6öæG2"¢–b†æ÷BfÆ–Eö–B‡6÷W&6Uö–B’÷"6÷W&6Uö–B–â6VVåö–G2÷"ÖVF–ö–Bæ÷B–âÖVF–ö–G0¢÷"æ÷B—6–ç7Fæ6R‡6—¦RÂ–çB’÷"6—¦RÃÒ ¢÷"æ÷B—6–ç7Fæ6R‡7F'BÂ†–çBÂfÆöB’’÷"æ÷BÖF‚æ—6f–æ—FR‡7F'B¢÷"æ÷B—6–ç7Fæ6R†VæBÂ†–çBÂfÆöB’’÷"æ÷BÖF‚æ—6f–æ—FR†VæB¢÷"7F'BÂ÷"VæBÃÒ7F'@¢÷"—FVÒævWB‚&7V7E÷&F–ò"’æ÷B–â²&÷&–v–æÂ"Â#“£b"Â#c£’"Â#£'Ð¢÷"—FVÒævWB‚&f—EöÖöFR"Â&f—B"’æ÷B–â²&f—B"Â&f–ÆÂ'Ð¢÷"—FVÒævWB‚'VÆ—G•÷&W6WB"Â'7FæF&B"’æ÷B–â²&6ö×7B"Â'7FæF&B"Â&†–v‚'Ð¢÷"—FVÒævWB‚'G&ç6—F–öâ"Â&7WB"’æ÷B–â²&7WB"Â&7&÷76fFR'Ð¢÷"—6–ç7Fæ6R†—FVÒævWB‚'Æ–&6µ÷7VVB"Âã’Â&ööÂ¢÷"æ÷B—6–ç7Fæ6R†—FVÒævWB‚'Æ–&6µ÷7VVB"Âã’Â†–çBÂfÆöB’¢÷"æ÷BÖF‚æ—6f–æ—FR†—FVÒævWB‚'Æ–&6µ÷7VVB"Âã’¢÷"æ÷BãRÃÒ—FVÒævWB‚'Æ–&6µ÷7VVB"Âã’ÃÒ"ã ¢÷"—6–ç7Fæ6R†—FVÒævWB‚'G&ç6—F–öåöGW&F–öå÷6V6öæG2"Âã’Â&ööÂ¢÷"æ÷B—6–ç7Fæ6R†—FVÒævWB‚'G&ç6—F–öåöGW&F–öå÷6V6öæG2"Âã’Â†–çBÂfÆöB’¢÷"æ÷BÖF‚æ—6f–æ—FR†—FVÒævWB‚'G&ç6—F–öåöGW&F–öå÷6V6öæG2"Âã’¢÷"æ÷BÃÒ—FVÒævWB‚'G&ç6—F–öåöGW&F–öå÷6V6öæG2"Âã’ÃÒã ¢÷"æ÷B—6–ç7Fæ6R†—FVÒævWB‚&fö6Å÷‚"ÂãR’Â†–çBÂfÆöB’¢÷"æ÷BÖF‚æ—6f–æ—FR†—FVÒævWB‚&fö6Å÷‚"ÂãR’’÷"æ÷BÃÒ—FVÒævWB‚&fö6Å÷‚"ÂãR’ÃÒ¢÷"æ÷B—6–ç7Fæ6R†—FVÒævWB‚&fö6Å÷’"ÂãR’Â†–çBÂfÆöB’¢÷"æ÷BÖF‚æ—6f–æ—FR†—FVÒævWB‚&fö6Å÷’"ÂãR’’÷"æ÷BÃÒ—FVÒævWB‚&fö6Å÷’"ÂãR’ÃÒ“ ¢&—6R–çfÆ–B‚¢–bVæBâÖVF–ö'•ö–E¶ÖVF–ö–EÕ²&GW&F–öå÷6V6öæG2%Ó ¢&—6R–çfÆ–B‚$âW‡÷'FVB6Æ—W†6VVG2—G26÷W&6RGW&F–öââ"¢6Æ—öF–vW7BÒ—FVÒævWB‚'6†#Sb"¢–b6Æ—öF–vW7B—2æ÷BæöæRæB€¢æ÷B—6–ç7Fæ6R†6Æ—öF–vW7BÂ7G"¢÷"ÆVâ†6Æ—öF–vW7B’Òc@¢÷"ç’†6‚æ÷B–â##3CScsƒ–&6FVd$4DTb"f÷"6‚–â6Æ—öF–vW7B¢“ ¢&—6R–çfÆ–B‚$âW‡÷'FVB6Æ—6†V6·7VÒ—2–çfÆ–Bâ"¢6VvÖVçG5ö§6öâÒ—FVÒævWB‚'6VvÖVçG5ö§6öâ"¢–b6VvÖVçG5ö§6öâ—2æ÷BæöæS ¢ÖöçFvU÷6VvÖVçG2Ò§6öâæÆöG2‡6VvÖVçG5ö§6öâ’–b—6–ç7Fæ6R‡6VvÖVçG5ö§6öâÂ7G"’VÇ6RæöæP¢–bæ÷B—6–ç7Fæ6R†ÖöçFvU÷6VvÖVçG2ÂÆ—7B’÷"æ÷B"ÃÒÆVâ†ÖöçFvU÷6VvÖVçG2’ÃÒ3 ¢&—6R–çfÆ–B‚%F†R&6·W6öçF–ç2–çfÆ–BÖöçFvR6VvÖVçG2â"¢f÷"6VvÖVçB–âÖöçFvU÷6VvÖVçG3 ¢–b†æ÷B—6–ç7Fæ6R‡6VvÖVçBÂF–7B¢÷"æ÷B—6–ç7Fæ6R‡6VvÖVçBævWB‚'7F'E÷6V6öæG2"’Â†–çBÂfÆöB’¢÷"æ÷B—6–ç7Fæ6R‡6VvÖVçBævWB‚&VæE÷6V6öæG2"’Â†–çBÂfÆöB’¢÷"æ÷BÖF‚æ—6f–æ—FR‡6VvÖVçE²'7F'E÷6V6öæG2%Ò¢÷"æ÷BÖF‚æ—6f–æ—FR‡6VvÖVçE²&VæE÷6V6öæG2%Ò¢÷"6VvÖVçE²'7F'E÷6V6öæG2%ÒÂ ¢÷"6VvÖVçE²&VæE÷6V6öæG2%ÒÃÒ6VvÖVçE²'7F'E÷6V6öæG2%Ð¢÷"6VvÖVçE²&VæE÷6V6öæG2%ÒâÖVF–ö'•ö–E¶ÖVF–ö–EÕ²&GW&F–öå÷6V6öæG2%Ò“ ¢&—6R–çfÆ–B‚%F†R&6·W6öçF–ç2–çfÆ–BÖöçFvRF–ÖW7F×2â"¢6VVåö–G2æFB‡6÷W&6Uö–B¢æWuö–BÒ7G"‡WV–CB‚’¢6Æ—ö–G5·6÷W&6Uö–EÒÒæWuö–@¢&6†—fUöæÖRÒb&6Æ—2÷·6÷W&6Uö–GÒæ×B ¢–æfòÒVçG&–W2ævWB†&6†—fUöæÖR¢–bæ÷B–æfò÷"–æfòæf–ÆU÷6—¦RÒ6—¦S ¢&—6R–çfÆ–B‚$âW‡÷'FVB6Æ——2Ö—76–ær÷"FöW2æ÷BÖF6‚—G2Öæ–fW7Bâ"¢W‡V7FVBæFB†&6†—fUöæÖR¢7FvVBÒ7Fv–æròb'¶æWuö–GÒæ×B ¢F&vWBÒ&ö÷Bò&W‡÷'G2"ò&ö¦V7Eö–Bòb'¶æWuö–GÒæ×B ¢6Æ—÷F&vWG5·6÷W&6Uö–EÒÒF&vW@¢W‡G&7F–öâæVæB‚†&6†—fUöæÖRÂ7FvVBÂF&vWBÂ6Æ—öF–vW7BÂ6—¦R’ ¢–b6WB†VçG&–W2’ÒW‡V7FVC ¢&—6R–çfÆ–B‚%F†R&6·W6öçF–ç2Vç&VfW&Væ6VB&6†—fRVçG&–W2â"¢–bç’†æ÷B—6–ç7Fæ6R‡‚ÂF–7B’÷"‚ævWB‚&ÖVF–ö–B"’æ÷B–âÖVF–ö–G2f÷"‚–âG&ç67&—G2“ ¢&—6R–çfÆ–B‚¢–bç’†æ÷B—6–ç7Fæ6R‡‚ÂF–7B’÷"‚ævWB‚&ÖVF–ö–B"’æ÷B–âÖVF–ö–G2f÷"‚–âG&gG2“ ¢&—6R–çfÆ–B‚ ¢f÷"&6†—fUöæÖRÂ7FvVBÂòÂF–vW7EöW‡V7FVBÂ6—¦UöW‡V7FVB–âW‡G&7F–öã ¢F–vW7BÒ†6†Æ–"ç6†#Sb‚¢6—¦RÒ ¢v—F‚&6†—fRæ÷Vâ†VçG&–W5¶&6†—fUöæÖUÒ’26÷W&6RÂ7FvVBæ÷Vâ‚'v""’2FW7F–æF–öã ¢v†–ÆRG'VS ¢6‡Væ²Ò6÷W&6Rç&VBƒ#B¢#B¢–bæ÷B6‡Væ³ ¢'&V°¢6—¦R³ÒÆVâ†6‡Væ²¢F–vW7BçWFFR†6‡Væ²¢FW7F–æF–öâçw&—FR†6‡Væ²¢–b6—¦RÒ6—¦UöW‡V7FVB÷"†F–vW7EöW‡V7FVBæBF–vW7Bæ†W†F–vW7B‚’æ66VföÆB‚’ÒF–vW7EöW‡V7FVBæ66VföÆB‚’“ ¢&—6R–çfÆ–B‚$f–ÆR6—¦R÷"4„Ó#Sb6†V6·7VÒFöW2æ÷BÖF6‚F†R&6·WÖæ–fW7Bâ" ¢&ö¦V7EöæÖRÒb'·&ö¦V7E²væÖRuÒç7G&—‚—Ò‡&W7F÷&VB’%³£#Ð¢f÷"òÂ7FvVBÂF&vWBÂòÂò–âW‡G&7F–öã ¢F&vWBç&VçBæÖ¶F—"‡&VçG3ÕG'VRÂW†—7Eöö³ÕG'VR¢÷2ç&WÆ6R‡7FvVBÂF&vWB¢Ö÷fVBæVæB‡F&vWB ¢&W7F÷&VBÒ&ö¦V7E&VB†–C×&ö¦V7Eö–BÂæÖS×&ö¦V7EöæÖRÂ7&VFVEöCÖæ÷rÂWFFVEöCÖæ÷rÂ—5öff÷&—FSÖ—5öff÷&—FRÂ—5ö&6†—fVCÖ—5ö&6†—fVBÂFw3×Fw2¢v—F‚6öææV7B‚’26öææV7F–öã ¢6öææV7F–öâæW†V7WFR‚$$Tt”â”ÔÔTD”DR"¢6öææV7F–öâæW†V7WFR€¢$”å4U%B”åDò&ö¦V7G2†–BÂæÖRÂ7&VFVEöBÂWFFVEöBÂ—5öff÷&—FRÂ—5ö&6†—fVBÂFw5ö§6öâ’dÅTU2ƒòÂòÂòÂòÂòÂòÂò’"À¢‡&ö¦V7Eö–BÂ&ö¦V7EöæÖRÂæ÷rÂæ÷rÂ–çB†—5öff÷&—FR’Â–çB†—5ö&6†—fVB’Â§6öâæGV×2‡Fw2ÂVç7W&Uö66–“ÔfÇ6R’’À¢¢f÷"6öÆÆV7F–öåöæÖR–â6öÆÆV7F–öåöæÖW3 ¢æ÷&ÖÆ—¦VEöæÖRÒ6öÆÆV7F–öåöæÖRç7G&—‚¢6öÆÆV7F–öå÷&÷rÒ6öææV7F–öâæW†V7WFR‚%4TÄT5B–Be$ôÒ6öÆÆV7F–öç2t„U$RæÖRÒò4ôÄÄDRäô44R"Â†æ÷&ÖÆ—¦VEöæÖRÂ’’æfWF6†öæR‚¢6öÆÆV7F–öåö–BÒ6öÆÆV7F–öå÷&÷u²&–B%Ò–b6öÆÆV7F–öå÷&÷rVÇ6R7G"‡WV–CB‚’¢–bæ÷B6öÆÆV7F–öå÷&÷s ¢6öææV7F–öâæW†V7WFR‚$”å4U%B”åDò6öÆÆV7F–öç2†–BÂæÖRÂ7&VFVEöB’dÅTU2ƒòÂòÂò’"Â†6öÆÆV7F–öåö–BÂæ÷&ÖÆ—¦VEöæÖRÂæ÷r’¢6öææV7F–öâæW†V7WFR‚$”å4U%Bõ"”täõ$R”åDò6öÆÆV7F–öå÷&ö¦V7G2†6öÆÆV7F–öåö–BÂ&ö¦V7Eö–BÂ7&VFVEöB’dÅTU2ƒòÂòÂò’"Â†6öÆÆV7F–öåö–BÂ&ö¦V7Eö–BÂæ÷r’¢f÷"—FVÒ–âÖVF– ¢6÷W&6Uö–BÒ—FVÕ²&–B%Ð¢6öææV7F–öâæW†V7WFR€¢""$”å4U%B”åDòÖVF–€¢–BÂ&ö¦V7Eö–BÂ÷&–v–æÅöæÖRÂ7F÷&VE÷F‚Â6—¦Uö'—FW2Â6†#SbÀ¢GW&F–öå÷6V6öæG2Âv–GF‚Â†V–v‡BÂf–FVõö6öFV2ÂVF–õö6öFV2À¢F–ÖVÆ–æUöÆ–væÖVçEö§6öâÂ–×÷'FVEö@¢’dÅTU2ƒòÂòÂòÂòÂòÂòÂòÂòÂòÂòÂòÂòÂò’"""À¢†ÖVF–ö–G5·6÷W&6Uö–EÒÂ&ö¦V7Eö–BÂ—FVÕ²&÷&–v–æÅöæÖR%ÒÂ7G"†ÖVF–÷F&vWG5·6÷W&6Uö–EÒ’À¢—FVÕ²'6—¦Uö'—FW2%ÒÂ—FVÕ²'6†#Sb%ÒÂ—FVÕ²&GW&F–öå÷6V6öæG2%ÒÂ—FVÕ²'v–GF‚%ÒÀ¢—FVÕ²&†V–v‡B%ÒÂ—FVÕ²'f–FVõö6öFV2%ÒÂ—FVÒævWB‚&VF–õö6öFV2"’À¢§6öâæGV×2†—FVÕ²'F–ÖVÆ–æUöÆ–væÖVçB%ÒÂ6W&F÷'3Ò‚"Â"Â#¢"’’–b—FVÒævWB‚'F–ÖVÆ–æUöÆ–væÖVçB"’VÇ6RæöæRÀ¢—FVÕ²&–×÷'FVEöB%Ò’À¢¢G&ç67&—Eö–G3¢F–7E·7G"Â7G%ÒÒ·Ð¢f÷"—FVÒ–âG&ç67&—G3 ¢öÆEö–BÒ—FVÒævWB‚&–B"¢–bæ÷BfÆ–Eö–B†öÆEö–B’÷"öÆEö–B–âG&ç67&—Eö–G2÷"æ÷B—6–ç7Fæ6R†—FVÒævWB‚'6VvÖVçG2"’ÂÆ—7B“ ¢&—6R–çfÆ–B‚¢7%öÖWFFFÒ—FVÒævWB‚&7%öÖWFFF"¢–b7%öÖWFFF—2æ÷BæöæS ¢G'“ ¢7%öÖWFFFÒfÆ–FFUö7%öÖWFFF†7%öÖWFFF¢–bÆVâ†7%öÖWFFF²'6VvÖVçG2%Ò’ÒÆVâ†—FVÕ²'6VvÖVçG2%Ò“ ¢&—6R5$ÖWFFFW'&÷"‚$5"ÖWFFF6VvÖVçB6÷VçBFöW2æ÷BÖF6‚F†RG&ç67&—Bâ"¢W†6WB…G—TW'&÷"ÂfÇVTW'&÷"’2W'&÷# ¢&—6R–çfÆ–B‚%F†R&6·W6öçF–ç2–çfÆ–B5"ÖWFFFâ"’g&öÒW'&÷ ¢6VvÖVçG5ö§6öâÒ§6öâæGV×2†—FVÕ²'6VvÖVçG2%ÒÂVç7W&Uö66–“ÔfÇ6R¢7%öÖWFFFö§6öâÒ€¢§6öâæGV×2†7%öÖWFFFÂVç7W&Uö66–“ÔfÇ6RÂ6W&F÷'3Ò‚"Â"Â#¢"’ÂÆÆ÷uöæãÔfÇ6R¢–b7%öÖWFFF—2æ÷BæöæRVÇ6RæöæP¢¢æWuö–BÒ7G"‡WV–CB‚’¢G&ç67&—Eö–G5¶öÆEö–EÒÒæWuö–@¢6öææV7F–öâæW†V7WFR€¢""$”å4U%B”åDòG&ç67&—F–öç2€¢–BÂÖVF–ö–BÂÆæwVvRÂÆæwVvU÷&ö&&–Æ—G’ÂÖöFVÅöæÖRÀ¢6VvÖVçG5ö§6öâÂ7%öÖWFFFö§6öâÂ7&VFVEö@¢’dÅTU2ƒòÂòÂòÂòÂòÂòÂòÂò’"""À¢†æWuö–BÂÖVF–ö–G5¶—FVÕ²&ÖVF–ö–B%ÕÒÂ—FVÒævWB‚&ÆæwVvR"’À¢—FVÒævWB‚&ÆæwVvU÷&ö&&–Æ—G’"’Â7G"†—FVÒævWB‚&ÖöFVÅöæÖR"Â'&W7F÷&VB"’’À¢6VvÖVçG5ö§6öâÂ7%öÖWFFFö§6öâÂ—FVÒævWB‚&7&VFVEöB"Âæ÷r’’À¢¢f÷"VçG'’–â—FVÒævWB‚&VF—Eö†—7F÷'’"ÂµÒ“ ¢6VvÖVçEö–æFW‚ÒVçG'•²'6VvÖVçEö–æFW‚%Ð¢f÷"&Wf—6–öâ–âVçG'•²'&Wf—6–öç2%Ó ¢6öææV7F–öâæW†V7WFR€¢""$”å4U%B”åDòG&ç67&—E÷6VvÖVçEöVF—Eö†—7F÷'¢‡G&ç67&—F–öåö–BÂ6VvÖVçEö–æFW‚Â&Wf—6–öâÂFW‡BÂ7&VFVEöB¢dÅTU2ƒòÂòÂòÂòÂò’"""À¢†æWuö–BÂ6VvÖVçEö–æFW‚Â&Wf—6–öå²'&Wf—6–öâ%ÒÂ&Wf—6–öå²'FW‡B%ÒÂ&Wf—6–öå²&7&VFVEöB%Ò’À¢¢6öææV7F–öâæW†V7WFR€¢""$”å4U%B”åDòG&ç67&—E÷6VvÖVçEöVF—E÷7FFP¢‡G&ç67&—F–öåö–BÂ6VvÖVçEö–æFW‚Â7W'&VçE÷&Wf—6–öâ’dÅTU2ƒòÂòÂò’"""À¢†æWuö–BÂ6VvÖVçEö–æFW‚ÂVçG'•²&7W'&VçE÷&Wf—6–öâ%Ò’À¢¢f÷"—FVÒ–â6Æ—3 ¢6VvÖVçG2Ò—FVÒævWB‚'6VvÖVçG5ö§6öâ"¢–b6VvÖVçG2—2æ÷BæöæRæB†æ÷B—6–ç7Fæ6R‡6VvÖVçG2Â7G"’÷"æ÷B—6–ç7Fæ6R†§6öâæÆöG2‡6VvÖVçG2’ÂÆ—7B’“ ¢&—6R–çfÆ–B‚¢6öææV7F–öâæW†V7WFR€¢""$”å4U%B”åDò6Æ—2€¢–BÂ&ö¦V7Eö–BÂÖVF–ö–BÂ7F'E÷6V6öæG2ÂVæE÷6V6öæG2Â7V7E÷&F–òÀ¢f—EöÖöFRÂfö6Å÷‚Âfö6Å÷’Â÷WGWE÷F‚Â6—¦Uö'—FW2Â7&VFVEöBÂ6VvÖVçG5ö§6öâÀ¢Æ–&6µ÷7VVBÂVÆ—G•÷&W6WBÂG&ç6—F–öâÂG&ç6—F–öåöGW&F–öå÷6V6öæG0¢’dÅTU2ƒòÂòÂòÂòÂòÂòÂòÂòÂòÂòÂòÂòÂòÂòÂòÂòÂò’"""À¢†6Æ—ö–G5¶—FVÕ²&–B%ÕÒÂ&ö¦V7Eö–BÂÖVF–ö–G5¶—FVÕ²&ÖVF–ö–B%ÕÒÀ¢—FVÕ²'7F'E÷6V6öæG2%ÒÂ—FVÕ²&VæE÷6V6öæG2%ÒÂ—FVÕ²&7V7E÷&F–ò%ÒÀ¢—FVÒævWB‚&f—EöÖöFR"Â&f—B"’Â—FVÒævWB‚&fö6Å÷‚"ÂãR’Â—FVÒævWB‚&fö6Å÷’"ÂãR’À¢7G"†6Æ—÷F&vWG5¶—FVÕ²&–B%ÕÒ’Â—FVÕ²'6—¦Uö'—FW2%ÒÂ—FVÒævWB‚&7&VFVEöB"Âæ÷r’Â6VvÖVçG2À¢—FVÒævWB‚'Æ–&6µ÷7VVB"Âã’Â—FVÒævWB‚'VÆ—G•÷&W6WB"Â'7FæF&B"’À¢—FVÒævWB‚'G&ç6—F–öâ"Â&7WB"’Â—FVÒævWB‚'G&ç6—F–öåöGW&F–öå÷6V6öæG2"Âã’’À¢¢f÷"—FVÒ–âG&gG3 ¢6öææV7F–öâæW†V7WFR€¢""$”å4U%B”åDò6Æ—öG&gG2†ÖVF–ö–BÂ7F'E÷6V6öæG2ÂVæE÷6V6öæG2Â7V7E÷&F–òÂf—EöÖöFRÂfö6Å÷‚Âfö6Å÷’ÂWFFVEöB¢dÅTU2ƒòÂòÂòÂòÂòÂòÂòÂò’"""À¢†ÖVF–ö–G5¶—FVÕ²&ÖVF–ö–B%ÕÒÂ—FVÕ²'7F'E÷6V6öæG2%ÒÂ—FVÕ²&VæE÷6V6öæG2%ÒÀ¢—FVÒævWB‚&7V7E÷&F–ò"Â&÷&–v–æÂ"’Â—FVÒævWB‚&f—EöÖöFR"Â&f—B"’À¢—FVÒævWB‚&fö6Å÷‚"ÂãR’Â—FVÒævWB‚&fö6Å÷’"ÂãR’Â—FVÒævWB‚'WFFVEöB"Âæ÷r’’À¢¢&WGW&â&W7F÷&V@¢W†6WB…EEW†6WF–öã ¢f÷"F‚–âÖ÷fVC ¢F‚çVæÆ–æ²†Ö—76–æuöö³ÕG'VR¢&—6P¢W†6WB‡¦—f–ÆRä&E¦—f–ÆRÂõ4W'&÷"ÂVæ–6öFTFV6öFTW'&÷"Â§6öâä¥4ôäFV6öFTW'&÷"Â¶W”W'&÷"ÂG—TW'&÷"ÂfÇVTW'&÷"Â÷fW&fÆ÷tW'&÷"’2W'&÷# ¢f÷"F‚–âÖ÷fVC ¢F‚çVæÆ–æ²†Ö—76–æuöö³ÕG'VR¢&—6R–çfÆ–B‚’g&öÒW'&÷ ¢W†6WBW†6WF–öã ¢f÷"F‚–âÖ÷fVC ¢F‚çVæÆ–æ²†Ö—76–æuöö³ÕG'VR¢&—6P¢f–æÆÇ“ ¢6‡WF–Âç&×G&VR‡7Fv–ærÂ–væ÷&UöW'&÷'3ÕG'VR¢f–ÆRæf–ÆRæ6Æ÷6R‚  ¤ævWB‚"ö’÷c÷&ö¦V7G2÷·&ö¦V7Eö–GÒö&6·W"¦FVb&6·W÷&ö¦V7B‡&ö¦V7Eö–C¢7G"’Óâf–ÆU&W7öç6S ¢&ö÷BÒFFöF—&V7F÷'’‚’ç&W6öÇfR‚¢v—F‚6öææV7B‚’26öææV7F–öã ¢&ö¦V7E÷&÷rÒ6öææV7F–öâæW†V7WFR€¢%4TÄT5B–BÂæÖRÂ7&VFVEöBÂWFFVEöBÂ—5öff÷&—FRÂ—5ö&6†—fVBÂFw5ö§6öâe$ôÒ&ö¦V7G2t„U$R–BÒò"À¢‡&ö¦V7Eö–BÂ’À¢’æfWF6†öæR‚¢6öÆÆV7F–öå÷&÷w2Ò6öææV7F–öâæW†V7WFR‚%4TÄT5B2ææÖRe$ôÒ6öÆÆV7F–öç222¤ô”â6öÆÆV7F–öå÷&ö¦V7G227ôâ7æ6öÆÆV7F–öåö–BÒ2æ–Bt„U$R7ç&ö¦V7Eö–BÒòõ$DU"%’2ææÖR4ôÄÄDRäô44R"Â‡&ö¦V7Eö–BÂ’’æfWF6†ÆÂ‚¢–bæ÷B&ö¦V7E÷&÷s ¢&—6R…EEW†6WF–öâ‡7FGW5ö6öFSÓCBÂFWF–ÃÒ%&ö¦V7Bæ÷Bf÷VæB"¢ÖVF–÷&÷w2Ò6öææV7F–öâæW†V7WFR€¢"" ¢4TÄT5B–BÂ÷&–v–æÅöæÖRÂ6—¦Uö'—FW2Â6†#SbÂGW&F–öå÷6V6öæG2À¢v–GF‚Â†V–v‡BÂf–FVõö6öFV2ÂVF–õö6öFV2ÂF–ÖVÆ–æUöÆ–væÖVçEö§6öâÀ¢–×÷'FVEöBÂ7F÷&VE÷F€¢e$ôÒÖVF–t„U$R&ö¦V7Eö–BÒòõ$DU"%’–×÷'FVEö@¢"""À¢‡&ö¦V7Eö–BÂ’À¢’æfWF6†ÆÂ‚¢6Æ—÷&÷w2Ò6öææV7F–öâæW†V7WFR€¢"" ¢4TÄT5B–BÂÖVF–ö–BÂ7F'E÷6V6öæG2ÂVæE÷6V6öæG2Â7V7E÷&F–òÂf—EöÖöFRÂfö6Å÷‚Âfö6Å÷’À¢6—¦Uö'—FW2Â7&VFVEöBÂ6VvÖVçG5ö§6öâÂÆ–&6µ÷7VVBÂVÆ—G•÷&W6WBÂG&ç6—F–öâÀ¢G&ç6—F–öåöGW&F–öå÷6V6öæG2Â÷WGWE÷F€¢e$ôÒ6Æ—2t„U$R&ö¦V7Eö–BÒòõ$DU"%’7&VFVEö@¢"""À¢‡&ö¦V7Eö–BÂ’À¢’æfWF6†ÆÂ‚¢G&gE÷&÷w2Ò6öææV7F–öâæW†V7WFR€¢"" ¢4TÄT5BBæÖVF–ö–BÂBç7F'E÷6V6öæG2ÂBæVæE÷6V6öæG2ÂBæ7V7E÷&F–òÂBæf—EöÖöFRÂBæfö6Å÷‚ÂBæfö6Å÷’ÂBçWFFVEö@¢e$ôÒ6Æ—öG&gG22B¤ô”âÖVF–2ÒôâÒæ–BÒBæÖVF–ö–@¢t„U$RÒç&ö¦V7Eö–BÒð¢"""À¢‡&ö¦V7Eö–BÂ’À¢’æfWF6†ÆÂ‚¢G&ç67&—F–öå÷&÷w2Ò6öææV7F–öâæW†V7WFR€¢"" ¢4TÄT5BBæ–BÂBæÖVF–ö–BÂBæÆæwVvRÂBæÆæwVvU÷&ö&&–Æ—G’À¢BæÖöFVÅöæÖRÂBç6VvÖVçG5ö§6öâÂBæ7%öÖWFFFö§6öâÂBæ7&VFVEö@¢e$ôÒG&ç67&—F–öç22B¤ô”âÖVF–2ÒôâÒæ–BÒBæÖVF–ö–@¢t„U$RÒç&ö¦V7Eö–BÒòõ$DU"%’Bæ7&VFVEö@¢"""À¢‡&ö¦V7Eö–BÂ’À¢’æfWF6†ÆÂ‚ ¢&6†—fUöf–ÆW3¢Æ—7E·GWÆU·7G"ÂF…ÕÒÒµÐ¢ÖVF–öÖæ–fW7BÒµÐ¢f÷"&÷r–âÖVF–÷&÷w3 ¢—FVÒÒF–7B‡&÷r¢6÷W&6U÷F‚ÒF‚†—FVÒç÷‚'7F÷&VE÷F‚"’’ç&W6öÇfR‚¢–bæ÷B6÷W&6U÷F‚æ—5÷&VÆF—fU÷Fò‡&ö÷B“ ¢&—6R…EEW†6WF–öâ‡7FGW5ö6öFSÓC’ÂFWF–ÃÒ$ÖVF–f–ÆR—2÷WG6–FRF†RÆö6ÂFFF—&V7F÷'’â"¢–bæ÷B6÷W&6U÷F‚æ—5öf–ÆR‚“ ¢&—6R…EEW†6WF–öâ‡7FGW5ö6öFSÓC’ÂFWF–ÃÒ$ÖVF–f–ÆR—2Ö—76–æs²F†R&ö¦V7B6ææ÷B&R&6¶VBWâ"¢F–ÖVÆ–æUö§6öâÒ—FVÒç÷‚'F–ÖVÆ–æUöÆ–væÖVçEö§6öâ"ÂæöæR¢–bF–ÖVÆ–æUö§6öã ¢G'“ ¢—FVÕ²'F–ÖVÆ–æUöÆ–væÖVçB%ÒÒÖVF–F–ÖVÆ–æTÆ–væÖVçE&VBæÖöFVÅ÷fÆ–FFR†§6öâæÆöG2‡F–ÖVÆ–æUö§6öâ’’æÖöFVÅöGV×‚¢W†6WB…G—TW'&÷"ÂfÇVTW'&÷"Â§6öâä¥4ôäFV6öFTW'&÷"“ ¢&—6R…EEW†6WF–öâ‡7FGW5ö6öFSÓC’ÂFWF–ÃÒ$ÖVF–F–ÖVÆ–æRÖWFFF—2–çfÆ–C²F†R&ö¦V7B6ææ÷B&R&6¶VBWâ"’g&öÒæöæP¢VÇ6S ¢—FVÕ²'F–ÖVÆ–æUöÆ–væÖVçB%ÒÒæöæP¢6fUöæÖRÒ—FVÕ²&÷&–v–æÅöæÖR%Òç&WÆ6R‚%ÅÂ"Â"ò"’ç7Æ—B‚"ò"•²ÓÐ¢–b6fUöæÖR–â‚""Â"â"Â"ââ"“ ¢6fUöæÖRÒ'6÷W&6R×f–FVò ¢&6†—fUöf–ÆW2æVæB‚†b&ÖVF–÷¶—FVÕ²v–Bu×Ò÷·6fUöæÖWÒ"Â6÷W&6U÷F‚’¢ÖVF–öÖæ–fW7BæVæB†—FVÒ ¢6Æ—öÖæ–fW7BÒµÐ¢f÷"&÷r–â6Æ—÷&÷w3 ¢—FVÒÒF–7B‡&÷r¢÷WGWE÷F‚ÒF‚†—FVÒç÷‚&÷WGWE÷F‚"’’ç&W6öÇfR‚¢–bæ÷B÷WGWE÷F‚æ—5÷&VÆF—fU÷Fò‡&ö÷B“ ¢&—6R…EEW†6WF–öâ‡7FGW5ö6öFSÓC’ÂFWF–ÃÒ$âW‡÷'B—2÷WG6–FRF†RÆö6ÂFFF—&V7F÷'’â"¢–bæ÷B÷WGWE÷F‚æ—5öf–ÆR‚“ ¢&—6R…EEW†6WF–öâ‡7FGW5ö6öFSÓC’ÂFWF–ÃÒ$âW‡÷'FVB6Æ——2Ö—76–æs²F†R&ö¦V7B6ææ÷B&R&6¶VBWâ"¢–b÷WGWE÷F‚ç7FB‚’ç7E÷6—¦RÒ—FVÕ²'6—¦Uö'—FW2%Ó ¢&—6R…EEW†6WF–öâ‡7FGW5ö6öFSÓC’ÂFWF–ÃÒ$âW‡÷'FVB6Æ—6†ævVBöâF—6³²F†R&ö¦V7B6ææ÷B&R&6¶VBWâ"¢—FVÕ²'6†#Sb%ÒÒ÷6†#Seöf–ÆR†÷WGWE÷F‚¢&6†—fUöf–ÆW2æVæB‚†b&6Æ—2÷¶—FVÕ²v–Bu×Òæ×B"Â÷WGWE÷F‚’¢6Æ—öÖæ–fW7BæVæB†—FVÒ ¢G&ç67&—EöÖæ–fW7BÒµÐ¢v—F‚6öææV7B‚’26öææV7F–öã ¢f÷"&÷r–âG&ç67&—F–öå÷&÷w3 ¢†—7F÷'•÷&÷w2Ò6öææV7F–öâæW†V7WFR€¢""%4TÄT5B‚ç6VvÖVçEö–æFW‚Â‚ç&Wf—6–öâÂ‚çFW‡BÂ‚æ7&VFVEöBÂ2æ7W'&VçE÷&Wf—6–öà¢e$ôÒG&ç67&—E÷6VvÖVçEöVF—Eö†—7F÷'’2€¢¤ô”âG&ç67&—E÷6VvÖVçEöVF—E÷7FFR20¢ôâ2çG&ç67&—F–öåö–BÒ‚çG&ç67&—F–öåö–BäB2ç6VvÖVçEö–æFW‚Ò‚ç6VvÖVçEö–æFW€¢t„U$R‚çG&ç67&—F–öåö–BÒòõ$DU"%’‚ç6VvÖVçEö–æFW‚Â‚ç&Wf—6–öâ"""À¢‡&÷u²&–B%ÒÂ’À¢’æfWF6†ÆÂ‚¢'•÷6VvÖVçC¢F–7E¶–çBÂF–7EÒÒ·Ð¢f÷"&Wf—6–öâ–â†—7F÷'•÷&÷w3 ¢–æFW‚Ò–çB‡&Wf—6–öå²'6VvÖVçEö–æFW‚%Ò¢w&÷WÒ'•÷6VvÖVçBç6WFFVfVÇB†–æFW‚Â°¢'6VvÖVçEö–æFW‚#¢–æFW‚À¢&7W'&VçE÷&Wf—6–öâ#¢–çB‡&Wf—6–öå²&7W'&VçE÷&Wf—6–öâ%Ò’À¢'&Wf—6–öç2#¢µÒÀ¢Ò¢w&÷W²'&Wf—6–öç2%ÒæVæB‡°¢'&Wf—6–öâ#¢–çB‡&Wf—6–öå²'&Wf—6–öâ%Ò’À¢'FW‡B#¢&Wf—6–öå²'FW‡B%ÒÀ¢&7&VFVEöB#¢&Wf—6–öå²&7&VFVEöB%ÒÀ¢Ò¢G&ç67&—EöÖæ–fW7BæVæB‡°¢¢§¶¶W“¢&÷u¶¶W•Òf÷"¶W’–â‚&–B"Â&ÖVF–ö–B"Â&ÆæwVvR"Â&ÆæwVvU÷&ö&&–Æ—G’"Â&ÖöFVÅöæÖR"Â&7&VFVEöB"—ÒÀ¢'6VvÖVçG2#¢§6öâæÆöG2‡&÷u²'6VvÖVçG5ö§6öâ%Ò’À¢&7%öÖWFFF#¢§6öâæÆöG2‡&÷u²&7%öÖWFFFö§6öâ%Ò’–b&÷u²&7%öÖWFFFö§6öâ%ÒVÇ6RæöæRÀ¢&VF—Eö†—7F÷'’#¢Æ—7B†'•÷6VvÖVçBçfÇVW2‚’’À¢Ò ¢Öæ–fW7BÒ°¢&f÷&ÖE÷fW'6–öâ#¢À¢'&ö¦V7B#¢°¢¢§¶¶W“¢&ö¦V7E÷&÷u¶¶W•Òf÷"¶W’–â‚&–B"Â&æÖR"Â&7&VFVEöB"Â'WFFVEöB"—ÒÀ¢&—5öff÷&—FR#¢&ööÂ‡&ö¦V7E÷&÷u²&—5öff÷&—FR%Ò’À¢&—5ö&6†—fVB#¢&ööÂ‡&ö¦V7E÷&÷u²&—5ö&6†—fVB%Ò’À¢'Fw2#¢§6öâæÆöG2‡&ö¦V7E÷&÷u²'Fw5ö§6öâ%Ò’À¢&6öÆÆV7F–öç2#¢·&÷u²&æÖR%Òf÷"&÷r–â6öÆÆV7F–öå÷&÷w5ÒÀ¢ÒÀ¢&ÖVF–#¢ÖVF–öÖæ–fW7BÀ¢&6Æ—2#¢6Æ—öÖæ–fW7BÀ¢'G&ç67&—F–öç2#¢G&ç67&—EöÖæ–fW7BÀ¢&6Æ—öG&gG2#¢¶F–7B‡&÷r’f÷"&÷r–âG&gE÷&÷w5ÒÀ¢&æ÷FW2#¢$Æö6Â&ö¦V7B&6·Wâ÷&–v–æÂÖVF–æBW‡÷'G2&R–æ6ÇVFVBv†Vâ&W6VçBâ"À¢Ð ¢&6·WöF—&V7F÷'’Ò&ö÷Bò&&6·W2 ¢&6·WöF—&V7F÷'’æÖ¶F—"‡&VçG3ÕG'VRÂW†—7Eöö³ÕG'VR¢†æFÆRÒFV×f–ÆRäæÖVEFV×÷&'”f–ÆR€¢&Vf—ƒÖb'&ö¦V7B×·&ö¦V7Eö–GÒÒ"Â7Vff—ƒÒ"ç¦—"ÂF—#Ö&6·WöF—&V7F÷'’ÂFVÆWFSÔfÇ6P¢¢&6†—fU÷F‚ÒF‚††æFÆRææÖR¢†æFÆRæ6Æ÷6R‚¢G'“ ¢v—F‚¦—f–ÆRå¦—f–ÆR†&6†—fU÷F‚Â'r"Â6ö×&W76–öã×¦—f–ÆRå¤•õ5Dõ$TB’2&6†—fS ¢&6†—fRçw&—FW7G"‚&Öæ–fW7Bæ§6öâ"Â§6öâæGV×2†Öæ–fW7BÂVç7W&Uö66–“ÔfÇ6RÂ–æFVçCÓ"’¢f÷"&6†—fUöæÖRÂ6÷W&6U÷F‚–â&6†—fUöf–ÆW3 ¢&6†—fRçw&—FR‡6÷W&6U÷F‚Â&6†—fUöæÖR¢W†6WBW†6WF–öã ¢&6†—fU÷F‚çVæÆ–æ²†Ö—76–æuöö³ÕG'VR¢&—6P ¢&WGW&âf–ÆU&W7öç6R€¢&6†—fU÷F‚À¢ÖVF–÷G—SÒ&Æ–6F–öâ÷¦—"À¢f–ÆVæÖSÖb&’×f–FVò×7GVF–ò×&ö¦V7B×·&ö¦V7Eö–GÒç¦—"À¢&6¶w&÷VæCÔ&6¶w&÷VæEF6²†&6†—fU÷F‚çVæÆ–æ²ÂÖ—76–æuöö³ÕG'VR’À¢  ¤æFVÆWFR‚"ö’÷c÷&ö¦V7G2÷·&ö¦V7Eö–GÒ"Â7FGW5ö6öFS×7FGW2ä…EEó#Eôäõô4ôåDTåB¦FVbFVÆWFU÷&ö¦V7B‡&ö¦V7Eö–C¢7G"’Óâ&W7öç6S ¢v—F‚6öææV7B‚’26öææV7F–öã ¢6öææV7F–öâæW†V7WFR‚$$Tt”â”ÔÔTD”DR"¢7F—fU÷F6²Ò6öææV7F–öâæW†V7WFR€¢"" ¢4TÄT5Be$ôÒF6·0¢t„U$R&ö¦V7Eö–BÒòäB7FGW2”â‚wVWVVBrÂw'Vææ–ærrÂv6æ6VÅ÷&WVW7FVBr¢Ä”Ô•B¢"""À¢‡&ö¦V7Eö–BÂ’À¢’æfWF6†öæR‚¢–b7F—fU÷F6³ ¢&—6R…EEW†6WF–öâ€¢7FGW5ö6öFSÓC’À¢FWF–ÃÒ$6ææ÷BFVÆWFR&ö¦V7Bv†–ÆRÆö6ÂF6²—27F—fRâ6æ6VÂ—BæBv—BVçF–Â—B7F÷2â"À¢¢7W'6÷"Ò6öææV7F–öâæW†V7WFR‚$DTÄUDRe$ôÒ&ö¦V7G2t„U$R–BÒò"Â‡&ö¦V7Eö–BÂ’¢–b7W'6÷"ç&÷v6÷VçBÓÒ ¢&—6R…EEW†6WF–öâ‡7FGW5ö6öFSÓCBÂFWF–ÃÒ%&ö¦V7Bæ÷Bf÷VæB"¢6‡WF–Âç&×G&VR†FFöF—&V7F÷'’‚’ò&ÖVF–"ò&ö¦V7Eö–BÂ–væ÷&UöW'&÷'3ÕG'VR¢6‡WF–Âç&×G&VR†FFöF—&V7F÷'’‚’ò&W‡÷'G2"ò&ö¦V7Eö–BÂ–væ÷&UöW'&÷'3ÕG'VR¢&WGW&â&W7öç6R‡7FGW5ö6öFS×7FGW2ä…EEó#Eôäõô4ôåDTåB Ð