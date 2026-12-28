import os
import yaml
import json
from dotenv import load_dotenv

from src.swarm_manager.logger import logging


def load_config(config_path: str = "config.yaml") -> dict:
    try:
        with open(config_path, "r", encoding="utf-8") as f:
            config = yaml.safe_load(f)
            return config if config is not None else {}

    except FileNotFoundError:
        logging.exception(f"Configuration file not found at: {config_path}")
        raise

    except yaml.YAMLError:
        logging.exception(f"Failed to parse YAML syntax in: {config_path}")
        raise

    except Exception:
        logging.exception(f"Unexpected error while loading config from: {config_path}")
        raise


def load_agent_hashes(env_var: str = "AGENT_TOKEN_HASHES") -> dict[str, str]:
    """Parse a JSON env var (sha256 hash -> agent_id). Fails fast at startup."""
    try:
        raw = os.environ[env_var]
    except KeyError as exc:
        logging.error("%s is not set (is .env.proxy loaded?)", env_var)
        raise RuntimeError(f"{env_var} is not set") from exc

    try:
        hashes = json.loads(raw)
    except ValueError as exc:
        logging.error("%s is not valid JSON", env_var)
        raise RuntimeError(f"{env_var} is not valid JSON") from exc

    if not isinstance(hashes, dict) or not hashes:
        logging.error("%s must be a non-empty JSON object", env_var)
        raise RuntimeError(f"{env_var} must be a non-empty JSON object")

    logging.info("loaded %d agent token hash(es) from %s", len(hashes), env_var)
    
    return hashes