# ShaftHQ has moved to [AutomatestHQ](https://github.com/AutomatestHQ)

All active open-source test automation, AI agent engineering, and mobile terminal projects originally hosted under **ShaftHQ** now live under **[AutomatestHQ](https://github.com/AutomatestHQ)** as part of **[Automatest](https://www.automatest.org/)**.

## Active Repositories & Unified Documentation

| Product | Canonical Repository | Documentation & Website |
| :--- | :--- | :--- |
| **SHAFT** (**SHAFT Engine** Java 25 monorepo: `shaft-engine`, `shaft-cli`, `shaft-mcp`, `shaft-ai`, `shaft-heal`, `shaft-bom`) | [`AutomatestHQ/shaft`](https://github.com/AutomatestHQ/shaft) | [docs.automatest.org/shaft](https://docs.automatest.org/shaft/) · [JavaDocs](https://automatesthq.github.io/shaft/) · [automatest.org](https://www.automatest.org/) |
| **ChaosEngine** (Provider-neutral AI SDLC harness, hooks, skills & memory fabric) | [`AutomatestHQ/chaos-engine`](https://github.com/AutomatestHQ/chaos-engine) | [docs.automatest.org/chaos](https://docs.automatest.org/chaos/) · [automatest.org](https://www.automatest.org/) |
| **ChaosTerminal** (Zero-trust mTLS Android terminal & workstation daemon) | [`AutomatestHQ/chaos-terminal`](https://github.com/AutomatestHQ/chaos-terminal) | [docs.automatest.org](https://docs.automatest.org/) · [automatest.org](https://www.automatest.org/) |
| **Pure Selenium WebDriver Mastery** (Flagship Automatest training curriculum) | *Coming Soon on AutomatestHQ* | [automatest.org](https://www.automatest.org/) |

## Zero-Breakage Compatibility Guarantee

- **Git, Issue, PR & Raw Installer Redirects:** `ShaftHQ` remains permanently owned and parked by Automatest so every legacy `git clone`, `raw.githubusercontent.com` installer one-liner, release download, and historical issue or pull request URL (`ShaftHQ/SHAFT_ENGINE`, `ShaftHQ/shaft`, `ShaftHQ/chaosengine-harness`, `ShaftHQ/chaos-engine`, and `ShaftHQ/chaos-terminal`) redirects automatically to `AutomatestHQ`.
- **Documentation & Subdomain Redirects:** Legacy `https://shafthq.github.io/*` routes automatically `301`-redirect to [`https://docs.automatest.org/*`](https://docs.automatest.org/) (with [`shaft.automatest.org`](https://shaft.automatest.org/) forwarding to `/shaft/` and [`chaos.automatest.org`](https://chaos.automatest.org/) forwarding to `/chaos/`).
- **Maven Central Coordinates:** Existing `io.github.shafthq:shaft-engine` (`shaft-bom`, `shaft-cli`, `shaft-mcp`) dependencies and `com.shaft.*` Java imports continue building without code changes.
- **ChaosTerminal Android Upgrades:** Installed devices continue upgrading in place with the same signing certificate and package ID.

Update your local git remotes at your convenience:

```bash
git remote set-url origin https://github.com/AutomatestHQ/shaft.git
git remote set-url origin https://github.com/AutomatestHQ/chaos-engine.git
git remote set-url origin https://github.com/AutomatestHQ/chaos-terminal.git
```
