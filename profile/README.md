<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/AutomatestHQ/shaft/main/shaft-engine/src/main/resources/images/shaft-lockup-dark.svg">
  <img alt="SHAFT Engine — Caliber v2.0" src="https://raw.githubusercontent.com/AutomatestHQ/shaft/main/shaft-engine/src/main/resources/images/shaft-lockup-light.svg" width="380">
</picture>

# ShaftHQ has moved to [AutomatestHQ](https://github.com/AutomatestHQ)

[![Canonical Repo](https://img.shields.io/badge/AutomatestHQ%2Fshaft-005596?style=for-the-badge&logo=github&logoColor=white)](https://github.com/AutomatestHQ/shaft)
[![Docs](https://img.shields.io/badge/docs.automatest.org%2Fshaft-00335C?style=for-the-badge&logo=readthedocs&logoColor=white)](https://docs.automatest.org/shaft/)
[![JavaDocs](https://img.shields.io/badge/JavaDocs-005596?style=for-the-badge&logo=openjdk&logoColor=white)](https://automatesthq.github.io/shaft/)

</div>

All active open-source test automation, AI agent engineering, and mobile terminal projects originally hosted under **ShaftHQ** now live under **[AutomatestHQ](https://github.com/AutomatestHQ)** as part of **[Automatest](https://www.automatest.org/)**.

## Active Repositories & Unified Documentation

| Product | Canonical Repository | Documentation & Website |
| :--- | :--- | :--- |
| **SHAFT** (**SHAFT Engine** Java 25 monorepo: `shaft-engine`, `shaft-cli`, `shaft-mcp`, `shaft-ai`, `shaft-heal`, `shaft-bom`) | [`AutomatestHQ/shaft`](https://github.com/AutomatestHQ/shaft) | [docs.automatest.org/shaft](https://docs.automatest.org/shaft/) · [JavaDocs](https://automatesthq.github.io/shaft/) · [automatest.org](https://www.automatest.org/) |
| **ChaosEngine** (Provider-neutral AI SDLC harness, hooks, skills & memory fabric) | [`AutomatestHQ/chaos-engine`](https://github.com/AutomatestHQ/chaos-engine) | [docs.automatest.org/chaos](https://docs.automatest.org/chaos/) · [automatest.org](https://www.automatest.org/) |
| **ChaosTerminal** (Zero-trust mTLS Android terminal & workstation daemon) | [`AutomatestHQ/chaos-terminal`](https://github.com/AutomatestHQ/chaos-terminal) | [docs.automatest.org](https://docs.automatest.org/) · [automatest.org](https://www.automatest.org/) |
| **ChaosControl** (Zero-trust multi-device execution plane) | [`AutomatestHQ/chaos-control`](https://github.com/AutomatestHQ/chaos-control) | [automatest.org](https://www.automatest.org/) |
| **ChaosCut** (Deterministic motion graphics & video QA studio) | [`AutomatestHQ/chaos-cut`](https://github.com/AutomatestHQ/chaos-cut) | [automatest.org](https://www.automatest.org/) |

## Zero-Breakage Compatibility Guarantee

- **Git, Issue, PR & Raw Installer Redirects:** `ShaftHQ` remains permanently owned and parked by Automatest so legacy `git clone` and installer URLs redirect automatically to `AutomatestHQ`.
- **Documentation Redirects:** Legacy `https://shafthq.github.io/*` routes automatically `301`-redirect to [`https://docs.automatest.org/*`](https://docs.automatest.org/).
- **Maven Central Coordinates:** Existing `io.github.shafthq:shaft-engine` (`shaft-bom`, `shaft-cli`, `shaft-mcp`) dependencies and `com.shaft.*` Java imports continue building without code changes.
