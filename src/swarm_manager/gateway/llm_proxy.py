import asyncio
import json
import os
import time
import uuid
from collections import defaultdict

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from src.swarm_manager.core.http_client import lifespan
from src.swarm_manager.guards.timeout_guard import check_blocked, record_timeout, reset_timeouts
from src.swarm_manager.gateway.auth import authenticate
from src.swarm_manager.gateway.budget import check_budget, record_usage
from src.swarm_manager.gateway.validation import read_and_validate
from src.swarm_manager.logger import logging
from src.swarm_manager.utils import load_config

load_dotenv(".env.proxy", override=True)

config = load_config()

GROQ_API_KEY = os.environ["GROQ_API_KEY"]

logging.info("starting proxy: path=%s upstream=%s", config["LLM_PROXY_PATH"], config["UPSTREAM_URL"])

app = FastAPI(lifespan=lifespan)

agent_locks: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)


def _error(status: int, message: str, request_id: str) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={"error": {"message": message}},
        headers={"X-Request-ID": request_id},
    )


def _usage(content: bytes) -> dict:
    """Upstream reply se token usage, ya {} agar usage nahi hai."""
    try:
        usage = json.loads(content).get("usage")
    except (ValueError, AttributeError):
        return {}
    return usage if isinstance(usage, dict) else {}


@app.get("/health")
def health():
    return {"status": "Ok"}


@app.post(config["LLM_PROXY_PATH"])
async def llm_proxy(request: Request):

    request_id = uuid.uuid4().hex[:8]
    agent_id = authenticate(request=request, request_id=request_id)

    body = await read_and_validate(request=request, request_id=request_id, agent_id=agent_id)

    MAX_TOKENS_CAP = config["MAX_TOKENS_CAP"]
    other = body.pop("max_tokens", None)
    requested_number_of_tokens = body.pop("max_completion_tokens", None) or other

    if not isinstance(requested_number_of_tokens, int) or requested_number_of_tokens < 1:
        requested_number_of_tokens = MAX_TOKENS_CAP

    body["max_completion_tokens"] = min(requested_number_of_tokens, MAX_TOKENS_CAP)

    async with agent_locks[agent_id]:

        check_blocked(
            request_id=request_id,
            agent_id=agent_id
        )

        check_budget(
            request_id=request_id,
            agent_id=agent_id
        )

        logging.info("[%s] agent=%s request: model=%s messages=%s",
                    request_id, agent_id, body["model"], len(body["messages"]))

        headers = {"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"}
        started = time.perf_counter()

        try:
            llm_response = await request.app.state.client.post(config["UPSTREAM_URL"], json=body, headers=headers)
        except httpx.ReadTimeout:
            record_timeout(agent_id=agent_id)
            logging.error("[%s] agent=%s read timeout", request_id, agent_id)
            return _error(504, "upstream did not respond in time", request_id)
        except httpx.TimeoutException:
            logging.error("[%s] upstream timeout after %.1fs", request_id, time.perf_counter() - started)
            return _error(504, "upstream did not respond in time", request_id)
        except httpx.HTTPError as exc:
            logging.error("[%s] upstream unreachable: %s", request_id, type(exc).__name__)
            return _error(502, "could not reach the upstream", request_id)
        except Exception:
            logging.exception("[%s] unexpected internal error", request_id)
            return _error(500, "internal server error", request_id)

        latency_ms = (time.perf_counter() - started) * 1000
        usage = _usage(llm_response.content)

        log = logging.info if llm_response.status_code < 400 else logging.warning
        log("[%s] agent=%s response: status=%s latency_ms=%.0f prompt_tokens=%s completion_tokens=%s",
            request_id, agent_id, llm_response.status_code, latency_ms,
            usage.get("prompt_tokens", "?"), usage.get("completion_tokens", "?"))

        reset_timeouts(agent_id=agent_id)

        warning = record_usage(request_id, agent_id, usage)

        reply_headers = {"X-Request-ID": request_id}
        if warning:
            reply_headers["X-Budget-Warning"] = warning

    return Response(
        content=llm_response.content,
        status_code=llm_response.status_code,
        media_type="application/json",
        headers=reply_headers
    )
