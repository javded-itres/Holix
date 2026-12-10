"""Entry point: holix telegram."""

from __future__ import annotations

import asyncio

from integrations.telegram.bot import HolixTelegramBot
from integrations.telegram.config import load_telegram_settings


async def run_bot(profile: str = "default") -> None:
    settings = load_telegram_settings(profile)
    bot = HolixTelegramBot(settings, profile=profile)
    await bot.run_polling()


def main(profile: str = "default") -> None:
    asyncio.run(run_bot(profile))


def cli_main(argv: list[str] | None = None) -> int:
    """Process entry. ``argv`` is the argument list without the program name."""
    import argparse
    import os

    parser = argparse.ArgumentParser(description="Holix Telegram bot")
    parser.add_argument(
        "--profile",
        "-p",
        default=(os.getenv("HOLIX_PROFILE") or "default").strip() or "default",
    )
    args = parser.parse_args(argv)
    try:
        from core.project.workspace_root import chdir_to_profile_workspace

        chdir_to_profile_workspace(args.profile)
    except Exception:
        pass
    try:
        from core.runtime.git_worktree import prune_workspace_worktrees

        prune_workspace_worktrees(profile=args.profile)
    except Exception:
        pass
    main(args.profile)
    return 0


if __name__ == "__main__":
    from core.platform_compat import ensure_multiprocessing_support

    ensure_multiprocessing_support()
    raise SystemExit(cli_main())
