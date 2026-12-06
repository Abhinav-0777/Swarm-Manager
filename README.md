![Swarm Manager banner](assets/banner.jpeg)

# Swarm Manager

A runtime control layer for LLM agents. It sits around an agent (an LLM plus its harness) and watches and limits everything that crosses the agent's boundary, **without trusting anything the agent says about itself**.

> **Status: early development.** The design is documented and the tamper-evident event log is implemented and tested. The proxies, supervisor and evaluation suite are in progress. No performance numbers have been measured yet.

## Why

Agents can loop, hang, burn budget, lie about what they did, or be steered by hostile content. Self-reported metrics are the weakest signal, because a faulty or deceptive agent can report anything. Swarm Manager moves the trust boundary: agents run in a sandbox, and everything they do passes through trusted components that measure and log it independently.

## How it works

```
 [ Sandbox: agent container (LLM client + harness), untrusted ]
        |                               |
        | LLM calls                     | all other outbound traffic
        v                               v
   [ LLM Proxy ]                  [ Egress Proxy ]        trusted
        |                               |
        +---------------+---------------+
                        v
                [ Event Log ]   append-only, hash-chained
                        v
                [ Supervisor ]  detectors, policy, controller
                        v
        block / kill / revoke access / alert a human
```

- **LLM proxy:** OpenAI-compatible, so an agent only needs a changed `base_url`. Meters real token usage, enforces budgets, and parses tool calls.
- **Egress proxy:** the agent's only route out. Allowlist, logging, and limits on outbound traffic.
- **Event log:** every observation is written to an append-only log where each entry includes the hash of the previous one, so tampering is detectable.
- **Supervisor:** deterministic detectors for hangs, loops, budget burn, claim-vs-reality mismatches, escape attempts and log tampering, with a controller that stops agents from outside.

Details: [`ARCHITECTURE.md`](ARCHITECTURE.md).

## What it monitors

| Area | Where it is measured |
|---|---|
| Host machine and network | Egress proxy, container boundary |
| Budget (tokens and money) | LLM proxy |
| Actions of the agent | LLM proxy, egress proxy, workspace observers |
| Correctness of output | Independent checks and verifiers |
| Context length limit | LLM proxy |

## Roadmap

| Step | Component | Status |
|---|---|---|
| 1 | Shared models and hash-chained event log, with tests | Done |
| 2 | LLM proxy (auth, budget, token metering, tool-call parsing) | In progress |
| 3 | Scripted fault agents and supervisor detectors (hang, loop, budget) | Planned |
| 4 | Sandbox containers and internal network, plus escape-attempt test | Planned |
| 5 | Egress proxy and intended-vs-observed mismatch detection | Planned |
| 6 | Workspace and resource observers | Planned |
| 7 | Fault-injection evaluation and KPI report in CI | Planned |
| 8 | Dashboard, optional LLM judge, reasoning-trace monitor | Planned |

## Evaluation (planned)

Faults are injected with scripted agents (looping, hanging, token burning, lying, escape attempts, log tampering, garbage output) and measured against the targets in [`docs/kpis.md`](docs/kpis.md). Results will be published in `docs/results.md`, including a comparison of a metrics-only monitor against the proxy-based monitor.

## Getting started (development)

Requires Python 3.11 or newer.

```bash
git clone https://github.com/Abhinav-0777/Swarm-Manager.git
cd Swarm-Manager
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -e ".[dev]"

pytest
ruff check .
ruff format --check .
```

## Project structure

```
src/swarm_manager/
  common/       shared data models (events, alerts)
  store/        append-only hash-chained event log
  gateway/      LLM proxy and egress proxy (in progress)
  supervisor/   detectors, policy engine, controller (planned)
  agents/       scripted fault agents for testing (planned)
tests/          unit and integration tests
docs/           threat model, KPIs, results
ARCHITECTURE.md system design
```

## Documentation

- [`ARCHITECTURE.md`](ARCHITECTURE.md): components, data flow, compatibility, build order
- [`docs/threat-model.md`](docs/threat-model.md): assets, trust boundaries, threats and mitigations
- [`docs/kpis.md`](docs/kpis.md): detection targets and fault scenarios

## Limitations

- Works with agents whose LLM endpoint can be redirected to the proxy. It does not support hosted vendor agents where the LLM and harness both run on the vendor's side.
- Prompt-injection detection is heuristic. The goal is to detect it and limit the damage, not to guarantee prevention.
- The claim is "no known bypass, tested continuously", not "impossible to bypass". Docker or kernel zero-days, and a compromised control plane, are out of scope.

## License

To be decided.