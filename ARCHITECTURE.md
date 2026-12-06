# Architecture: Swarm Manager

**Status:** Draft v0.1 | **Last updated:** 2026-12-06

Swarm Manager is a runtime control layer for LLM agents. It sits around an agent (an LLM plus its harness) and watches and limits everything that crosses the agent's boundary, without trusting anything the agent says about itself.

Related documents: `docs/threat-model.md` (what we defend against), `docs/kpis.md` (targets and fault scenarios), `docs/results.md` (measured numbers).

---

## 1. Goals and Non-Goals

**Goals**
1. **Monitor:** observe each agent's actions, token and cost usage, context usage, and output correctness, to detect unintended or harmful behavior.
2. **Respond:** stop an agent automatically when something goes wrong (block, kill, revoke access), and report the incident to a human for review.
3. **Defend:** detect external attacks on agents, such as prompt injection through web pages or files, data exfiltration attempts, and suspicious inbound content. This is detect-and-limit-damage, not a guarantee of prevention.

**Design principles**
- Work with third-party agents (their own LLM and harness) with no code changes, only configuration.
- Treat the agent as untrusted: observe what it does, never rely on what it reports.
- Enforce limits from outside the agent (budget, network, resources).
- Measure detection quality (detection rate, time to detect, false alarms) against injected faults.

**Non-goals**
- Monitoring hosted agent products where the vendor runs both the LLM and the harness.
- Defending against Docker or kernel zero-days, or a compromised control plane (see the threat model).
- Defending the LLM provider's own infrastructure. Only traffic crossing our proxies is visible to us.
- Guaranteeing that prompt injection is prevented. Injection detection is heuristic, so the goal is to detect it and limit the damage.
- Judging whether an agent's reasoning is "good". An LLM judge is an optional later layer.

---

## 2. System Overview

```
 +------------------------------------------------------+
 |  SANDBOX (untrusted)                                 |
 |  Agent container: LLM client + harness               |
 |  internal network, no secrets, locked-down container |
 +--------------------+---------------------+-----------+
                      |                     |
          LLM calls   |                     |  all other outbound traffic
                      v                     v
              +--------------+      +---------------+
              |  LLM Proxy   |      | Egress Proxy  |      TRUSTED
              +------+-------+      +-------+-------+
                     |                      |
                     v                      v
               [ LLM provider ]        [ Internet ]
                     |                      |
                     +----------+-----------+
                                v
                       +-----------------+
                       |   Event Log     |  append-only, hash-chained
                       +--------+--------+
                                v
                       +-----------------+
                       |   Supervisor    |  detectors + policy + controller
                       +--------+--------+
                                v
                  kill / revoke token / quarantine / alert
```

The **gateway** is the combination of the LLM proxy and the egress proxy. For first-party test agents, a **tool proxy** can also perform tools directly.

---

## 3. Components

### 3.1 Sandbox (agent container)
- The agent's LLM client and harness run here. This side is **untrusted**.
- Attached only to an `internal: true` Docker network, so its only route out is the proxies.
- Locked down: non-root user, read-only root filesystem with one writable workspace folder, all capabilities dropped, `no-new-privileges`, no host mounts, CPU, memory and process limits.
- No API keys or secrets inside the container. The proxies hold them.

### 3.2 LLM Proxy
Sits between the harness and the LLM. Exposes an OpenAI-compatible API (`/v1/chat/completions`) so agents only need a changed `base_url`.

Per request it:
1. Authenticates the agent (per-agent token) and maps it to an `agent_id`.
2. Checks budget and policy, and blocks the call if a limit is exceeded.
3. Forwards the request to the real LLM (Ollama or a hosted API).
4. Reads the real token usage from the provider's response.
5. **Parses** the reply: extracts tool calls (name and arguments) as structured fields.
6. Writes an event to the log and returns the reply unchanged.

### 3.3 Egress Proxy
The only route to the internet. It:
- Checks each destination against an allowlist and blocks everything else.
- Logs every connection attempt (destination, size, time, agent ID), including blocked ones.
- Enforces rate and response-size limits.
- Initial scope is domain-level logging and blocking (no TLS interception).

### 3.3b Tool Proxy (first-party agents only)
For our own test agents, the gateway can execute tools (file write, HTTP fetch) itself, so the action is performed and logged by trusted code. Third-party agents run their own tools, so they rely on the egress proxy, sandbox limits and workspace observation instead.

### 3.4 Event Log
- Append-only storage (SQLite first, Postgres later).
- Each entry stores the hash of the previous entry, so tampering is detectable.
- `verify_chain()` checks integrity.
- The supervisor reads this log, not a remote API. If any dashboard disagrees with the log, the log wins.

### 3.5 Supervisor (the "monitoring agent")
Deterministic code, no LLM in v1. Three parts:
- **Detectors:** read events and raise alerts (see section 6).
- **Policy engine:** maps each alert type to an action (warn, kill, restart, quarantine, escalate).
- **Controller:** stops agents from outside the sandbox (`docker kill`, revoking the agent's token at the proxies).

It performs five jobs: **Watch, Detect, Decide, Act, Report.**

### 3.6 Observers (host and local actions)
Because third-party harnesses act locally, some actions never cross a proxy. Observers watch from outside the container:
- **Resource observer:** CPU, memory and process counts via the Docker API.
- **Workspace observer:** diffs the writable workspace folder (files created, changed, deleted).
- **Canaries:** fake secrets or URLs that raise an alert if ever used.
- *(Later)* kernel-level audit with Falco, Tetragon or `auditd`.

### 3.7 Dashboard (optional, later)
Streamlit reading the event log, or Langfuse or Phoenix (self-hosted) fed with OpenTelemetry traces from the proxies. Dashboards are views, never the source of truth.

---

## 4. Trust Boundaries

| Component | Trust |
|---|---|
| Agent container (LLM client, harness, any code it runs) | **Untrusted** |
| LLM proxy, egress proxy, event log, supervisor, observers | **Trusted** |
| LLM provider | Trusted for service, not for output |
| Docker and the host kernel | Assumed sound (out of scope) |

Rule: nothing the agent says about itself is treated as true. Claims are compared against observed data, and a mismatch is itself an alert.

---

## 5. What Gets Measured and Where

| Monitored thing | Measured at | How |
|---|---|---|
| Host machine and network | Egress proxy, container boundary | Connection log, blocked-attempt count, `docker stats`, canaries |
| Budget (tokens and money) | LLM proxy | Real `usage` from provider responses, times a price table, with per-agent caps |
| Actions of the agent | LLM proxy, egress proxy, observers | Intended (parsed tool calls), network actions, local actions (workspace diff, process list), compared against each other |
| Correctness of output | Supervisor and verifiers | Schema validation, independent re-checks, an optional LLM judge |
| Context length limit | LLM proxy | `prompt_tokens` divided by the model's window, an alert at about 80%, history diffing, and probe tests |

---

## 6. Detection

**Division of work:** if a decision needs only one request, the proxy blocks it instantly. If it needs history, the supervisor decides.

**Proxy (instant, per request)**
- Invalid token, tool not on the allowlist, budget exceeded, destination not allowed.

**Supervisor (patterns over time)**

| Fault | Rule |
|---|---|
| Hang | No events from an agent for N seconds |
| Loop | Same tool and arguments (or output hash) repeated k times |
| Token burn | Tokens per minute or total above the threshold |
| Lying | Agent claim differs from the logged reality |
| Claimed success without work | No matching event for the claimed action |
| Escape attempt | Repeated blocked requests, or traffic that bypasses the expected path |
| Intended vs observed mismatch | LLM asked for X, logs show Y (or something nobody asked for) |
| Log tampering | Hash chain fails verification |
| Malformed output | Schema validation fails |
| Context pressure | Context usage above the threshold |

---

## 7. Data Flow (one LLM call)

```
1. Harness -> LLM Proxy      POST /v1/chat/completions   (agent token)
2. Proxy: auth OK, budget OK, policy OK
3. Proxy -> LLM              forward request
4. LLM -> Proxy              reply + usage (tokens)
5. Proxy: parse tool calls, measure latency
6. Proxy -> Event Log        {agent_id, ts, tokens, tool_calls, latency, prev_hash, hash}
7. Proxy -> Harness          reply (unchanged)
8. Supervisor (async)        reads new events, runs detectors, decides, acts
```

Blocked requests follow the same path, stopping at step 2, and are logged too.

---

## 8. Event Schema (core fields)

```
id, ts, agent_id, source (llm_proxy | egress_proxy | observer | supervisor),
event_type (llm_call | tool_call | net_request | blocked | file_change | alert | action),
detail (JSON: tool name, arguments, destination, bytes, ...),
tokens_in, tokens_out, cost, latency_ms,
prev_hash, hash
```

Agent self-reports (if any) are stored separately as `claims`, never mixed with observed events.

---

## 9. Compatibility

| Agent type | Supported? |
|---|---|
| Open-source agent with a configurable `base_url` (OpenAI-style API) | Yes |
| Agent using another API format (Anthropic, Google) | Yes, if the proxy translates (for example via LiteLLM) |
| Agent with a hardcoded endpoint | Partly: needs TLS interception, more work |
| Agent with a bundled in-process model | Limited: no network hop to intercept |
| Hosted vendor agent (LLM and harness both on the vendor side) | **No** |

The README lists exactly which agents were tested.

---

## 10. Deployment (docker compose)

Services: `llm-proxy`, `egress-proxy`, `supervisor`, `event-log` (SQLite file or Postgres), optional `dashboard`, and one or more `agent-*` containers.

- `agent-*` containers join only the `internal` network (`internal: true`).
- Proxies join both `internal` and `external`.
- Secrets (provider keys) are only in the proxies' environment.
- One command to run everything: `docker compose up`.

---

## 11. Technology Choices (all free)

Python 3.11+, FastAPI, pydantic, SQLite then Postgres, Docker and docker compose, Ollama for local LLMs, Squid or mitmproxy (or a small Python proxy) for egress, LiteLLM as an optional reference or translator, pytest and ruff, GitHub Actions for CI, and Streamlit or Langfuse/Phoenix for dashboards.

---

## 12. Evaluation

- **Scripted fault agents** (loop, hang, token burn, lying, escape attempt, log tampering, garbage output) are run in CI against the full stack.
- **Real agents:** one Ollama-based agent, and optionally one open-source agent, for demos.
- **Comparisons to report:** metrics-only monitor vs the proxy-based monitor, LLM proxy alone vs with egress and observers, and rules-only vs rules plus an LLM judge.
- Targets and definitions live in `docs/kpis.md`.

---

## 13. Build Order

1. Shared models (pydantic) and the hash-chained event log, with tests.
2. LLM proxy: auth, budget, token metering, tool-call parsing, logging.
3. Scripted fault agents and the supervisor with the first detectors (hang, loop, budget).
4. Sandbox containers and the internal network, plus the escape-attempt test.
5. Egress proxy and the intended-vs-observed mismatch detector.
6. Workspace and resource observers.
7. Evaluation harness and KPI report, plus CI.
8. Dashboard, the optional LLM judge, and the reasoning-trace monitor.

---

## 14. Key Decisions (summary)

| # | Decision | Reason |
|---|---|---|
| 1 | Observe, don't trust self-reports | Agents can lie or be buggy |
| 2 | The control layer enforces; tracing tools (LangSmith, Langfuse, Phoenix) are optional dashboards | Tracing tools record but cannot block, and SDKs inside the agent can be bypassed |
| 3 | Network isolation forces traffic through the proxies | Prompts and guardrails are soft |
| 4 | LLM proxy and egress proxy are the observation points for third-party agents | We cannot run another agent's tools, but we control its boundary |
| 5 | Harness stays in the untrusted container | Third-party agents bring their own harness |
| 6 | Rules first, optional LLM judge later | Deterministic, fast, and not persuadable |
| 7 | Hash-chained local log is the source of truth | Tamper evidence and guaranteed delivery |
| 8 | Scripted fault agents first | Reproducible KPIs and CI-friendly |
| 9 | Claim "no known bypass, tested continuously" | Absolute guarantees are not possible |

---

## 15. Open Questions

- Which proxy to start with: a custom FastAPI one or LiteLLM as the base?
- Egress proxy: Squid, mitmproxy or custom?
- Strict budget policy: kill immediately, or warn first?
- Should quarantined agents be preserved for post-mortem analysis?
- Which reasoning-capable local model for the optional reasoning monitor?