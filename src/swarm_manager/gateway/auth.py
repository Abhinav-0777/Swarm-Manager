import hashlib
import hmac
import secrets

from dotenv import load_dotenv
from fastapi import HTTPException, Request
from src.swarm_manager.logger import logging
from src.swarm_manager.utils import load_agent_hashes

load_dotenv(".env.proxy", override=True)

def generate_hash() -> tuple[str, str]:
    """Generate a new agent token and its SHA-256 hash.

    The raw token is given to the agent once and is never stored by the proxy.
    Only the hash goes into AGENT_TOKEN_HASHES in .env.proxy.

    Returns:
        A (raw_key, hashed_key) tuple. raw_key looks like "sk-agent-<random>"
        and is secret. hashed_key is the lowercase 64-character hex digest.
    """
    raw_key = f"sk-agent-{secrets.token_urlsafe(32)}"
    hashed_key = hashlib.sha256(raw_key.encode()).hexdigest()
    return raw_key, hashed_key


AGENT_TOKEN_HASHES = load_agent_hashes()

def authenticate(request: Request, request_id: str) -> str:
    """Return the agent_id for a valid bearer token, else raise 401."""

    reason = "unknown"
    unauthorized = HTTPException(
        status_code=401,
        detail="Invalid agent token found",
        headers={"X-Request-ID": request_id, "WWW-Authenticate": "Bearer"},
    )

    try:
        auth = request.headers.get("Authorization", "")
        if not auth:
            reason = "no Authorization header"
            raise unauthorized

        scheme, _, token = auth.partition(" ")
        if scheme.lower() != "bearer" or not token:
            reason = "malformed Authorization header"
            raise unauthorized

        calculated_hash = hashlib.sha256(token.encode()).hexdigest()
        for stored_hash, agent_id in AGENT_TOKEN_HASHES.items():
            if hmac.compare_digest(calculated_hash, stored_hash.lower()):
                logging.info("[%s] auth ok: agent=%s", request_id, agent_id)
                return agent_id

        reason = "unknown token"
        raise unauthorized

    except HTTPException as exc:
        client = request.client.host if request.client else ""
        logging.warning("[%s] auth failed (%s): client=%s status=%s", request_id, reason, client, exc.status_code)
        raise

    except Exception:
        logging.exception("[%s] unexpected error during auth", request_id)
        raise HTTPException(
            status_code=500,
            detail="internal server error",
            headers={"X-Request-ID": request_id},
        )
