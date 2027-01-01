import time

from fastapi import HTTPException
from src.swarm_manager.logger import logging
from src.swarm_manager.utils import load_config

config = load_config()

agent_timeout_counts: dict[str, int] = {}
blocked_until: dict[str, float] = {}


def check_blocked(request_id: str, agent_id: str) -> None:
    """Raise 429 if the agent is currently blocked."""
    if time.monotonic() < blocked_until.get(agent_id, 0):
        logging.warning("[%s] agent=%s is blocked", request_id, agent_id)
        raise HTTPException(
            status_code=429,
            detail="blocked after repeated timeouts",
            headers={"X-Request-ID": request_id},
        )


def record_timeout(agent_id: str) -> None:
    """Count a read timeout and block the agent at the limit."""
    agent_timeout_counts[agent_id] = agent_timeout_counts.get(agent_id, 0) + 1
    if agent_timeout_counts[agent_id] >= config['MAX_TIMEOUT']:
        blocked_until[agent_id] = time.monotonic() + config["BLOCK_TIME_SEC"]
        agent_timeout_counts[agent_id] = 0


def reset_timeouts(agent_id: str) -> None:
    """Clear the count after Groq replies."""
    agent_timeout_counts.pop(agent_id, None)
