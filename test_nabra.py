import json
import io, wave
import numpy as np
from nabra import RATE, clean_fillers, is_silent, join_edit, mix, safe_name, wav_bytes

# follow-up dictations: previous was pasted as "Hello. " (text + trailing space)
assert join_edit("Hello.", ", how are you?", True) == (2, ", how are you? ")   # "Hello, how are you? "
assert join_edit("I went to the", "store today.", True) == (1, " store today. ")  # no period to remove
assert join_edit("Hello.", "New idea.", False) == (0, "New idea. ")
assert join_edit("", "Hi.", True) == (0, "Hi. ")
assert clean_fillers(", uh, how are you?", continuing=True) == ", how are you?"
assert clean_fillers("and then we left.", continuing=True) == "and then we left."  # stays lowercase
assert clean_fillers("00:00") == clean_fillers("0:00") == clean_fillers("00:01") == ""  # timestamps for silence
assert clean_fillers("What about 00:01:00 gravity?") == "What about gravity?"
assert clean_fillers("Meet at 3:30 or 10:00.") == "Meet at 3:30 or 10:00."

assert clean_fillers("So, uh, tomorrow we need to like finish it.") == "So, tomorrow we need to like finish it."
assert clean_fillers("Um, I think so. Hmm okay") == "I think so. okay"
assert clean_fillers("Sam said the umbrella is here") == "Sam said the umbrella is here"  # no partial-word hits
assert clean_fillers("اممم غدا عندنا اجتماع") == ""  # English only: other scripts are dropped, not typed
assert clean_fillers("Get that beats mix get that beats mix.") == "Get that beats mix."  # model loop collapsed
assert clean_fillers("Hello hello, how are you?") == "Hello hello, how are you?"  # single-word repeats kept
assert clean_fillers("It costs €5 — café time.") == "It costs €5 — café time."  # accents/symbols are fine

m = mix(np.ones(3, np.float32), np.ones(5, np.float32) * 0.5)
assert len(m) == 5 and m[0] == 1.0 and m[4] == 0.5
assert safe_name('Plan: Q1/Q2 "roadmap"?') == "Plan Q1Q2 roadmap"
assert safe_name("اجتماع الفريق") == "اجتماع الفريق"
import re, nabra, config  # name_fixes from config.json: sound-alikes -> the user's spelling, in order
_fixes, nabra.NAME_FIXES = nabra.NAME_FIXES, [(re.compile(r"\bj[ao]h?n+ sm[iy]the?\b", re.I), "Jon Smyth"),
                                            (re.compile(r"\bj[ao]h?n+\b", re.I), "Jon")]
for heard in ("John Smith", "jonn smyth", "Jan Smithe", "Jon Smyth"):
    assert clean_fillers(f"My name is {heard}.") == "My name is Jon Smyth.", heard
assert clean_fillers("Jan's here, Jonn.") == "Jon's here, Jon."
assert clean_fillers("Johnny ate the jam.") == "Johnny ate the jam."  # real words untouched
nabra.NAME_FIXES = _fixes
assert config.notion_id("https://www.notion.so/My-Notes-0123456789abcdef0123456789ABCDEF?pvs=4") == "0123456789abcdef0123456789abcdef"
assert config.notion_id("01234567-89ab-cdef-0123-456789abcdef") == "0123456789abcdef0123456789abcdef"
assert config.notion_id("https://www.notion.so/My-Notes") == ""
assert is_silent(np.zeros(RATE, np.float32))
assert is_silent(np.ones(100, np.float32))           # too short
rng = np.random.default_rng(0)
room = rng.normal(0, 0.002, RATE * 2).astype(np.float32)        # this mic's measured background level
assert is_silent(room)                                         # silence + room noise: no Gemini call
click = room.copy(); click[8000:8800] += 0.3                   # 50 ms key click
assert is_silent(click)
speech = room.copy(); speech[4000:20000] += 0.05 * np.sin(np.arange(16000) * 0.2)  # 1 s of voice
assert not is_silent(speech)
word = room.copy(); word[8000:11200] += 0.025 * np.sin(np.arange(3200) * 0.2)  # one short word at normal volume
assert not is_silent(word)
with wave.open(io.BytesIO(wav_bytes(np.full(RATE, 2.0, np.float32)))) as w:  # out-of-range input is clipped
    assert w.getframerate() == RATE and w.getnframes() == RATE
import threading, keyboard, nabra
fired = threading.Semaphore(0)
block = nabra.shortcut_blocker(fired.release)
key = lambda sc, kind: type("E", (), {"scan_code": sc, "event_type": kind})()
assert block(key(93, "down")) is False and block(key(93, "down")) is False  # Fn+Copilot swallowed, repeat too
assert block(key(93, "up")) is False
assert [nabra._mech_requests.get_nowait() for _ in range(2)] == [False, True]  # notes key clicks too
assert block(key(110, "down")) is False and nabra.held()          # Copilot held = dictating
assert nabra._mech_requests.get_nowait() is False                 # Mechvibes unmuted while held
real_erase, erased = nabra.erase_last, threading.Semaphore(0)
nabra.erase_last = erased.release
assert block(key(14, "down")) is False and erased.acquire(timeout=1)  # Nabra+Backspace: swallowed, erases at once
assert block(key(14, "down")) is False and not erased.acquire(timeout=0.2)  # key repeat: no second erase
assert block(key(14, "up")) is False
nabra.erase_last = real_erase
assert block(key(110, "up")) is False and not nabra.held()
assert nabra._mech_requests.get_nowait() is True
assert block(key(14, "down")) is True                           # plain Backspace still types
assert block(key(56, "down")) is True and nabra._mech_requests.empty()     # Alt passes, no Mechvibes sound
assert block(key(2, "down")) is True and block(key(91, "down")) is True   # other keys pass
assert fired.acquire(timeout=1) and not fired.acquire(timeout=0.2)        # notes toggled exactly once
real_modes, nabra.MODES = nabra.MODES, {"dictate": False, "notes": False, "ask": True}
real_alt, nabra.alt_down = nabra.alt_down, lambda: False
assert block(key(110, "down")) is True and not nabra.held()        # dictation off: the key goes to other apps
assert block(key(93, "down")) is True and not fired.acquire(timeout=0.2)  # notetaker off: same
nabra.alt_down = lambda: True
assert block(key(110, "down")) is False and nabra.held() and nabra.state["ask"]  # AI helper still on
assert block(key(110, "up")) is False
nabra.MODES = dict(nabra.MODES, ask=False)
assert block(key(110, "down")) is True and not nabra.held()        # Alt+key with the helper off: passes too
nabra.MODES, nabra.state["ask"] = real_modes, False
nabra.alt_down = real_alt
nabra._lang.pop("talk", None)  # that AI-helper press would swallow the next language switch
while not nabra._mech_requests.empty():
    nabra._mech_requests.get_nowait()
real_ask, nabra.ASK_SCAN = nabra.ASK_SCAN, 88  # the AI helper on its own key (F12)
nabra.alt_down = lambda: False
assert block(key(88, "down")) is False and nabra.held() and nabra.state["ask"]  # its own key asks, no Alt needed
assert block(key(88, "up")) is False and not nabra.held()
nabra.alt_down = lambda: True
assert block(key(110, "down")) is False and not nabra.state["ask"]  # with its own key, Alt + Dictate just dictates
assert block(key(110, "up")) is False
nabra.ASK_SCAN, nabra.alt_down, nabra.state["ask"] = real_ask, real_alt, False
assert block(key(88, "down")) is True  # no own key: F12 is an ordinary key again
nabra._lang.pop("talk", None)
while not nabra._mech_requests.empty():
    nabra._mech_requests.get_nowait()

keyboard._pressed_events.clear()
def lang(sc, kind, now_held):
    keyboard._pressed_events.clear(); keyboard._pressed_events.update(dict.fromkeys(now_held))
    return nabra.language_hotkey(key(sc, kind))
assert not lang(56, "down", [56]) and not lang(42, "down", [56, 42])  # Alt then Shift: armed, not yet
assert lang(42, "up", [56])                                           # released: switch
assert not lang(56, "up", [])                                         # only once
assert not lang(56, "down", [56]) and not lang(42, "down", [56, 42]) and not lang(15, "down", [56, 42, 15])
assert not lang(42, "up", [56, 15])                                   # Alt+Shift+Tab: no switch
assert lang(57, "down", [91, 57]) and not lang(57, "down", [57])      # Win+Space switches, plain Space doesn't
keyboard._pressed_events.clear()

replies = iter([(200, b'{"candidates": [{"finishReason": "OTHER"}]}'),  # no text: must fall back
                (200, b'{"candidates": [{"content": {"parts": [{"text": " Hi. "}]}}]}')])
real_post, nabra._post = nabra._post, lambda model, body: next(replies)
assert nabra.gemini([{"text": "x"}], ("a", "b")) == "Hi."
# daily 429 quota exhaustion skips immediately to the next model (no sleep) and remembers the exhausted model
seen_models = []
def daily_429(model, body):
    seen_models.append(model)
    if model == "m1":
        return 429, b'{"error":{"details":[{"quotaId":"GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}}'
    return 200, b'{"candidates": [{"content": {"parts": [{"text": "Ok."}]}}]}'
nabra._exhausted.clear()
nabra._post = daily_429
assert nabra.gemini([{"text": "x"}], ("m1", "m2")) == "Ok." and seen_models == ["m1", "m2"]
seen_models.clear()
assert nabra.gemini([{"text": "x"}], ("m1", "m2")) == "Ok." and seen_models == ["m2"]  # m1 skipped
nabra._exhausted.clear()
nabra._post = real_post

from unittest.mock import Mock, patch
sockets = [Mock() for _ in range(6)]
with patch.object(nabra, "_connect", side_effect=sockets) as connect:
    nabra._prime(1)
    nabra._prime(2)
    nabra._prime(2)
    assert connect.call_count == 2
    assert nabra._checkout() is sockets[1]
    for sock in sockets[2:]:
        nabra._release(sock)
    sockets[0].close.assert_called_once()
    assert nabra._checkout() is sockets[-1]
    with patch.object(nabra.time, "monotonic", return_value=nabra.time.monotonic() + 60):
        nabra._prune()
    assert not nabra._idle

import os, tempfile
nabra.WORDS_FILE = os.path.join(tempfile.mkdtemp(), "words.txt")
assert nabra.with_words("P.") == "P."  # no word list: prompt unchanged
with open(nabra.WORDS_FILE, "w", encoding="utf-8") as f:
    f.write("# comment\nHajar\n\nجاد\n")
assert nabra.with_words("P.").startswith("P. Vocabulary hint, for spelling only: Hajar, جاد.")

import pill
pill.HUES.update(dictate=(pill.VIOLET, pill.MAGENTA, pill.INDIGO), notes=pill.NOTES_HUES, ask=pill.ASK_HUES)  # default hues: the user's config may differ
idle = pill.render(15 * pill.S, 3.5 * pill.S, "idle", 0, 0, False)
assert idle.shape == (pill.H, pill.W, 4)
assert idle[pill.H // 2, pill.W // 2, 3] > 200 and idle[0, 0, 3] == 0  # solid pill, see-through corners
assert (idle[..., :3] <= idle[..., 3:4]).all()                          # premultiplied alpha (Windows needs it)
loud = pill.render(30 * pill.S, 16 * pill.S, "recording", 1.0, 1.0, False)
b, g, r = (int(loud[pill.H // 2 + int(14 * pill.S), pill.W // 2, i]) for i in range(3))  # just inside the edge
assert b > g and r > g  # purple glow while speaking
notes = pill.render(26 * pill.S, 13 * pill.S, "notes", 1.0, 0.5, True)
assert notes[pill.H // 2 - int(11 * pill.S), pill.W // 2, 3] > 200  # notes mode is the full-size pill, not the dot

frames = [pill.render(44 * pill.S, 14 * pill.S, "working", t, 0, False, ask=True) for t in (0, .25, .5)]
assert all(np.array_equal(f[..., 3], frames[0][..., 3]) for f in frames)
assert all(np.max(np.abs(f.astype(int) - frames[0])) > 80 for f in frames[1:])
# taskbar slide: the pill's floor rides the taskbar's real edge down, and leads it up
class FakeUser32:
    top = 1032
    def GetSystemMetrics(self, i): return 1080
    def FindWindowW(self, *a): return 1
    def GetWindowRect(self, hwnd, rect):
        r = rect._obj; r.top, r.bottom = self.top, self.top + 48; return 1
real_user32, pill.user32 = pill.user32, FakeUser32()
fake = pill.user32; pill._tray, pill._tray_top, pill._sliding_away = None, 1080, False
fake.top = 1060; assert pill.floor_y() == 1032          # sliding up: aim for its final top
fake.top = 1032; assert pill.floor_y() == 1032
fake.top = 1050; assert pill.floor_y() == 1050          # sliding down: follow its real edge, not the bottom
fake.top = 1070; assert pill.floor_y() == 1070
fake.top = 1078; assert pill.floor_y() == 1080          # hidden
pill.user32 = real_user32
sent = []
real_send, real_write, real_fg = keyboard.send, keyboard.write, nabra.ctypes.windll.user32.GetForegroundWindow
keyboard.send, keyboard.write = sent.append, lambda t: sent.append("write " + t)
real_release, keyboard.release = keyboard.release, lambda k: sent.append("release " + k)
nabra.ctypes.windll.user32.GetForegroundWindow = lambda: 7
nabra._last.update(undo=(5, ". "), window=7, typed=False)
nabra.erase_last()
assert sent == ["release left windows", "release shift"] + ["backspace"] * 5 + ["write . "]
assert nabra._last["undo"] is None and nabra._mech_requests.get_nowait() == "now"  # Mechvibes muted first
sent.clear(); nabra.erase_last(); assert sent == []                # nothing left to erase: no keys sent
keyboard.send, keyboard.write, nabra.ctypes.windll.user32.GetForegroundWindow = real_send, real_write, real_fg
keyboard.release = real_release

# voice spectrum -> bubble: a low hum lands in the low band, a hiss in the high band
tt = np.arange(800) / RATE
pill.feed((0.05 * np.sin(2 * np.pi * 150 * tt)).astype(np.float32)); assert pill.state["bands"].argmax() == 0
pill.feed((0.05 * np.sin(2 * np.pi * 3000 * tt)).astype(np.float32)); assert pill.state["bands"].argmax() == 2
pill.feed(np.zeros(0, np.float32))                                   # empty chunk: ignored
# the pill keeps its capsule shape however loud the voice (it used to bend into a trapezoid)
calm = pill.render(30 * pill.S * 1.1, 16 * pill.S * 1.1, "recording", 2.0, 0.0, False, (1, 1, 1))
wavy = pill.render(30 * pill.S * 1.1, 16 * pill.S * 1.1, "recording", 2.0, 1.2, False, (1, 1, 1))
assert (calm[..., 3] == wavy[..., 3]).all()
# a saved note keeps its recording right beside it, same name, embedded so Obsidian can play it
import datetime, tempfile, nabra
with tempfile.TemporaryDirectory() as vault:
    old = nabra.CFG, nabra.NOTES_DIR, nabra.transcribe_note, nabra.summarize
    nabra.CFG, nabra.NOTES_DIR = dict(nabra.CFG, notes_to="obsidian"), os.path.join(vault, "Voice Notes")
    nabra.transcribe_note = lambda a: "one two three four five six seven eight nine"
    nabra.summarize = lambda t: ("Test", "sum")
    nabra.finish_note(np.zeros(RATE, np.float32), datetime.datetime(2026, 12, 1, 9, 5, 3))
    nabra.CFG, nabra.NOTES_DIR, nabra.transcribe_note, nabra.summarize = old
    note = open(os.path.join(vault, "Voice Notes", "2026-12-01 090503 Test.md"), encoding="utf-8").read()
    assert "![[2026-12-01 090503 Test.mp3]]" in note
    assert os.path.exists(os.path.join(vault, "Voice Notes", "2026-12-01 090503 Test.mp3"))
    assert sorted(os.listdir(os.path.join(vault, "Voice Notes"))) == ["2026-12-01 090503 Test.md", "2026-12-01 090503 Test.mp3"]  # no Audio folder, no leftover WAV
# quiet class audio: a far-off voice gets boosted even with a loud desk knock in it; silence stays silent
far = (0.01 * np.sin(np.arange(RATE * 10) / 5)).astype(np.float32)
far[RATE] = 0.9  # the knock
lev = nabra.level(far)
assert np.abs(lev[RATE * 2:]).max() > 0.4 and np.abs(lev).max() <= 1.0  # knock is limited, not clipped past full scale
assert not nabra.level(np.zeros(RATE, np.float32)).any()
assert nabra.transcribe_note(np.full(RATE, 0.002, np.float32)) == ""  # empty room: nothing sent to Gemini
# AI helper (Alt+Copilot): the pill turns bluer, the reply splits into question + answer, markdown becomes card blocks
tint = lambda f: f[..., 0].astype(int).sum() - f[..., 2].astype(int).sum()  # blue minus red (BGRA)
asking, purple = (pill.render(30 * pill.S, 16 * pill.S, "recording", 1.0, 0.5, False, ask=a) for a in (True, False))
assert tint(asking) > tint(purple)
pink = pill.render(26 * pill.S, 13 * pill.S, "notes", 1.0, 0.5, False)
dictating = pill.render(26 * pill.S, 13 * pill.S, "recording", 1.0, 0.5, False)
assert tint(pink) < tint(dictating)  # notetaker glows pinker (more red, less blue) than dictation
old = nabra.gemini, nabra.is_silent, nabra.live.gather, nabra.answer.prefetch, nabra.answer.prefetch_lookups
nabra.answer.prefetch = lambda panels: None  # fake panels below are plain strings
early = []
nabra.answer.prefetch_lookups = early.extend  # picture and sources start loading before the answer is written
nabra.is_silent = lambda a: False
prompts, asked = [], {}
def fake_gemini(parts, models, json_mode=False):
    prompts.append(parts[-1]["text"])
    return ('{"q": "Who leads the Premier League?", "topics": ["pl"], "search": "", "place": "", "image": "Arsenal F.C.", '
            '"sources": ["Premier League", "2026-27 Premier League"]}' if json_mode else "Arsenal lead.\nBy 6 points.")
nabra.gemini = fake_gemini
nabra.live.gather = lambda topics, search, place: (asked.update(topics=topics) or "1. Arsenal 29 pts",
                                                  [("Premier League table · ESPN", "https://www.espn.com/x")], ["panel"])
assert nabra.ask(np.zeros(RATE, np.float32)) == ("Who leads the Premier League?",
    "[image: Arsenal F.C.]\nArsenal lead.\nBy 6 points.\n[source: Premier League]\n[source: 2026-27 Premier League]"
    "\n[link: Premier League table · ESPN | https://www.espn.com/x]", ["panel"])
assert early == [("img", "Arsenal F.C."), ("src", "Premier League"), ("src", "2026-27 Premier League")]
assert asked["topics"] == ["pl"] and "1. Arsenal 29 pts" in prompts[-1]  # the answer is written from the live data
nabra.gemini = lambda parts, models, json_mode=False: '{"q": "", "topics": []}'
assert nabra.ask(np.zeros(RATE, np.float32)) == ("", "", [])  # nothing asked: no card
prompts.clear()
nabra.gemini = lambda parts, models, json_mode=False: prompts.append(json_mode) or '{"q": "What is pi?", "topics": [], "answer": "About 3.14."}'
assert nabra.ask(np.zeros(RATE, np.float32))[1].startswith("About 3.14.") and set(prompts) == {True}  # timeless: no answer call (the route call races 2 models)
events = []
old_open, old_text = nabra.answer.open_stream, nabra.answer.stream_text
nabra.answer.open_stream = lambda q, image: events.append(q)
nabra.answer.stream_text = events.append
nabra.ask(np.zeros(RATE, np.float32), stream=True)
assert events == ["What is pi?", "About 3.14."]
nabra.answer.open_stream, nabra.answer.stream_text = old_open, old_text
# follow-ups: the last question and answer ride along with the next route call, for 10 minutes
seen = []
nabra.gemini = lambda parts, models, json_mode=False: seen.append(str(parts)) or '{"q": "How many digits?", "topics": [], "answer": "Infinite."}'
nabra.ask(np.zeros(RATE, np.float32))
assert "What is pi?" in seen[0] and "About 3.14." in seen[0]
nabra._prev_ask["time"] -= nabra.FOLLOW_UP_SECS + 1
seen.clear()
nabra.ask(np.zeros(RATE, np.float32))
assert "How many digits?" not in seen[0]  # stale: a new topic
# citations: only the cited live pages are listed, numbered as in the text; the card draws [n] as superscripts
nabra.gemini = lambda parts, models, json_mode=False: ('{"q": "Who won?", "topics": ["web"], "sources": ["X"]}' if json_mode
                                                       else "PSG won [2], on penalties [1, 2].")
gather_before = nabra.live.gather
nabra.live.gather = lambda topics, search, place: ("[1] a\n[2] b", [("A", "https://a.example"), ("B", "https://b.example"), ("C", "https://c.example")], [])
body = nabra.ask(np.zeros(RATE, np.float32))[1]
nabra.live.gather = gather_before
assert body.endswith("[link: ¹  A | https://a.example]\n[link: ²  B | https://b.example]") and "C |" not in body and "[source:" not in body
assert nabra.answer.blocks("PSG won [2], on penalties [1, 2].")[0] == ("p", "PSG won², on penalties¹ ².")
import time as _t
calls = []
def slow_first(*a, **k):  # Gemini sitting on the first request: the hedged second one should win
    calls.append(1)
    _t.sleep(3 if len(calls) == 1 else 0)
    return "fast" if len(calls) > 1 else "slow"
nabra.gemini, nabra.HEDGE_AFTER = slow_first, 0.1
start = _t.time()
assert nabra.hedged([], ()) == "fast" and _t.time() - start < 1
# fast reply: hedged() sends only 1 request (does not burn quota on duplicate simultaneous calls)
fast_calls = []
nabra.gemini, nabra.HEDGE_AFTER = (lambda *a, **k: fast_calls.append(a[1]) or "quick"), 1.5
assert nabra.hedged([], ("m1", "m2")) == "quick" and fast_calls == [("m1", "m2")]
nabra.HEDGE_AFTER = 2.5
prompts.clear()
nabra.gemini = lambda parts, models, json_mode=False: prompts.append(json_mode) or '{"q": "PL standings", "topics": ["pl"], "only_table": true}'
assert nabra.ask(np.zeros(RATE, np.float32)) == ("PL standings", "", ["panel"]) and all(prompts)  # just the table: only the hearing call, never the answer call
prompts.clear()  # a sung line: the song card straight from live.song, no answer call
nabra.gemini = lambda parts, models, json_mode=False: prompts.append(json_mode) or '{"q": "What song is this?", "topics": ["song"], "search": "Band Tune"}'
old_song, nabra.live.song = nabra.live.song, lambda q: f"[song: {q} | Band | https:// | https://music.youtube.com/watch?v=x]"
assert nabra.ask(np.zeros(RATE, np.float32))[1].startswith("[song: Band Tune") and all(prompts)
nabra.live.song = old_song

# a video request: the card straight from live.video (thumbnail, title, channel, open button), no answer call
nabra.gemini = lambda parts, models, json_mode=False: '{"q": "Show me the trailer", "topics": ["video"], "search": "Dune trailer"}'
old_get, nabra.live._get = nabra.live._get, lambda url: (
    b'..."videoRenderer":{"videoId":"abcdefghijk","thumbnail":{"thumbnails":[{"url":"https://i.ytimg.com/vi/abcdefghijk/hq720.jpg?a=1\\u0026b=2"}]},'
    b'"title":{"runs":[{"text":"Dune \\"Part Two\\" Trailer"}]},"ownerText":{"runs":[{"text":"Warner Bros."}]}...')
assert nabra.ask(np.zeros(RATE, np.float32))[1] == ('[song: Dune "Part Two" Trailer | Warner Bros. | '
    'https://i.ytimg.com/vi/abcdefghijk/hq720.jpg?a=1&b=2 | https://www.youtube.com/watch?v=abcdefghijk]')
nabra.live._get = old_get
prompts.clear()  # a recited ayah: the Quran card straight from live.quran, no answer call
nabra.gemini = lambda parts, models, json_mode=False: prompts.append(json_mode) or '{"q": "Which surah is this from?", "topics": ["quran"], "search": "2:255"}'
old_quran, nabra.live.quran = nabra.live.quran, lambda ref, heard="": f"quran {ref}"
assert nabra.ask(np.zeros(RATE, np.float32))[1] == "quran 2:255" and all(prompts)
nabra.gemini = lambda parts, models, json_mode=False: '{"q": "Surah Yusuf", "topics": ["quran"], "search": "12"}'
assert nabra.ask(np.zeros(RATE, np.float32))[1] == "quran 12"  # "play Surah Yusuf": the whole surah, playable
nabra.live.quran = old_quran
prompts.clear()  # "Barcelona next game": just the match card, no answer call
nabra.gemini = lambda parts, models, json_mode=False: prompts.append(json_mode) or '{"q": "Barcelona next game", "topics": ["nextgame"], "search": "Barcelona"}'
old_next, nabra.live.next_game = nabra.live.next_game, lambda team: f"match {team}"
assert nabra.ask(np.zeros(RATE, np.float32))[1] == "match Barcelona" and all(prompts)
nabra.gemini = lambda parts, models, json_mode=False: r'{"q": "Bar\u00e next game", "topics": ["nextgame"], "search": "Barcelona"}'
assert nabra.ask(np.zeros(RATE, np.float32))[1] == "match Barcelona"  # a broken \u escape from the model no longer kills it
nabra.live.next_game = old_next
nabra.gemini = lambda parts, models, json_mode=False: '{"q": "Al Jazeera live", "topics": ["aljazeera"]}'
old_aj, nabra.live.aljazeera = nabra.live.aljazeera, lambda: "aj card"
assert nabra.ask(np.zeros(RATE, np.float32))[1] == "aj card"  # "Al Jazeera": the live audio card
nabra.live.aljazeera = old_aj
import datetime as _dt  # kick-off shown in Qatar time: 20:30 UTC is 11:30 PM in Doha
assert _dt.datetime(2026, 12, 2, 20, 30, tzinfo=_dt.timezone.utc).astimezone(nabra.live.QATAR).strftime("%H:%M") == "23:30"
nabra.gemini, nabra.is_silent, nabra.live.gather, nabra.answer.prefetch, nabra.answer.prefetch_lookups = old
import answer
assert answer.blocks("## Facts\n\n- **Tall** tower\n[image: Eiffel Tower]\nIt is `big`.") == [
    ("h", "Facts"), ("li", "•  Tall tower"), ("img", "Eiffel Tower"), ("p", "It is big.")]
# song card: the header line, then lyrics kept whole (a lyric that looks like markdown is not parsed)
assert answer.blocks("[song: Tune | Band | https:// | https://music.youtube.com/watch?v=x]\n[lyrics]\n# la la\n[image: x]") == [
    ("song", ("Tune", "Band", "https://", "https://music.youtube.com/watch?v=x")), ("lyrics", "# la la\n[image: x]")]
assert answer.blocks("[match: Barcelona | https://a/b.png | Celta | https:// | LALIGA | Today | 11:30 PM Qatar time]") == [
    ("match", ("Barcelona", "https://a/b.png", "Celta", "https://", "LALIGA", "Today", "11:30 PM Qatar time"))]
assert answer.blocks("[arabic: بِسْمِ ٱللَّهِ ۝١]") == [("arabic", "بِسْمِ ٱللَّهِ ۝١")]  # one flowing block, inline ayah signs
# a recited ayah is placed by its words, not by the model's guess (here a wrong guess of 12:1 for Yusuf 12:4)
_old_text, a, b = list(nabra.live._quran), nabra.live._plain("الر تلك آيات الكتاب المبين"), nabra.live._plain("إذ قال يوسف لأبيه يا أبت إني رأيت")
nabra.live._quran[:] = [(12, 1, set(a), set(zip(a, a[1:]))), (12, 4, set(b), set(zip(b, b[1:])))]
assert nabra.live.find_ayah("إِذْ قَالَ يُوسُفُ لِأَبِيهِ", (12, 1)) == (12, 4)
assert nabra.live.find_ayah("hello there") is None
nabra.live._quran[:] = _old_text
assert answer.blocks("[arabic:بِسْمِ اللَّهِ]\nIn the name of Allah") == [("arabic", "بِسْمِ اللَّهِ"), ("p", "In the name of Allah")]
# fact-check sources: model-named, resolved to the real Wikipedia article, else a Google search; never a made-up URL
assert answer.blocks("## PL\n| # | Team | Pts |\n|---|:--|--:|\n| 1 | **Arsenal** | 29 |\n[link: ESPN | https://espn.com/t]") == [
    ("h", "PL"), ("table", [["#", "Team", "Pts"], ["1", "Arsenal", "29"]]), ("link", ("ESPN", "https://espn.com/t"))]
assert answer.blocks("[source: Eiffel Tower]\n[link: bad | javascript:alert(1)]") == [
    ("src", "Eiffel Tower"), ("p", "[link: bad | javascript:alert(1)]")]
old = answer._wiki, answer._jobs
answer._wiki = lambda q, **p: {"title": "Eiffel Tower", "fullurl": "https://en.wikipedia.org/wiki/Eiffel_Tower"} if "Eiffel" in q else {}
answer._jobs = __import__("queue").Queue()
answer.show("How tall is it?", "About 330 m.\n[source: Eiffel Tower]\n[source: Eiffel Tower height]\n[source: xyzzy]")
_, q, items = answer._jobs.get_nowait()
assert [v for k, v in items if k == "link"] == [
    ("Eiffel Tower · Wikipedia", "https://en.wikipedia.org/wiki/Eiffel_Tower"),
    ("Search: Eiffel Tower height", "https://www.google.com/search?q=Eiffel+Tower+height"),  # same article: searched instead
    ("Search: xyzzy", "https://www.google.com/search?q=xyzzy"),
    ("Search: How tall is it?", "https://www.google.com/search?q=How+tall+is+it%3F")]  # the question itself, always
answer._wiki, answer._jobs = old
# Alt + the Copilot key (which sends Shift) is the AI helper, not an Alt+Shift keyboard-language switch
import types, keyboard
def press(sc, kind):
    (keyboard._pressed_events.__setitem__(sc, 1) if kind == "down" else keyboard._pressed_events.pop(sc, None))
    return nabra.language_hotkey(types.SimpleNamespace(scan_code=sc, event_type=kind))
keyboard._pressed_events.clear()
press(56, "down"); press(42, "down"); nabra._lang["talk"] = True  # Alt held, Copilot sends Shift, ask mode starts
assert not press(42, "up") and not press(56, "up")
press(56, "down"); press(42, "down")  # a real Alt+Shift afterwards still switches
assert press(42, "up")
keyboard._pressed_events.clear()
print("ok")
# settings: one picked colour -> three glow hues starting at itself; an older config still gets new nested defaults
import pill, json as _json
assert [list(h.round()) for h in pill.hues("#22c3a6")][0] == [34, 195, 166] and len(pill.hues("#22c3a6")) == 3
with tempfile.TemporaryDirectory() as d:
    old_path, config.PATH = config.PATH, os.path.join(d, "config.json")
    open(config.PATH, "w").write(_json.dumps({"modes": {"notes": False}, "sound": "off"}))
    c = config.load()
    config.PATH = old_path
    assert c["modes"] == {"dictate": True, "notes": False, "ask": True} and c["sound"] == "off" and c["colors"]["ask"]
config.play("off", "error")  # silent, returns at once
import settings  # Save restarts Nabra, but never while the notetaker records or writes a note
with tempfile.TemporaryDirectory() as d:
    old_data, config.DATA = config.DATA, d
    for lines, busy in (([], False), (["notetaker ON (mic + system audio)"], True),
                        (["notetaker ON", "notetaker OFF, transcribing..."], True),
                        (["notetaker ON", "notetaker OFF, transcribing...", "note saved: x.md", "copilot key down"], False)):
        with open(os.path.join(d, "nabra.log"), "w", encoding="utf-8") as f:
            f.write("".join(l + chr(10) for l in lines))
        assert settings.nabra_busy() is busy, lines
    config.DATA = old_data
import effects
from PIL import Image
m = effects.rounded_mask(100, 120, 20)
assert m.size == (100, 120) and m.getpixel((0, 0)) == 0 and m.getpixel((50, 60)) == 255
print("settings ok")
