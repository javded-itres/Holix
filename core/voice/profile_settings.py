"""Dialogue voice saved on the profile, not in the process environment."""

from __future__ import annotations

from typing import Any

VOICES: tuple[tuple[str, str], ...] = (
    ("xenia", "Ксения"),
    ("baya", "Бая"),
    ("kseniya", "Ксения светлая"),
    ("aidar", "Айдар"),
    ("eugene", "Евгений"),
)
_IDS = {name for name, _label in VOICES}
_ALIASES = {
    "alloy": "xenia",
    "nova": "baya",
    "fable": "baya",
    "shimmer": "kseniya",
    "echo": "aidar",
    "onyx": "eugene",
}
_EXTENSION = "voice_ui"


def normalize_voice(value: str) -> str:
    """Return a known speaker id, or empty when the value is not a voice."""
    key = (value or "").strip().lower()
    if key in _IDS:
        return key
    return _ALIASES.get(key, "")


def _stored(profile: str) -> dict[str, Any]:
    from core.extensions.settings import load_extension_settings

    loaded = load_extension_settings(profile or "default", _EXTENSION)
    return loaded if isinstance(loaded, dict) else {}


def _catalog(profile: str) -> dict[str, Any]:
    """Models the agent can already use, and the one it uses now."""
    empty: dict[str, Any] = {"model": "", "models": []}
    try:
        from core.profile import ProfileManager

        manager = ProfileManager()
        if not manager.profile_exists(profile or "default"):
            return empty
        config = manager.load_profile(profile or "default")
    except Exception:
        return empty
    name = str(getattr(config, "default_provider", "") or "").strip()
    pdata = (getattr(config, "providers", None) or {}).get(name) or {}
    if not isinstance(pdata, dict):
        return empty
    models: list[str] = []
    for item in pdata.get("available_models") or []:
        text = str(item).strip()
        if text and text not in models:
            models.append(text)
    current = str(pdata.get("default_model") or getattr(config, "model", "") or "").strip()
    if current not in models:
        current = models[0] if models else ""
    return {"model": current, "models": [{"id": item} for item in models]}


def _save_model(profile: str, model_id: str) -> None:
    from core.models.provider_models import set_provider_default_model
    from core.profile import ProfileManager

    manager = ProfileManager()
    name = profile or "default"
    if not manager.profile_exists(name):
        raise ValueError("unknown model")
    config = manager.load_profile(name)
    provider = str(getattr(config, "default_provider", "") or "").strip()
    pdata = (getattr(config, "providers", None) or {}).get(provider) or {}
    known = {
        str(item).strip() for item in (pdata.get("available_models") or []) if str(item).strip()
    }
    chosen = (model_id or "").strip()
    if not provider or chosen not in known:
        raise ValueError("unknown model")
    set_provider_default_model(config, provider, chosen)
    manager.save_profile(name, config)


def dialogue_settings(profile: str) -> dict[str, Any]:
    """Voice, chat visibility, and the agent model list for this profile."""
    from config import settings

    stored = _stored(profile)
    voice = normalize_voice(str(stored.get("voice") or ""))
    if not voice:
        voice = normalize_voice(settings.voice_tts_voice) or "xenia"
    show = stored.get("show_chat")
    catalog = _catalog(profile)
    replies = stored.get("voice_replies")
    return {
        "voice": voice,
        "show_chat": False if show is None else bool(show),
        "voice_replies": False if replies is None else bool(replies),
        "voices": [{"id": name, "label": label} for name, label in VOICES],
        "model": catalog["model"],
        "models": catalog["models"],
        "api_key": str(stored.get("api_key") or ""),
    }


def save_dialogue_settings(
    profile: str,
    *,
    voice: str = "",
    show_chat: bool | None = None,
    voice_replies: bool | None = None,
    model: str = "",
    api_key: str | None = None,
) -> dict[str, Any]:
    """Write the dialogue choices. A model must already be on the agent."""
    from core.extensions.settings import save_extension_settings

    current = dialogue_settings(profile)
    chosen = normalize_voice(voice) if voice.strip() else current["voice"]
    if voice.strip() and not chosen:
        raise ValueError("unknown voice")
    if model.strip():
        _save_model(profile, model)
    visible = current["show_chat"] if show_chat is None else bool(show_chat)
    replies = current["voice_replies"] if voice_replies is None else bool(voice_replies)
    stored_key = current["api_key"] if api_key is None else str(api_key).strip()
    save_extension_settings(
        profile or "default",
        _EXTENSION,
        {
            "voice": chosen,
            "show_chat": visible,
            "voice_replies": replies,
            "api_key": stored_key,
        },
    )
    return dialogue_settings(profile)
