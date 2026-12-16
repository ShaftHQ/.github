# ShaftHQ has moved to [AutomatestHQ](https://github.com/AutomatestHQ)

All active open-source test automation, AI agent engineering, and mobile terminal projects originally hosted under **ShaftHQ** now live under **[AutomatestHQ](https://github.com/AutomatestHQ)** as part of **[Automatest](https://www.automatest.org/)**.

## Active Repositories at AutomatestHQ

| Product | New Repository | Documentation & Website |
| :--- | :--- | :--- |
| **SHAFT** (**SHAFT Engine** Java 25 monorepo: `shaft-engine`, `shaft-cli`, `shaft-mcp`, `shaft-ai`, `shaft-heal`, `shaft-bom`) | **[AutomatestHQ/shaft](https://github.com/AutomatestHQ/shaft)** | [shafthq.github.io](https://shafthq.github.io/) · [automatest.org](https://www.automatest.org/) |
| **ChaosEngine** (Provider-neutral AI SDLC harness, hooks, skills & memory fabric) | **[AutomatestHQ/chaos-engine](https://github.com/AutomatestHQ/chaos-engine)** | [shafthq.github.io/chaos](https://shafthq.github.io/chaos) · [automatest.org](https://www.automatest.org/) |
| **ChaosTerminal** (Zero-trust mTLS Android terminal & workstation daemon) | **[AutomatestHQ/chaos-terminal](https://github.com/AutomatestHQ/chaos-terminal)** | [github.com/AutomatestHQ/chaos-terminal](https://github.com/AutomatestHQ/chaos-terminal) |
| **Automatest Courses & Demo Apps** | **[AutomatestHQ/automatest-selenium-webdriver-course](https://github.com/AutomatestHQ/automatest-selenium-webdriver-course)** · **[AutomatestHQ/automatest-shop-demo](https://github.com/AutomatestHQ/automatest-shop-demo)** | [automatest.org](https://www.automatest.org/) |

## Zero-Breakage Compatibility Guarantee

- **Git, Issue, PR & Raw Installer Redirects:** `ShaftHQ` remains permanently owned and parked by Automatest so every legacy `git clone`, `raw.githubusercontent.com` installer one-liner, release download, and historical issue or pull request URL (`ShaftHQ/SHAFT_ENGINE`, `ShaftHQ/shaft`, `ShaftHQ/chaosengine-harness`, `ShaftHQ/chaos-engine`, and `ShaftHQ/chaos-terminal`) redirects automatically to `AutomatestHQ`.
- **Maven Central Coordinates:** Existing `io.github.shafthq:shaft-engine` (`shaft-bom`, `shaft-cli`, `shaft-mcp`) dependencies and `com.shaft.*` Java imports continue building without code changes.
- **ChaosTerminal Android Upgrades:** Installed devices continue upgrading in place with the same signing certificate and package ID.

Update your local git remotes at your convenience:

```bash
git remote set-url origin https://github.com/AutomatestHQ/shaft.git
git remote set-url origin https://github.com/AutomatestHQ/chaos-engine.git
git remote set-url origin https://github.com/AutomatestHQ/chaos-terminal.git
```
