from fastapi import HTTPException

from src.swarm_manager.logger import logging
from src.swarm_manager.utils import load_config


config = load_config()

CURRENT_BUDGET_OF_AGENTS = {
    "AGENT1": 0.0,
    "AGENT2": 0.0,
    "AGENT3": 0.0,
    "AGENT4": 0.0,
    "AGENT5": 0.0,
}


def check_budget(request_id: str, agent_id: str) -> None:
    """Block the request if the agent has already used up its budget.

    Args:
        request_id: Short ID for this request, used in logs and response headers.
        agent_id: The authenticated agent making the request.

    Raises:
        HTTPException: 429 if the agent's spend has reached its limit.
    """

    spent = CURRENT_BUDGET_OF_AGENTS.get(agent_id, 0.0)
    limit = config["AGENT_BUDGET"].get(agent_id, 0.0)

    if spent >= limit:
        logging.warning("[%s] agent=%s budget exceeded: spent=%.6f limit=%.6f",
                        request_id, agent_id, spent, limit)
        raise HTTPException(
            status_code=429,
            detail="your budget is over",
            headers={"X-Request-ID": request_id},
        )


def calculate_cost(usage: dict) -> float:
    """Calculate the virtual USD cost of a request from its token usage.

    Args:
        usage: The usage dict from the upstream response, containing
            'prompt_tokens' and 'completion_tokens'.

    Returns:
        The total cost for the request as a float.
    """
    
    cost_per_request = config["COST_PER_REQUEST"]

    input_tokens = usage.get("prompt_tokens", 0) / 1000000
    input_tokens_cost_per_1m = cost_per_request["input_per_1m"]

    output_tokens = usage.get("completion_tokens", 0) / 1000000
    output_tokens_cost_per_1m = cost_per_request["output_per_1m"]

    total_cost = (input_tokens * input_tokens_cost_per_1m) + (output_tokens * output_tokens_cost_per_1m)
    return round(total_cost, 6)


def update_current_budget(agent_id: str, total_cost: float) -> None:
    """Add the request cost to the agent's cumulative spent total.

    Args:
        agent_id: The authenticated agent making the request.
        total_cost: The calculated cost of the completed request.
    """
    
    CURRENT_BUDGET_OF_AGENTS[agent_id] = round(
        CURRENT_BUDGET_OF_AGENTS.get(agent_id, 0.0) + total_cost, 6
    )


def record_usage(request_id: str, agent_id: str, usage: dict) -> str | None:
    """Record the cost of a completed call and report if the budget is used up.

    Args:
        request_id: Short ID for this request, used in logs.
        agent_id: The authenticated agent making the request.
        usage: The usage dict from the upstream response.

    Returns:
        A warning message if the budget is now used up, otherwise None.
    """

    update_current_budget(agent_id, calculate_cost(usage))

    spent = CURRENT_BUDGET_OF_AGENTS[agent_id]
    limit = config["AGENT_BUDGET"].get(agent_id, 0.0)

    if spent >= limit:
        logging.warning("[%s] agent=%s budget used up: spent=%.6f limit=%.6f",
                        request_id, agent_id, spent, limit)
        return "your budget is over"
    
    return None
