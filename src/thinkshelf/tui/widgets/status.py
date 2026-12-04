"""Connection indicator and provider/scope summary (FR-24)."""

from __future__ import annotations

from thinkshelf.wire import HealthOut


def status_line(health: HealthOut | None, daemon: str, error: str | None = None) -> str:
    """Full detail for the boot screen: daemon state plus one line per model role."""
    if error is not None and error != "":
        return f"[red]daemon[/]    unreachable\n         {error}"
    if health is None:
        return "daemon    starting…"

    lines = [f"daemon    ok · {health['data_dir']} · {daemon}"]
    for name, info in health["models"].items():
        if not info["configured"]:
            state = "not configured"
        elif info["reachable"] is not True:
            state = f"[red]unreachable[/] · {info['model']} @ {info['base_url']}"
        elif info.get("model_available") is True:
            state = f"ready · {info['model']} @ {info['base_url']}"
        elif info.get("model_available") is False:
            state = f"[red]model not found[/] · {info['model']} @ {info['base_url']}"
        else:
            state = f"reachable, not verified · {info['model']} @ {info['base_url']}"
        lines.append(f"{name:<10}{state}")
    return "\n".join(lines)


def summary(health: HealthOut | None) -> str:
    """One line, always visible, so no output is mistaken for local (FR-23, FR-24)."""
    if health is None:
        return "connecting…"
    configured = [name for name, info in health["models"].items() if info["configured"]]
    # Remote providers are not supported yet, so the scope is always local (FR-23, FR-24).
    models = (
        "models: none configured"
        if not configured
        else f"models: {len(configured)}/{len(health['models'])}"
    )
    return f"local · {models}"
