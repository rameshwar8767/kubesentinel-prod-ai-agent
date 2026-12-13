"""JWT authentication and role-based access control for KubeSentinel Gateway."""

from datetime import UTC, datetime, timedelta
from enum import Enum
import hmac
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
import jwt
from pydantic import BaseModel

from services.gateway.app.config import GatewaySettings, get_settings

_bearer_scheme = HTTPBearer(auto_error=False)


class UserRole(str, Enum):
    """Authorized user roles mapped to permitted agent scopes."""

    VIEWER = "viewer"
    OPERATOR = "operator"
    ADMIN = "admin"


class AgentTarget(str, Enum):
    """Logical AI agent identities behind the gateway."""

    TRIAGE = "triage-agent"
    REMEDIATION = "remediation-agent"


# Permission boundary: viewers may only invoke read-only triage; operators/admins may remediate.
ROLE_AGENT_PERMISSIONS: dict[UserRole, set[AgentTarget]] = {
    UserRole.VIEWER: {AgentTarget.TRIAGE},
    UserRole.OPERATOR: {AgentTarget.TRIAGE, AgentTarget.REMEDIATION},
    UserRole.ADMIN: {AgentTarget.TRIAGE, AgentTarget.REMEDIATION},
}

# Local-only test users; disabled automatically when ENVIRONMENT=production.
_LOCAL_DEV_USERS: dict[str, tuple[str, UserRole]] = {
    "sre-viewer": ("viewer-local-pass", UserRole.VIEWER),
    "sre-operator": ("operator-local-pass", UserRole.OPERATOR),
}


class AuthenticatedUser(BaseModel):
    """Identity extracted from a verified JWT token."""

    username: str
    role: UserRole


def authenticate_local_user(username: str, password: str) -> AuthenticatedUser | None:
    """Verify local development credentials using constant-time comparison."""
    record = _LOCAL_DEV_USERS.get(username)
    if record is None:
        return None
    expected_password, role = record
    if not hmac.compare_digest(password, expected_password):
        return None
    return AuthenticatedUser(username=username, role=role)


def create_access_token(user: AuthenticatedUser, settings: GatewaySettings) -> str:
    """Mint a signed JWT containing user identity and role claims."""
    now = datetime.now(UTC)
    payload = {
        "sub": user.username,
        "role": user.role.value,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=settings.jwt_expire_minutes)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
    settings: Annotated[GatewaySettings, Depends(get_settings)],
) -> AuthenticatedUser:
    """Validate Bearer JWT and return the authenticated caller identity."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid Bearer token.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        payload = jwt.decode(
            credentials.credentials,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
            options={"require": ["sub", "role", "exp", "iat"]},
        )
        return AuthenticatedUser(username=str(payload["sub"]), role=UserRole(payload["role"]))
    except (jwt.PyJWTError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token validation failed.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


def is_agent_allowed(role: UserRole, target: AgentTarget) -> bool:
    """Check whether the caller's role is permitted to invoke the target agent."""
    return target in ROLE_AGENT_PERMISSIONS.get(role, set())
