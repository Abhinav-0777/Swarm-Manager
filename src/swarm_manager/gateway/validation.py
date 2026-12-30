# src/swarm_manager/gateway/validation.py
import json

from fastapi import HTTPException, Request
from src.swarm_manager.logger import logging
from src.swarm_manager.utils import load_config

config = load_config()


def check_content_length(content_length: str | None) -> None:
    """Reject early if the Content-Length header claims a body over the size limit.

    The header is only a claim by the client, so this is a cheap shortcut. The
    real check is check_body_size. A missing or non-numeric header is ignored.

    Args:
        content_length: Raw value of the Content-Length header, or None.

    Raises:
        HTTPException: 413 if the declared size exceeds MAX_BODY_BYTES.
    """
    if content_length and content_length.isdigit() and int(content_length) > config["MAX_BODY_BYTES"]:
        raise HTTPException(status_code=413, detail="request body too large")


def check_body_size(raw: bytes) -> None:
    """Reject the request if the bytes actually received exceed the size limit.

    Args:
        raw: The request body exactly as received.

    Raises:
        HTTPException: 413 if len(raw) exceeds MAX_BODY_BYTES.
    """
    if len(raw) > config["MAX_BODY_BYTES"]:
        raise HTTPException(status_code=413, detail="request body too large")


def parse_raw_bytes(raw: bytes) -> dict:
    """Parse the raw body as JSON and make sure it is a JSON object.

    Args:
        raw: The request body exactly as received.

    Returns:
        The parsed body as a dict.

    Raises:
        HTTPException: 400 if the body is not valid JSON, or is valid JSON but
            not an object (for example a list or a string).
    """
    try:
        body = json.loads(raw)
    except ValueError:
        raise HTTPException(status_code=400, detail="request body is not valid JSON") from None
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="request body must be a JSON object")
    return body


def check_model(body: dict) -> None:
    """Check that 'model' is a non-empty string and is in the allowlist.

    Args:
        body: The parsed request body.

    Raises:
        HTTPException: 400 if 'model' is missing, not a string, or blank.
            403 if the model is not in ALLOWED_MODELS.
    """
    model = body.get("model")
    if not isinstance(model, str) or not model.strip():
        raise HTTPException(status_code=400, detail="'model' is required")
    if model not in config["ALLOWED_MODELS"]:
        raise HTTPException(status_code=403, detail="model not allowed")


def check_messages(body: dict) -> None:
    """Check that 'messages' is a non-empty list of well-formed message objects.

    Each message must be a dict with a role listed in VALID_ROLES and a content
    that is a string, a list (for multimodal parts), or None (for tool calls).

    Args:
        body: The parsed request body.

    Raises:
        HTTPException: 400 if 'messages' is missing or empty, or any message is
            not an object, has an invalid role, or has invalid content.
    """
    messages = body.get("messages")
    if not isinstance(messages, list) or not messages:
        raise HTTPException(status_code=400, detail="'messages' must be a non-empty list")

    for i, message in enumerate(messages):
        if not isinstance(message, dict):
            raise HTTPException(status_code=400, detail=f"messages[{i}] must be an object")
        if message.get("role") not in config["VALID_ROLES"]:
            raise HTTPException(status_code=400, detail=f"messages[{i}] has an invalid role")
        if not isinstance(message.get("content"), (str, list, type(None))):
            raise HTTPException(status_code=400, detail=f"messages[{i}] has invalid content")


def check_stream(body: dict) -> None:
    """Check that 'stream' is a boolean and is not true.

    Streaming is rejected because the proxy cannot yet read token usage or tool
    calls from a streamed reply. Remove the second check when streaming is supported.

    Args:
        body: The parsed request body.

    Raises:
        HTTPException: 400 if 'stream' is not a boolean, or if it is true.
    """
    stream = body.get("stream", False)
    if not isinstance(stream, bool):
        raise HTTPException(status_code=400, detail="'stream' must be a boolean")
    if stream:
        raise HTTPException(status_code=400, detail="streaming is not supported yet")


def check_tools(body: dict) -> None:
    """Allow only local function tools in the request.

    Built-in tools such as 'browser_search' or 'code_interpreter' run on the
    provider's servers, which would bypass the proxy's egress controls.

    Args:
        body: The parsed request body.

    Raises:
        HTTPException: 400 if 'tools' is not a list, or any entry is not an
            object with type 'function'. A missing or null field is allowed.
    """

    tools = body.get("tools")
    if tools is None:
        return
    if not isinstance(tools, list) or any(
        not isinstance(t, dict) or t.get("type") != "function" for t in tools
    ):
        raise HTTPException(status_code=400, detail="only function tools are allowed")


def check_max_tokens(body: dict) -> None:
    """Check the token limit fields, if present.

    Applies to both 'max_tokens' and 'max_completion_tokens'.

    Args:
        body: The parsed request body.

    Raises:
        HTTPException: 400 if either field is not a positive integer, or exceeds
            MAX_TOKENS_CAP. A missing field is allowed.
    """

    for i in ["max_tokens", "max_completion_tokens"]:
        max_tokens = body.get(i)
        if max_tokens is None:
            continue
        if isinstance(max_tokens, bool) or not isinstance(max_tokens, int) or max_tokens < 1:
            raise HTTPException(status_code=400, detail=f"'{i}' must be a positive integer")
        if max_tokens > config["MAX_TOKENS_CAP"]:
            raise HTTPException(
                status_code=400,
                detail=f"'{i}' must be at most {config['MAX_TOKENS_CAP']}",
            )


async def read_and_validate(request: Request, request_id: str, agent_id: str) -> dict:
    """Read the request body, run every check in order, and return the parsed body.

    Checks run cheapest first: declared size, real size, JSON parsing, then the
    individual fields. Any failure is logged with the request and agent IDs and
    re-raised with an X-Request-ID header so the caller can match it to the logs.

    Args:
        request: The incoming FastAPI request.
        request_id: Short ID for this request, used in logs and response headers.
        agent_id: The authenticated agent making the request.

    Returns:
        The validated request body as a dict.

    Raises:
        HTTPException: 400 for a malformed body or field, 403 for a model that is
            not allowed, 413 for a body that is too large.
    """

    try:
        check_content_length(request.headers.get("Content-Length"))

        raw = await request.body()
        check_body_size(raw)

        body = parse_raw_bytes(raw)
        check_model(body)
        check_messages(body)
        check_stream(body)
        check_max_tokens(body)
        check_tools(body)

        return body

    except HTTPException as exc:
        logging.warning(
            "[%s] agent=%s rejected: status=%s reason=%s",
            request_id, agent_id, exc.status_code, exc.detail,
        )
        raise HTTPException(
            status_code=exc.status_code,
            detail=exc.detail,
            headers={"X-Request-ID": request_id},
        ) from None
