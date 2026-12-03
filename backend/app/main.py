import os
from collections.abc import Callable
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field, ValidationError

from app.ask import AnthropicHelper, AskRequest, LLMClient, build_messages, build_system_prompt
from app.comparison.agent import ComparisonAgent, ComparisonError
from app.models import Profile
from app.content import get_statement
from app.geocode import NO_MATCH, NOT_IN_CO, SERVICE_ERROR, CensusGeocoder, GeocodeError
from app.ratelimit import RateLimiter
from app.research.chat import CHAT_UNAVAILABLE, AnthropicChatModel, ChatAgent, ChatRequest, chat_events
from app.research.contests import UNKNOWN_CONTEST, ContestError
from app.research.models import ResearchResult
from app.research.search import default_provider
from app.research.service import ResearchService, ServiceError
from app.research.store import CachingFetcher

GEOCODE_STATUS = {NOT_IN_CO: 422, NO_MATCH: 404, SERVICE_ERROR: 502}


class GeocodeRequest(BaseModel):
    address: str = Field(min_length=3, max_length=200)


class CompareRequest(BaseModel):
    contest_id: str = Field(min_length=1, max_length=200)
    profile: Any = None  # validated in the route: a missing or invalid profile is needs_profile, not a 422


def parse_profile(raw: Any) -> Profile | None:
    try:
        return Profile.model_validate(raw) if raw is not None else None
    except ValidationError:
        return None


def client_key(request: Request) -> str:
    if os.environ.get("KYV_TRUST_FORWARDED", "1") == "1":
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            return forwarded.split(",")[-1].strip()
    return request.client.host if request.client else "unknown"


def create_app(
    geocoder=None,
    helper: LLMClient | None = None,
    limiter: RateLimiter | None = None,
    research: ResearchService | None = None,
    build_limiter: RateLimiter | None = None,
    comparison: ComparisonAgent | None = None,
    compare_limiter: RateLimiter | None = None,
    chat_limiter: RateLimiter | None = None,
    chat_agent_factory: Callable[[], ChatAgent] | None = None,
    chat_configured: Callable[[], bool] | None = None,
) -> FastAPI:
    app = FastAPI(title="Know Your Vote CO")
    geocoder = geocoder or CensusGeocoder()
    helper = helper or AnthropicHelper()
    limiter = limiter or RateLimiter()
    build_limiter = build_limiter or RateLimiter(limit=5, window_seconds=3600.0)  # new research builds per client
    compare_limiter = compare_limiter or RateLimiter(limit=30, window_seconds=600.0)
    chat_limiter = chat_limiter or RateLimiter()  # 20 questions per client per 10 minutes, like /survey/ask
    chat_configured = chat_configured or (lambda: bool(os.environ.get("ANTHROPIC_API_KEY")))
    services: dict = {"research": research, "chat_model": None}

    def research_service() -> ResearchService:
        # Created on first use, so importing the app does not open the research database.
        if services["research"] is None:
            services["research"] = ResearchService.default()
        return services["research"]

    comparison = comparison or ComparisonAgent(research=research_service)

    def chat_agent() -> ChatAgent:
        if chat_agent_factory is not None:
            return chat_agent_factory()
        if services["chat_model"] is None:
            services["chat_model"] = AnthropicChatModel()
            services["chat_search"] = default_provider()
        store = research_service().store
        # The chat can search the web when the stored research does not answer (RESEARCH_SPEC.md 9.2 step 4).
        # Without the search key, search_web returns an error and the model says what the sources do not cover.
        return ChatAgent(
            model_client=services["chat_model"], store=store, search=services["chat_search"], fetcher=CachingFetcher(store)
        )

    @app.get("/health")
    async def health():
        return {"ok": True}

    @app.post("/geocode")
    async def geocode(body: GeocodeRequest):
        try:
            result = await geocoder.lookup(body.address)
        except GeocodeError as error:
            raise HTTPException(status_code=GEOCODE_STATUS[error.code], detail={"code": error.code})
        return result.as_dict()

    @app.post("/survey/ask")
    async def ask(body: AskRequest, request: Request):
        statement = get_statement(body.statement_id)
        if statement is None:
            raise HTTPException(status_code=400, detail={"code": "INVALID_STATEMENT"})
        if not limiter.allow(client_key(request)):
            raise HTTPException(status_code=429, detail={"code": "RATE_LIMITED"})
        if isinstance(helper, AnthropicHelper) and not helper.configured:
            raise HTTPException(status_code=502, detail={"code": "HELPER_UNAVAILABLE"})
        chunks = helper.stream(build_system_prompt(statement), build_messages(body)).__aiter__()
        try:
            first = await chunks.__anext__()
        except StopAsyncIteration:
            first = ""
        except Exception:
            raise HTTPException(status_code=502, detail={"code": "MODEL_ERROR"})

        async def body_stream():
            if first:
                yield first
            try:
                async for chunk in chunks:
                    yield chunk
            except Exception:
                return

        return StreamingResponse(body_stream(), media_type="text/plain; charset=utf-8")

    @app.get("/research/{contest_id}", response_model=ResearchResult)
    async def research(contest_id: str, request: Request, cached_only: bool = Query(False)):
        """The stored research for a contest, building it first if needed (RESEARCH_SPEC.md section 11)."""
        try:
            return await research_service().get(
                contest_id, cached_only=cached_only, allow_build=lambda: build_limiter.allow(client_key(request))
            )
        except ServiceError as error:
            raise HTTPException(status_code=error.status, detail={"code": error.code})

    @app.post("/compare")
    async def compare(body: CompareRequest, request: Request):
        """How the voter's profile relates to the stored research for one contest (Instructions.md).
        The request body holds the profile, so it is never logged or stored."""
        if not compare_limiter.allow(client_key(request)):
            raise HTTPException(status_code=429, detail={"code": "RATE_LIMITED"})
        try:
            result = await comparison.compare(parse_profile(body.profile), body.contest_id)
        except ServiceError as error:
            raise HTTPException(status_code=error.status, detail={"code": error.code})
        except ComparisonError as error:
            raise HTTPException(status_code=502, detail={"code": error.code})
        return JSONResponse(result.model_dump(mode="json"))

    @app.post("/chat")
    async def chat(body: ChatRequest, request: Request):
        """Answers one question about one contest as Server-Sent Events (RESEARCH_SPEC.md section 9)."""
        service = research_service()
        try:
            contest = service.contests(body.contest_id)
        except ContestError as error:
            if error.code == UNKNOWN_CONTEST:
                raise HTTPException(status_code=404, detail={"code": UNKNOWN_CONTEST})
            raise HTTPException(status_code=502, detail={"code": CHAT_UNAVAILABLE})
        key = client_key(request)
        if not chat_limiter.allow(key):
            raise HTTPException(status_code=429, detail={"code": "RATE_LIMITED"})
        if not chat_configured():
            raise HTTPException(status_code=502, detail={"code": CHAT_UNAVAILABLE})
        events = chat_events(
            contest=contest, request=body, service=service, agent_factory=chat_agent,
            allow_build=lambda: build_limiter.allow(key),
        )
        return StreamingResponse(
            events, media_type="text/event-stream", headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"}
        )

    return app


app = create_app()
