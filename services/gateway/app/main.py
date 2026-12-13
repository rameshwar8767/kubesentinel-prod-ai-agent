"""KubeSentinel FastAPI Gateway entrypoint."""

from typing import Annotated
import uuid

from fastapi import Depends, FastAPI, HTTPException, Request, status
from pydantic import BaseModel, Field

from services.gateway.app.audit import record_audit_event
from services.gateway.app.auth import (
    AgentTarget,
    AuthenticatedUser,
    authenticate_local_user,
    create_access_token,
    get_current_user,
    is_agent_allowed,
)
from services.gateway.app.config import GatewaySettings, get_settings
from services.gateway.app.guardrails import evaluate_prompt
from services.gateway.app.rate_limit import SlidingWindowRateLimiter

app = FastAPI(
    title="KubeSentinel Gateway",
    description="Authenticated, rate-limited, guardrail-enforced entrypoint for KubeSentinel AI agents.",
    version="0.1.0",
)

_rate_limiter: SlidingWindowRateLimiter | None = None


def get_rate_limiter(
    settings: Annotated[GatewaySettings, Depends(get_settings)],
) -> SlidingWindowRateLimiter:
    """Provide a singleton rate limiter initialized from settings."""
    global _rate_limiter
    if _rate_limiter is None:
        _rate_limiter = SlidingWindowRateLimiter(
            max_requests=settings.rate_limit_requests,
            window_seconds=settings.rate_limit_window_seconds,
        )
    return _rate_limiter


class TokenRequest(BaseModel):
    """Local development credentials payload."""

    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class TokenResponse(BaseModel):
    """JWT access token response."""

    access_token: str
    token_type: str = "bearer"
    role: str


class AgentQueryRequest(BaseModel):
    """Authorized request targeting a specific KubeSentinel agent."""

    target_agent: AgentTarget = AgentTarget.TRIAGE
    namespace: str = Field(default="demo-workloads", min_length=1, max_length=63, pattern=r"^[a-z0-9-]+$")
    prompt: str = Field(min_length=1, max_length=4000)


class AgentQueryResponse(BaseModel):
    """Gateway-validated response envelope."""

    request_id: str
    actor: str
    role: str
    target_agent: str
    namespace: str
    status: str
    message: str


@app.get("/healthz", tags=["health"])
def healthz() -> dict[str, str]:
    """Liveness probe endpoint."""
    return {"status": "ok"}


@app.get("/readyz", tags=["health"])
def readyz(settings: Annotated[GatewaySettings, Depends(get_settings)]) -> dict[str, str]:
    """Readiness probe verifying configuration loaded cleanly."""
    return {"status": "ready", "environment": settings.environment}


@app.post("/api/v1/auth/token", response_model=TokenResponse, tags=["auth"])
def issue_local_token(
    body: TokenRequest,
    settings: Annotated[GatewaySettings, Depends(get_settings)],
) -> TokenResponse:
    """Issue a signed JWT in local/staging dev; disabled in production (use OIDC/IdP)."""
    if settings.environment == "production":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Local password token endpoint is disabled in production.",
        )

    user = authenticate_local_user(body.username, body.password)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password.",
        )

    token = create_access_token(user, settings)
    return TokenResponse(access_token=token, role=user.role.value)


@app.post("/api/v1/agent/query", response_model=AgentQueryResponse, tags=["agents"])
def query_agent(
    request: Request,
    body: AgentQueryRequest,
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    settings: Annotated[GatewaySettings, Depends(get_settings)],
    limiter: Annotated[SlidingWindowRateLimiter, Depends(get_rate_limiter)],
) -> AgentQueryResponse:
    """Authenticate, rate-limit, authorize, validate, and audit an agent request."""
    request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())

    allowed_rate, retry_after = limiter.allow_request(user.username)
    if not allowed_rate:
        record_audit_event(
            request_id=request_id,
            actor=user.username,
            role=user.role.value,
            target_agent=body.target_agent.value,
            namespace=body.namespace,
            decision="deny",
            reason="rate_limit_exceeded",
            prompt=body.prompt,
        )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded.",
            headers={"Retry-After": str(retry_after)},
        )

    if not is_agent_allowed(user.role, body.target_agent):
        record_audit_event(
            request_id=request_id,
            actor=user.username,
            role=user.role.value,
            target_agent=body.target_agent.value,
            namespace=body.namespace,
            decision="deny",
            reason="rbac_agent_forbidden",
            prompt=body.prompt,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Role '{user.role.value}' is not authorized to invoke '{body.target_agent.value}'.",
        )

    guardrail = evaluate_prompt(body.prompt, max_length=settings.max_prompt_length)
    if not guardrail.allowed:
        record_audit_event(
            request_id=request_id,
            actor=user.username,
            role=user.role.value,
            target_agent=body.target_agent.value,
            namespace=body.namespace,
            decision="deny",
            reason=f"guardrail:{guardrail.rule_id}",
            prompt=body.prompt,
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=guardrail.reason,
        )

    record_audit_event(
        request_id=request_id,
        actor=user.username,
        role=user.role.value,
        target_agent=body.target_agent.value,
        namespace=body.namespace,
        decision="allow",
        reason="authorized",
        prompt=body.prompt,
    )

    return AgentQueryResponse(
        request_id=request_id,
        actor=user.username,
        role=user.role.value,
        target_agent=body.target_agent.value,
        namespace=body.namespace,
        status="accepted",
        message=(
            f"Gateway accepted request for '{body.target_agent.value}' in namespace '{body.namespace}'. "
            "Agent execution backend will be attached in Milestone 3."
        ),
    )
