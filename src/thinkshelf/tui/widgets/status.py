"""Connection indicator and provider/scope summary (FR-24)."""

from __future__ import annotations

from textual.widgets import Static


def status_line(health: dict | None, daemon: str, error: str | None = None) -> str:
    """Full detail for the boot screen: daemon state plus one line per model role."""
    if error:
        return f"[red]daemon[/]    unreachable\n         {error}"
    if not health:
        return "daemon    starting…"

    lines = [f"daemon    ok · {health['data_dir']} · {daemon}"]
    for name, info in health["models"].items():
        if not info["configured"]:
            state = "not configured"
        elif info["reachable"]:
            state = f"reachable · {info['model']} @ {info['base_url']}"
        else:
            state = f"[red]unreachable[/] · {info['model']} @ {info['base_url']}"
        lines.append(f"{name:<10}{state}")
    return "\n".join(lines)


def summary(health: dict | None) -> str:
    """One line, always visible, so no output is mistaken for local (FR-23, FR-24)."""
    if health is None:
        return "connecting…"
    configured = [name for name, info in health["models"].items() if info["configured"]]
    scope = "REMOTE" if health["remote_enabled"] else "local"
    models = "models: none configured" if not configured else f"models: {len(configured)}/3"
    return f"{scope} · {models} · {health['data_dir']}"


class StatusBar(Static):
    def on_mount(self) -> None:
        self.update(summary(getattr(self.app, "health", None)))
