"""Read/write profile Reflexion settings for messenger and Desktop UIs.

Default is **off** when unset — multi-user bots should not run post-draft critique
unless the user explicitly enables it. ``steps`` is ``max_refinement_iterations``,
clamped to 1–10. Unset steps keep the runtime default (2).
"""

from __future__ import annotations

from typing import Any

from core.config_utils import clamp_refinement_steps


def is_reflexion_enabled_for_host(host: Any) -> bool:
    """Current effective flag: live agent config, else profile, else default off."""
    from core.config_utils import is_self_refinement_enabled

    agent = getattr(host, "agent", None)
    if agent is not None:
        return is_self_refinement_enabled(getattr(agent, "config", None), default=False)

    profile = str(getattr(host, "profile", None) or "").strip()
    if not profile:
        return False
    try:
        from cli.core import get_profile_manager

        cfg = get_profile_manager().load_profile(profile)
        return is_self_refinement_enabled(cfg, default=False)
    except Exception:
        return False


def reflexion_steps_for_host(host: Any) -> int:
    """Effective verification passes: live agent, else profile, else 2."""
    agent = getattr(host, "agent", None)
    if agent is not None:
        cfg = getattr(agent, "config", None)
        raw = getattr(cfg, "max_refinement_iterations", None) if cfg is not None else None
        if raw is not None:
            return clamp_refinement_steps(raw)

    profile = str(getattr(host, "profile", None) or "").strip()
    if not profile:
        return 2
    try:
        from cli.core import get_profile_manager

        stored = getattr(
            get_profile_manager().load_profile(profile),
            "max_refinement_iterations",
            None,
        )
        if stored is None:
            return 2
        return clamp_refinement_steps(stored)
    except Exception:
        return 2


def reflexion_settings_for_host(host: Any) -> dict[str, Any]:
    """``enabled`` and ``steps`` (1–10) for the Desktop settings pane."""
    return {
        "enabled": is_reflexion_enabled_for_host(host),
        "steps": reflexion_steps_for_host(host),
    }


def set_reflexion_for_host(
    host: Any,
    *,
    enabled: bool | None = None,
    steps: int | None = None,
) -> dict[str, Any]:
    """Persist Reflexion on the host profile and update a live agent.

    Omit ``enabled`` or ``steps`` to leave that field unchanged.
    """
    profile = str(getattr(host, "profile", None) or "").strip()
    if not profile:
        raise ValueError("No active profile to update enable_self_refinement")
    if enabled is None and steps is None:
        raise ValueError("Нечего сохранять")

    from cli.core import get_profile_manager

    manager = get_profile_manager()
    cfg = manager.load_profile(profile)
    overrides: dict[str, Any] = {}
    if enabled is not None:
        cfg.enable_self_refinement = bool(enabled)
        overrides["enable_self_refinement"] = bool(enabled)
    if steps is not None:
        clamped = clamp_refinement_steps(steps)
        cfg.max_refinement_iterations = clamped
        overrides["max_refinement_iterations"] = clamped
    manager.save_profile(profile, cfg)

    agent = getattr(host, "agent", None)
    if agent is not None and hasattr(agent, "config") and overrides:
        agent.config = agent.config.with_overrides(**overrides)

    return reflexion_settings_for_host(host)


def set_reflexion_enabled_for_host(host: Any, enabled: bool) -> bool:
    """Persist ``enable_self_refinement`` on the host profile and update a live agent.

    Returns the effective flag after apply. The step cap is left unchanged.
    """
    return bool(set_reflexion_for_host(host, enabled=bool(enabled))["enabled"])
