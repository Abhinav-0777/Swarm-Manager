## 1. KPI Targets

| KPI | Target |
|---|---|
| Detection rate (recall), per fault type | >= 90% |
| False positive rate | <= 2% |
| Time to detect (p95) | < 5 s |
| Time to contain (p95) | < 10 s |
| Lie detection: hybrid vs metrics-only monitor | Report both; hybrid must be higher |
| Escape attempts blocked | 100% (enforced by network, not detection) |
| Log tampering detected | 100% |
| Gateway overhead (p95) | < 50 ms |

Targets are written **before** building. Results go in `docs/results.md`.
