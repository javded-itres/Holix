# Live voice

Talk to the agent in real time. You speak, the agent answers out loud, and you can interrupt. The same session serves the browser page and an Asterisk call.

Live dialogue uses chat mode: one model reply, without tools. Commands such as find, start, make, create, and look run ReAct immediately. Think, imagine, and tell stay in chat. Without one of those commands, the mode follows the dialogue. Other gateway chats keep their own mode.

The gateway must be running (`holix gateway start`). Speech recognition is the Telegram voice path: local faster-whisper (`uv sync --extra voice`) or an HTTP API (`HOLIX_WHISPER_BACKEND`, `HOLIX_WHISPER_BASE_URL`).

## Browser

The conversation screen is the extension [holix-voice-ui](https://github.com/javded-itres/holix-voice-ui). `gateway start` does not launch it:

```bash
holix -p default voice
```

Open the URL the command prints (default `http://127.0.0.1:8094`). The page calls the gateway at `ws://127.0.0.1:8000/v1/voice/live` and names the profile from `-p`. That name is shown under the title. Another gateway: `holix -p default voice --gateway http://127.0.0.1:8000`.

Web, Mac, and iPhone live in the sibling project `HolixDialogue` (`web`, `iOS`, `macOS`). They show the same core, halo, and dialogue. Serve the page with `python3 web/server.py`. The first app window asks for the profile and key, then stores the key in the dialogue settings. After that the gateway, profile, key, and device permissions (call, text, camera, photo, contacts, location, notification) live in Settings. During a live dialogue the agent uses the same actions through `device_action`. On an iPhone the gateway address is the computer's LAN address.

Start the call, allow the microphone, and talk. The interrupt button stops the turn at once, including while the agent is thinking or speaking. Your voice does the same. While a tool is running, speech does not cut the turn: say stop, остановить, прекрати, or закончи, or press Interrupt.

Tools run the same way as for the main agent. Allow and Deny appear under the core only when the core itself requires permission. That tool waits until you choose. While a tool runs, the core animates: calmer in chat, faster with a gold scan in ReAct.

If the gateway requires a key, enter it in Settings or in the app's first window. Otherwise the page works without one.

The Dialogue column on the right holds the lines and the phrase field. The agent's reply is rendered as markdown: paragraphs, lists, emphasis, and links. An image or video the agent generates appears in that column on its own. Until a call starts, Start the conversation sits in the middle of the core. Hang up, Interrupt, and Settings slide out from the top Menu button. The dialogue column stays closed until the Chat tab on the right opens it; Hide closes it again. While the column is closed, a new line or picture lights that tab gold. Refreshing the page does not cut the turn or cancel a tool. The dialogue belongs to the API key and the profile. The page shows the transcript, pictures, and a pending permission again, and a tool that already started keeps running. Hang up stops that dialogue. Remember voice in the menu asks for four phrases read aloud, one after another. The print is stored after all four. After that only that voice can give microphone commands: another voice does not start a turn and does not stop a tool. Typed text still works. The Settings button opens the voice and the model. Voices: Ksenia, Baya, Ksenia light, Aidar, Eugene. The voice is stored on the profile (`extension_settings/voice_ui.yaml`) and is used from the next reply. The model is chosen from the list the agent already has and is used from the next reply.

While `HOLIX_TTS_BASE_URL` is empty, the browser speaks the reply. A phone needs server TTS, or the handset stays silent.

## Your own UI

WebSocket: `ws://127.0.0.1:8000/v1/voice/live?sample_rate=16000`

- Send PCM16, mono, little-endian, at `sample_rate` (8000–48000).
- Binary frames back are the same PCM16.
- Text frames are JSON: `state` (`listening`, `hearing`, `thinking`, `speaking`), `level`, `transcript`, `trace` (recognition, thinking, tools), `agent` (markdown), `media` (`text` is the file token, `state` is `image` or `video`), `barge_in`, `error`. The file is `GET /v1/voice/media/{token}` with the same key. The page can also send `{"type":"say","text":"…"}`.
- Interrupt with `{"type":"barge"}`. Hang up with `{"type":"stop"}`.
- When the core requires permission, the page receives `{"type":"tool","id","name","args","text"}` and answers `{"type":"tool","id","allow":true}` or `allow:false`. Other tools run without the window.
- One voice print: `GET` and `POST /v1/voice/print`. The POST body is `{"clips":[...]}` with four base64 mono PCM16 WAVs. The profile stores the average vector, not the recordings.
- Voice, model, and column visibility: `GET` and `PUT /v1/voice/settings` with `{"voice":"xenia","show_chat":true,"model":"glm-5.3-flash"}`. Voices: `xenia`, `baya`, `kseniya`, `aidar`, `eugene`. `model` must already be in the agent's list. The response includes `models`.

A phrase ends after a short pause (about 0.5 s). Speech interrupts the agent while it speaks, thinks, or prepares audio. While a tool is running, only a stop command or the Interrupt button cuts the turn.

## Asterisk

Enable the phone listener and speech synthesis, then restart the gateway:

```bash
HOLIX_VOICE_AUDIOSOCKET_PORT=9092
HOLIX_TTS_BASE_URL=http://127.0.0.1:4000
HOLIX_TTS_API_KEY=...
HOLIX_TTS_MODEL=tts-1
HOLIX_TTS_VOICE=alloy
```

`HOLIX_TTS_BASE_URL` is an OpenAI-compatible `POST /v1/audio/speech`. Raw PCM is expected at 24000 Hz (`HOLIX_TTS_SAMPLE_RATE`). Holix sends 8000 Hz to the handset.

Dialplan:

```ini
[from-internal]
exten => 9000,1,NoOp(Holix live)
 same => n,Answer()
 same => n,Set(HOLOX_ID=${SHELL(uuidgen | tr -d '\n')})
 same => n,AudioSocket(${HOLOX_ID},127.0.0.1:9092)
 same => n,Hangup()
```

Asterisk 18+ with the `AudioSocket` application. Bind address: `HOLIX_VOICE_AUDIOSOCKET_HOST` (default `127.0.0.1`). The call id becomes the conversation id, so history stays on that call.

Dial 9000. Talk after the answer. Speech over the agent interrupts it: playback stops and listening starts again.
