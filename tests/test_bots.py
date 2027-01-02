"""Autonomous Desktop bots: store, group notes, and chat tools."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from core.bots.mail import post_message, recent_messages
from core.bots.runner import build_bot_prompt, dispatch_due_bots, is_due
from core.bots.store import BotStore
from core.prompt_builder import tools_prompt_policy
from core.tools.aliases import TOOL_ALIASES
from core.tools.bots import BotSayTool, ControlBotTool, SaveBotTool
from core.tools.lazy_schema import CORE_TOOL_NAMES


@pytest.fixture
def holix_home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOLIX_HOME", str(tmp_path))
    return tmp_path


def test_bot_is_a_core_tool_and_not_a_profile() -> None:
    assert "save_bot" in CORE_TOOL_NAMES
    assert "control_bot" in CORE_TOOL_NAMES
    assert "bot_say" in CORE_TOOL_NAMES
    assert TOOL_ALIASES["create_bot"] == "save_bot"
    policy = tools_prompt_policy()
    assert "save_bot" in policy
    assert "holix profile create" in policy


@pytest.mark.asyncio
async def test_save_bot_stays_stopped_until_started(holix_home, monkeypatch) -> None:
    kicked: list[str] = []
    monkeypatch.setattr("core.bots.runner.kick_bot", lambda profile, bot_id: kicked.append(bot_id))
    parent = SimpleNamespace(config=SimpleNamespace(profile_name="dialogue"))
    tool = SaveBotTool(parent)
    text = await tool.execute(
        "Почтовик",
        "Следи за входящей почтой и отвечай только на письма, где просят счёт.",
        schedule="каждые 15 минут",
        group="Офис",
    )
    assert "stopped" in text
    assert "profile was not created" in text
    assert kicked == []
    saved = BotStore("dialogue").get("почтовик")
    assert saved is not None
    assert saved["schedule"] == "*/15 * * * *"
    assert saved["group"] == "офис"
    assert saved["state"] == "stopped"


@pytest.mark.asyncio
async def test_group_notes_and_status(holix_home, monkeypatch) -> None:
    monkeypatch.setattr("core.bots.runner.kick_bot", lambda profile, bot_id: None)
    monkeypatch.setattr("core.bots.runner.stop_bot_task", lambda profile, bot_id: None)
    parent = SimpleNamespace(config=SimpleNamespace(profile_name="dialogue"), conversation_id="")
    save = SaveBotTool(parent)
    await save.execute("mail", "Читай почту", group="office")
    await save.execute("poster", "Публикуй готовые картинки", group="office", start=True)
    say = BotSayTool(parent)
    posted = await say.execute("Нужен пост по новому письму", name="mail")
    assert "office" in posted
    from core.bots.chat import story_file

    group_file = story_file("dialogue", "botgroup-office")
    assert "Нужен пост по новому письму" in group_file.read_text(encoding="utf-8")
    notes = recent_messages("dialogue", "office")
    assert notes[-1]["sender"] == "mail"
    prompt = build_bot_prompt(
        BotStore("dialogue").get("poster"),
        ["mail"],
        notes,
    )
    assert "Нужен пост" in prompt
    assert "mail" in prompt
    control = ControlBotTool(parent)
    listed = await control.execute("list")
    assert "mail" in listed and "poster" in listed
    assert "running" in listed
    status = await control.execute("status", "mail")
    assert "Читай почту" not in status or "mail" in status
    stopped = await control.execute("stop", "poster")
    assert "stopped" in stopped
    assert BotStore("dialogue").get("poster")["state"] == "stopped"
    assert post_message("dialogue", "", "mail", "no group") is None


def test_due_bot_is_only_a_running_one(holix_home) -> None:
    store = BotStore("dialogue")
    store.upsert("quiet", "Ничего не делай", start=False)
    store.upsert("watch", "Смотри сайт", schedule="0 * * * *", start=True)
    now = datetime.now(UTC)
    rows = {row["id"]: row for row in store.list_bots()}
    assert not is_due(rows["quiet"], now)
    assert is_due(rows["watch"], now)
    rows["watch"]["next_run_at"] = (now + timedelta(hours=1)).isoformat()
    assert not is_due(rows["watch"], now)
    dispatch_due_bots()


def test_bot_workspace_is_a_real_folder(holix_home, tmp_path) -> None:
    from core.bots.runner import build_bot_prompt, pin_bot_workspace
    from core.bots.store import normalize_workspace
    from core.sdd.change_workspace import overlay_workspace_root

    folder = tmp_path / "job"
    folder.mkdir()
    saved = BotStore("dialogue").upsert("mail", "Читай почту", workspace=str(folder))
    assert saved["workspace"] == str(folder.resolve())
    kept = BotStore("dialogue").upsert("mail", "Читай почту и складывай счета")
    assert kept["workspace"] == str(folder.resolve())
    cleared = BotStore("dialogue").upsert("mail", "Читай почту", workspace="")
    assert cleared["workspace"] == ""
    with pytest.raises(ValueError):
        normalize_workspace(str(tmp_path / "missing"))
    BotStore("dialogue").upsert("mail", "Читай почту", workspace=str(folder))
    prompt = build_bot_prompt(BotStore("dialogue").get("mail"), [], [])
    assert str(folder.resolve()) in prompt
    from core.bots.chat import direct_prompt

    private = direct_prompt("dialogue", "bot-mail", "куда класть файлы")
    assert private is not None
    assert str(folder.resolve()) in private
    pinned = pin_bot_workspace("dialogue", "bot-mail", str(folder))
    assert pinned == str(folder.resolve())
    assert overlay_workspace_root("dialogue", "bot-mail") == str(folder.resolve())


def test_bot_keeps_a_known_agent(holix_home) -> None:
    from core.subagents.store import CustomSubAgentType, SubAgentTypeStore

    SubAgentTypeStore("dialogue").upsert(
        CustomSubAgentType(name="mailer", description="Почта", system_prompt="Ты почтовый агент.")
    )
    store = BotStore("dialogue")
    saved = store.upsert("mail", "Читай почту", agent="Mailer")
    assert saved["agent"] == "mailer"
    kept = store.upsert("mail", "Читай почту и складывай счета")
    assert kept["agent"] == "mailer"
    cleared = store.upsert("mail", "Читай почту", agent="")
    assert cleared["agent"] == ""
    with pytest.raises(ValueError):
        store.upsert("mail", "Читай почту", agent="nobody")
    store.upsert("mail", "Читай почту", agent="coder")
    from core.bots.chat import direct_prompt, group_reply_prompts

    private = direct_prompt("dialogue", "bot-mail", "что в почте")
    assert private is not None and "coder" in private
    store.upsert("poster", "Публикуй", group="office", agent="mailer")
    store.upsert("mail", "Читай почту", group="office")
    prompts = group_reply_prompts("dialogue", "office", "проверь")
    by_name = {name: agent for name, _prompt, _folder, agent in prompts}
    assert by_name["poster"] == "mailer"
    assert by_name["mail"] == "coder"


def test_editing_a_bot_renames_the_same_row(holix_home) -> None:
    store = BotStore("dialogue")
    store.upsert("mail", "Читай почту", group="office")
    store.upsert("poster", "Публикуй", group="office")
    saved = store.upsert("почта", "Читай почту и складывай счета", group="office", keep_id="mail")
    assert saved["id"] == "почта"
    assert saved["group"] == "office"
    assert store.get("mail") is None
    assert store.get("почта")["brief"].startswith("Читай почту и")
    assert len(store.list_bots()) == 2
    with pytest.raises(ValueError):
        store.upsert("poster", "Другое имя", keep_id="почта")


def test_scheduled_prompt_is_the_bot_itself(holix_home) -> None:
    from core.bots.chat import direct_prompt

    BotStore("dialogue").upsert("mail", "Читай почту")
    prompt = build_bot_prompt(BotStore("dialogue").get("mail"), [], [])
    assert prompt.startswith("You are the bot ")
    assert direct_prompt("dialogue", "bot-mail", prompt) is None


@pytest.mark.asyncio
async def test_play_bot_turn_uses_the_open_chat(holix_home) -> None:
    import asyncio

    from core.bots.session import play_bot_turn
    from core.voice.live import VoiceEvent
    from core.voice.rooms import rooms

    class Fake:
        closed = False
        conversation_id = "bot-mail"

        def __init__(self) -> None:
            self._turn = None
            self._story: list[VoiceEvent] = []
            self.seen: dict[str, str] = {}

        def set_run_agent(self, name: str) -> str:
            self.seen_agent = name
            return name

        def submit_text(self, text: str, mode: str = "", shown: str = "", **_kwargs) -> None:
            self.seen = {
                "text": text,
                "mode": mode,
                "shown": shown,
                "agent": getattr(self, "seen_agent", ""),
            }

            async def go() -> None:
                self._story.append(VoiceEvent(type="transcript", text=shown, final=True))
                self._story.append(
                    VoiceEvent(
                        type="cue", text="run", state="tool", tool_name="shell", tool_args="ls"
                    )
                )
                self._story.append(VoiceEvent(type="agent", text="одно письмо", final=True))

            self._turn = asyncio.create_task(go())

    fake = Fake()
    rooms._rooms[("dialogue", "local", "bot-mail")] = fake
    try:
        text = await play_bot_turn(
            "dialogue",
            "bot-mail",
            "You are the bot mail.\nStanding orders:\nчитай",
            shown="Запуск по расписанию",
        )
        assert text == "одно письмо"
        assert fake.seen["mode"] == "react"
        assert fake.seen["agent"] == ""
        text = await play_bot_turn(
            "dialogue",
            "bot-mail",
            "You are the bot mail.\nStanding orders:\nчитай",
            shown="Запуск по расписанию",
            run_agent="Coder",
        )
    finally:
        rooms._rooms.pop(("dialogue", "local", "bot-mail"), None)
    assert text == "одно письмо"
    assert fake.seen["agent"] == "coder"
    assert fake.seen["shown"] == "Запуск по расписанию"
    assert fake.seen["text"].startswith("You are the bot ")


@pytest.mark.asyncio
async def test_play_bot_turn_leaves_a_busy_chat_alone(holix_home) -> None:
    import asyncio

    from core.bots.session import BotBusy, play_bot_turn
    from core.voice.rooms import rooms

    class Fake:
        closed = False
        conversation_id = "bot-mail"

        def __init__(self) -> None:
            self._turn = asyncio.create_task(asyncio.sleep(30))
            self.started = False

        def submit_text(self, *_args, **_kwargs) -> None:
            self.started = True

    fake = Fake()
    rooms._rooms[("dialogue", "local", "bot-mail")] = fake
    try:
        with pytest.raises(BotBusy):
            await play_bot_turn("dialogue", "bot-mail", "You are the bot mail.")
        assert fake.started is False
    finally:
        fake._turn.cancel()
        rooms._rooms.pop(("dialogue", "local", "bot-mail"), None)


@pytest.mark.asyncio
async def test_play_bot_turn_keeps_a_partial_when_the_user_cuts_in(holix_home) -> None:
    import asyncio

    from core.bots.session import play_bot_turn
    from core.voice.live import VoiceEvent
    from core.voice.rooms import rooms

    class Fake:
        closed = False
        conversation_id = "bot-mail"

        def __init__(self) -> None:
            self._turn = None
            self._story: list[VoiceEvent] = []

        def submit_text(self, *_args, **_kwargs) -> None:
            async def go() -> None:
                self._story.append(VoiceEvent(type="agent", text="часть", final=True))
                raise asyncio.CancelledError()

            self._turn = asyncio.create_task(go())

    fake = Fake()
    rooms._rooms[("dialogue", "local", "bot-mail")] = fake
    try:
        assert await play_bot_turn("dialogue", "bot-mail", "You are the bot mail.") == "часть"
    finally:
        rooms._rooms.pop(("dialogue", "local", "bot-mail"), None)


@pytest.mark.asyncio
async def test_play_bot_turn_does_not_start_an_agent_under_pytest(holix_home, monkeypatch) -> None:
    from core.bots.session import play_bot_turn

    called: list[str] = []

    async def boom(*_args, **_kwargs):
        called.append("open")
        raise AssertionError("real session")

    monkeypatch.setattr("api.routers.voice_live.session_for_profile", boom)
    assert await play_bot_turn("dialogue", "bot-missing", "You are the bot missing.") is None
    assert called == []


@pytest.mark.asyncio
async def test_run_bot_posts_the_group_note_and_not_a_second_private_line(
    holix_home, monkeypatch
) -> None:
    from core.bots.runner import run_bot

    BotStore("dialogue").upsert("mail", "Читай почту", group="office", start=True)
    announced: list[tuple] = []
    published: list[tuple] = []

    async def play(_profile, conversation_id, prompt, *, shown="", run_agent=""):
        assert conversation_id == "bot-mail"
        assert shown == "Запуск по расписанию"
        assert prompt.startswith("You are the bot ")
        return "одно письмо"

    monkeypatch.setattr("core.bots.session.play_bot_turn", play)
    monkeypatch.setattr(
        "core.bots.chat.announce_run",
        lambda *args, **kwargs: announced.append(args),
    )
    monkeypatch.setattr(
        "core.bots.chat.publish_chat_line",
        lambda *args, **kwargs: published.append(args),
    )

    assert await run_bot("dialogue", "mail", force=True) == "ok"
    assert announced == []
    assert published[0][1] == "botgroup-office"
    assert "одно письмо" in published[0][2]
    saved = BotStore("dialogue").get("mail")
    assert saved["last_status"] == "ok"
    assert saved["run_count"] == 1


@pytest.mark.asyncio
async def test_run_bot_does_not_advance_the_schedule_when_the_chat_is_busy(
    holix_home, monkeypatch
) -> None:
    from core.bots.runner import run_bot

    BotStore("dialogue").upsert("mail", "Читай почту", start=True)
    monkeypatch.setattr("core.bots.session.bot_chat_busy", lambda *_args: True)

    async def play(*_args, **_kwargs):
        raise AssertionError("turn started")

    monkeypatch.setattr("core.bots.session.play_bot_turn", play)
    assert await run_bot("dialogue", "mail", force=True) == "busy"
    saved = BotStore("dialogue").get("mail")
    assert saved["run_count"] == 0
    assert saved["last_status"] == ""


def test_groups_are_created_then_chosen(holix_home) -> None:
    store = BotStore("dialogue")
    assert store.save_group("Тест") == "тест"
    assert store.list_groups() == ["тест"]
    saved = store.upsert("вопрос", "Спроси группу", group="тест")
    assert saved["group"] == "тест"
    assert store.list_groups() == ["тест"]
    store.upsert("почта", "Читай почту", group="дом")
    assert store.list_groups() == ["тест", "дом"]
    assert store.remove_group("тест") is True
    assert store.get("вопрос")["group"] == ""
    assert store.list_groups() == ["дом"]
    assert store.remove_group("нет") is False


def test_group_chat_uses_one_shared_folder(holix_home, tmp_path) -> None:
    from core.bots.chat import group_reply_prompts

    shared = tmp_path / "group"
    own = tmp_path / "mail"
    shared.mkdir()
    own.mkdir()
    store = BotStore("dialogue")
    store.save_group("office")
    assert store.set_group_workspace("office", str(shared)) == str(shared.resolve())
    store.upsert("mail", "Читай почту", group="office", workspace=str(own))
    store.upsert("poster", "Публикуй картинки", group="office")
    assert store.group_workspace_info("office") == (str(shared.resolve()), False)
    prompts = group_reply_prompts("dialogue", "office", "Проверьте почту")
    assert {folder for _name, prompt, folder, _agent in prompts} == {str(shared.resolve())}
    assert all(
        "Working directory: " + str(shared.resolve()) in prompt for _n, prompt, _f, _a in prompts
    )
    store.upsert("mail", "Читай почту дальше", group="office")
    assert store.list_group_workspaces()["office"] == str(shared.resolve())
    store.set_group_workspace("office", "")
    prompts = group_reply_prompts("dialogue", "office", "Проверьте почту")
    by_name = {name: folder for name, _prompt, folder, _agent in prompts}
    assert by_name["mail"] == str(own.resolve())
    assert by_name["poster"] == ""
    phone = store.set_group_workspace("office", "Документы", phone=True)
    assert phone == "Документы"
    assert store.group_workspace_info("office") == ("Документы", True)
    assert group_reply_prompts("dialogue", "office", "ещё")[0][2] == "Документы"
    with pytest.raises(ValueError):
        store.set_group_workspace("office", str(tmp_path / "missing"))
    assert store.remove_group("office") is True
    assert store.list_group_workspaces() == {}


def test_direct_note_roundtrip(holix_home) -> None:
    note = post_message("dialogue", "office", "mail", "проверка")
    assert note is not None
    assert recent_messages("dialogue", "office")[0]["text"] == "проверка"


def test_bot_chats_are_separate_from_the_group(holix_home) -> None:
    from core.bots.chat import (
        announce_run,
        direct_prompt,
        group_reply_prompts,
        is_bot_chat,
        is_group_chat,
        publish_chat_line,
        story_file,
    )
    from core.voice.live import LiveVoiceSession
    from core.voice.rooms import rooms

    assert is_bot_chat("bot-mail")
    assert not is_group_chat("bot-mail")
    assert is_group_chat("botgroup-office")
    assert not is_bot_chat("botgroup-office")
    BotStore("dialogue").upsert("mail", "Читай почту", group="office")
    BotStore("dialogue").upsert("poster", "Публикуй картинки", group="office")
    private = direct_prompt("dialogue", "bot-mail", "Что нового?")
    assert private is not None
    assert "Читай почту" in private
    assert "Что нового?" in private
    assert direct_prompt("dialogue", "bot-missing", "привет") is None
    prompts = group_reply_prompts("dialogue", "office", "Проверьте почту")
    assert len(prompts) == 2
    assert {name for name, _prompt, _folder, _agent in prompts} == {"mail", "poster"}
    assert all("Проверьте почту" in prompt for _name, prompt, _folder, _agent in prompts)
    assert {agent for _name, _prompt, _folder, agent in prompts} == {""}
    publish_chat_line("dialogue", "bot-mail", "Писем нет")
    holder = LiveVoiceSession.__new__(LiveVoiceSession)
    holder._story = []
    holder._story_path = story_file("dialogue", "bot-mail")
    holder.load_story()
    assert holder._story[-1].type == "agent"
    assert holder._story[-1].text == "Писем нет"
    assert holder._story[-1].final is True

    class _Room:
        conversation_id = "bot-poster"
        closed = False

        def __init__(self) -> None:
            self.events: list[tuple[str, str, bool]] = []

        def _emit_now(self, event, remember: bool = True) -> None:
            self.events.append((event.type, event.text, event.final))

    room = _Room()
    rooms._rooms[("dialogue", "local", "bot-poster")] = room
    try:
        publish_chat_line("dialogue", "bot-poster", "готово")
        assert room.events == [("agent", "готово", True)]
        assert not story_file("dialogue", "bot-poster").is_file()
    finally:
        rooms._rooms.pop(("dialogue", "local", "bot-poster"), None)
    mail = BotStore("dialogue").get("mail")
    assert mail is not None
    announce_run("dialogue", mail, "одно письмо")
    group_rows = json.loads(story_file("dialogue", "botgroup-office").read_text(encoding="utf-8"))
    assert group_rows[-1]["speaker"] == "mail"
    assert group_rows[-1]["text"] == "одно письмо"
    group_room = LiveVoiceSession.__new__(LiveVoiceSession)
    group_room._story = []
    group_room._story_path = story_file("dialogue", "botgroup-office")
    group_room.load_story()
    assert group_room._story[-1].speaker == "mail"
    assert group_room._story[-1].text == "одно письмо"


def test_off_schedule_is_not_due_and_answers_only_by_name(holix_home) -> None:
    from core.bots.chat import group_reply_prompts
    from core.bots.store import normalize_schedule

    assert normalize_schedule("off") == ""
    assert normalize_schedule("по вызову") == ""
    assert normalize_schedule("") == "*/15 * * * *"
    store = BotStore("dialogue")
    store.upsert("майя", "Пиши отчёты", group="office", schedule="off", start=True)
    store.upsert("лев", "Смотри сайт", group="office", schedule="0 * * * *", start=True)
    rows = {row["id"]: row for row in store.list_bots()}
    assert rows["майя"]["schedule"] == ""
    assert rows["майя"]["state"] == "stopped"
    assert not is_due(rows["майя"], datetime.now(UTC))
    assert is_due(rows["лев"], datetime.now(UTC))
    assert store.set_state("майя", "running")["state"] == "stopped"
    quiet = group_reply_prompts("dialogue", "office", "Что нового?")
    assert [name for name, _prompt, _folder, _agent in quiet] == ["лев"]
    called = group_reply_prompts("dialogue", "office", "@Майя, напиши отчёт")
    assert [name for name, prompt, _folder, _agent in called] == ["майя"]
    assert "called you by name" in called[0][1]
    both = group_reply_prompts("dialogue", "office", "Майя и Лев, проверьте")
    assert {name for name, _prompt, _folder, _agent in both} == {"майя", "лев"}


def test_office_board_lists_todos_sdd_and_the_main_request(holix_home, tmp_path) -> None:
    from core.bots.board import board_view
    from core.runtime.session_goal import start_goal
    from core.runtime.todo_list import replace_todos
    from core.sdd.store import SpecStore

    folder = tmp_path / "job"
    folder.mkdir()
    store = BotStore("dialogue")
    store.upsert("майя", "Пиши отчёты", group="office")
    store.upsert("лев", "Смотри сайт", group="other")
    store.set_group_workspace("office", str(folder))
    replace_todos(
        "dialogue",
        "bot-майя",
        [
            {"id": "1", "content": "Собрать отчёт", "status": "in_progress"},
            {"id": "2", "content": "Отправить", "status": "completed"},
        ],
    )
    SpecStore(folder).init()
    SpecStore(folder).create_change("desk", request="Сделать доску задач")
    tasks = folder / "openspec" / "changes" / "desk" / "tasks.md"
    tasks.write_text(
        "# Tasks: desk\n\n"
        "- [x] 1.1 Каркас\n"
        "  - **assignee:** `coder`\n"
        "- [ ] 1.2 Вкладки\n"
        "  - **assignee:** `coder`\n",
        encoding="utf-8",
    )
    view = board_view("dialogue", "office")
    assert [agent["id"] for agent in view["agents"]] == ["майя"]
    assert [item["content"] for item in view["agents"][0]["items"]] == [
        "Собрать отчёт",
        "Отправить",
    ]
    assert view["sdd"][0]["change_id"] == "desk"
    assert [task["done"] for task in view["sdd"][0]["tasks"]] == [True, False]
    assert view["request"]["text"] == "Сделать доску задач"
    assert view["request"]["status"] == "in_progress"
    start_goal("dialogue", "botgroup-office", "Показать доску")
    pinned = board_view("dialogue", "office")
    assert pinned["request"]["text"] == "Показать доску"
    assert pinned["request"]["status"] == "in_progress"


def test_office_board_uses_the_folder_every_bot_shares(holix_home, tmp_path) -> None:
    from core.bots.board import board_view
    from core.sdd.store import SpecStore

    shared = tmp_path / "shared"
    other = tmp_path / "other"
    shared.mkdir()
    other.mkdir()
    store = BotStore("dialogue")
    store.upsert("майя", "Пиши отчёты", group="office", workspace=str(shared))
    store.upsert("лев", "Смотри сайт", group="office", workspace=str(shared))
    SpecStore(shared).init()
    SpecStore(shared).create_change("desk", request="Общая задача группы")
    view = board_view("dialogue", "office")
    assert view["request"]["text"] == "Общая задача группы"
    assert view["request"]["status"] == "in_progress"
    assert view["sdd"][0]["change_id"] == "desk"

    store.upsert("лев", "Смотри сайт", group="office", workspace=str(other))
    split = board_view("dialogue", "office")
    assert split["sdd"] == []
    assert split["request"]["text"] == ""
