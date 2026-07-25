"""Optional shared-token guard for the local review console."""

from __future__ import annotations

import hmac
import os
from typing import Annotated

from fastapi import Header, HTTPException


def review_auth_required() -> bool:
    return bool(os.getenv("CAREER_REVIEW_ADMIN_TOKEN", "").strip())


def require_review_token(
    supplied: Annotated[str | None, Header(alias="X-Review-Token")] = None,
) -> None:
    """Require a shared token only when an operator configured one.

    An unset token keeps the zero-configuration local competition demo usable.
    Deployments reachable by anyone else should always configure the variable.
    """

    configured = os.getenv("CAREER_REVIEW_ADMIN_TOKEN", "").strip()
    if not configured:
        return
    if supplied is None or not hmac.compare_digest(configured, supplied):
        raise HTTPException(
            status_code=401, detail="review token is missing or invalid"
        )
