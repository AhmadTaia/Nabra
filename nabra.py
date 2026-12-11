"""Nabra: hold the Copilot key to dictate (English), press Fn+Copilot to toggle the notetaker.

Speech-to-text runs on Gemini: local Whisper engines are blocked by Smart App Control on this PC.
"""
import base64, collections, ctypes, datetime, http.client, io, json, os, queue, re, subprocess, sys, threading, time, wave

import numpy as np
import keyboard, pyperclip, soundcard as sc
from pill import Pill, feed, set_colors, state
import answer, config, live
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

RATE = 16000
# scan codes = physical keys, so they work the same on English and Arabic layouts
# the Copilot key sends Win+Shift+F23 (F23 held while held); Fn+Copilot on this MSI sends the Menu key
CFG = config.load()  # config.json, written by settings.py
TALK_SCAN, NOTES_SCAN = CFG["dictate_key"], CFG["notes_key"]
ASK_SCAN = CFG.get("ask_key") or 0  # the AI helper's own key; 0: Alt + the dictate key
MODES = CFG["modes"]  # dictate / notes / ask: a mode that is off leaves its key alone
set_colors(CFG["colors"], config.DEFAULTS["colors"])
ERASE_SCAN = 14  # Backspace: tapped while the Copilot key is held, erases the last dictation
COPILOT_EXTRAS = {91, 42, 64}  # Win, Shift and the unnamed scan 64 that come with those keys: not typing
NOTES_DIR = CFG["notes_folder"]
# dictation: lite was the most accurate in the English benchmark (0.92) and the only model whose free daily
# quota held up; the speech model ran out of quota after a few clips, so it is only the backup
AUDIO_MODELS = ("gemini-flash-lite-latest", "gemini-3.1-flash-lite", "gemini-3.5-transcribe")
# note summaries: Pro needs a paid (billing-enabled) API key; on the free tier it answers 429 and lite takes over
TEXT_MODELS = ("gemini-pro-latest", "gemini-flash-lite-latest", "gemini-3.1-flash-lite")
API_KEY = CFG["api_key"] or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
READ_WAIT = 0.05            # mic is read every 50 ms (see mic_reader)
BUFFER = RATE // 2           # 0.5 s device buffer: the default ~10 ms overflowed between reads and lost half the audio
SYNC_SLACK = RATE // 5      # device latency allowance before a silent stream is padded with zeros
PRE_ROLL = 6                # keep 300 ms from before the key press so the first syllable is not clipped
MIN_SECONDS = 0.3
# voice check before calling Gemini: given silence, it invents words ("Hello.", "Meow."). Levels are averaged over
# 100 ms first, so short key clicks and bumps fade out while even quiet, sustained speech stays above threshold.
# Measured on this mic: 5 quiet-room takes stay at 0 s, near-whisper speech (peak ~0.02) passes.
VAD_FRAME, VAD_SMOOTH, VAD_MIN_RMS, MIN_VOICED = RATE // 50, 5, 0.0025, 0.15  # a key click scores 0.14 s, a short quiet word 0.2 s
MIN_PEAK = 0.01  # this room never peaks above ~0.002; normal-volume speech peaks at 0.02+ (from nabra.log)
MIN_NOTE_WORDS = 8          # shorter notes ("Hello.") are accidental presses: not saved to Obsidian
CHUNK_SECONDS = 300         # Gemini inline audio is capped at 20 MB per request; 5 min of WAV is ~10 MB

# the speaker is Muslim: without this, Allah, Jummah or Allahu Akbar come out as the nearest English sound-alike
ISLAMIC_TERMS = (
    "The speaker is Muslim and often uses Islamic and Arabic religious terms in English speech. When one is said, "
    "write it with its usual English spelling, never as a similar-sounding English word, for example: Allah, "
    "the Prophet, peace be upon him, Quran, surah, ayah, hadith, Sunnah, salah, dua, wudu, Jummah, masjid, imam, "
    "Ramadan, Eid, iftar, suhoor, taraweeh, zakat, Hajj, Umrah, Makkah, Madinah, Bukhari, inshallah, mashallah, "
    "alhamdulillah, subhanallah, bismillah, astaghfirullah, Allahu Akbar, assalamu alaikum, jazakallah khair. "
    "This is only for single terms inside English sentences: if the audio is mostly Arabic or another language, "
    "do not transliterate it. Use Latin letters only, and never add these words unless they were clearly said."
)
TRANSCRIBE_RULES = (
    "Write a clean transcript of this English audio, as if the speaker had typed it. "
    "Delete every filler word and hesitation: um, uh, er, ah, hmm, 'like' and 'you know' when used as fillers. "
    "Also delete false starts and repeated words. Add normal punctuation. Write in English only. "
    "Only write words you clearly hear. Never guess, never invent, never fill gaps: if the audio is silence, "
    "noise, mumbling, background chatter or not clear English speech, write nothing at all. "
) + ISLAMIC_TERMS
TRANSCRIBE_PROMPT = TRANSCRIBE_RULES + " Output only the transcript, or nothing."
# a follow-up dictation soon after the last one, with nothing typed in between, may finish the same sentence
CONTEXT_SECONDS = 30
CONTEXT_MODELS = ("gemini-flash-lite-latest", "gemini-3.1-flash-lite", "gemini-flash-latest")  # need JSON + reasoning, not just transcription
CONTINUE_PROMPT = TRANSCRIBE_RULES + """
The speaker dictated this a few seconds ago and it is already typed: «PREV»
Decide whether this new audio continues that same sentence or thought:
- previous text is unfinished ("I went to the") -> continues, no comma.
- previous text is a short fragment, greeting or name ("Hello", "Okay so", "Sam") -> continues, join with a comma.
- previous text is a complete sentence and the new audio starts a new idea or request -> does not continue.
Return JSON: {"continues": true or false, "text": "..."}.
If it continues, write "text" so it reads naturally right after the previous text once its final period is removed:
start with ", " if a comma belongs at the join, otherwise start directly with the next word,
lowercase unless it is a name. If it does not continue, write "text" as a new sentence. Empty text if no speech."""
SUMMARY_PROMPT = """Below is an English voice note transcript.
Return JSON with exactly these keys:
"title": the topic or subject of the note in 1-4 words, like a folder name: e.g. "AP Physics", "Client Meeting",
"Calculus Homework", "Team Standup", "Doctor Appointment". Name the broad subject (the class or course, or the
kind of meeting), not the narrow sub-topic: a lesson on projectile motion is "Physics", or "AP Physics" if the
course is named. Never a sentence.
"summary": 3-6 markdown bullet points of key points and action items, as one string.

Transcript:
"""


# ---------------- Gemini ----------------

HOST = "generativelanguage.googleapis.com"
IDLE_RECONNECT = 45  # seconds; Google drops idle connections, so reopen before the next dictation needs it
# Connections are checked out exclusively. The mic loop never waits on DNS or TLS.
_idle, _idle_lock = [], threading.Lock()


def _prune():
    # Called under the lock. Oldest first, newest checked out first.
    while _idle and time.monotonic() - _idle[0][0] >= IDLE_RECONNECT:
        _idle.pop(0)[1].close()


def _connect():
    conn = http.client.HTTPSConnection(HOST, timeout=10)
    conn.connect()
    conn.sock.settimeout(60)
    return conn


def _release(conn):
    with _idle_lock:
        _prune()
        if conn.sock:
            if len(_idle) == 4:
                _idle.pop(0)[1].close()
            _idle.append((time.monotonic(), conn))
            return
    conn.close()


def _checkout():
    with _idle_lock:
        _prune()
        if _idle:
            return _idle.pop()[1]
    return _connect()


def _prime(count):
    with _idle_lock:
        _prune()
        if sum(time.monotonic() - used < IDLE_RECONNECT - 10 for used, _ in _idle) >= count:
            return
    try:
        _release(_connect())
    except OSError:
        pass  # offline: the request itself will report any error


def _post(model, body):
    conn = _checkout()
    try:
        conn.request("POST", f"/v1beta/models/{model}:generateContent", body,
                     {"Content-Type": "application/json", "x-goog-api-key": API_KEY})
        r = conn.getresponse()
        raw = r.read()
    except Exception:
        conn.close()
        raise
    _release(conn)
    return r.status, raw


_exhausted, _exhausted_lock = {}, threading.Lock()  # model -> unix time when daily/long 429 cooldown expires


def _active_models(models):
    """Models not known to be out of daily quota, preserving order (falls back to all if every model is marked)."""
    now = time.time()
    with _exhausted_lock:
        ready = [m for m in models if now >= _exhausted.get(m, 0)]
    return tuple(ready) if ready else tuple(models)


def _mark_exhausted(model, raw):
    """If 429 is a daily quota limit (or asks to wait > 60 s), remember it so we skip retrying and sleeping."""
    if b"PerDay" in raw:
        delay = 3600
    else:
        m = re.search(rb'"retryDelay"\s*:\s*"(\d+)s"', raw)
        delay = int(m[1]) if m else 0
    if delay <= 60:
        return False
    with _exhausted_lock:
        _exhausted[model] = time.time() + min(delay, 3600)
    return True


def gemini(parts, models, json_mode=False):
    body = {"contents": [{"parts": parts}]}
    if json_mode:
        body["generationConfig"] = {"responseMimeType": "application/json"}
    body, pool = json.dumps(body), list(_active_models(models))
    model, last_err = 0, None
    attempts = max(4, len(pool) + 1)
    for attempt in range(attempts):
        if not pool:
            break
        cur = pool[model]
        try:
            status, raw = _post(cur, body)
        except TimeoutError as e:
            last_err = RuntimeError(f"Gemini unreachable: {e}")
            model = (model + 1) % len(pool)  # this model is hanging: try the other one
            if attempt == attempts - 1:
                raise last_err from e
            continue
        except (http.client.HTTPException, OSError) as e:  # dropped connection: retry fresh, same model
            last_err = RuntimeError(f"Gemini unreachable: {e}")
            if attempt == attempts - 1:
                raise last_err from e
            continue
        if status == 200:
            candidate = (json.loads(raw).get("candidates") or [{}])[0]
            content = candidate.get("content", {}).get("parts")
            if content is None and attempt < attempts - 1:  # answered without text (filtered/blocked): ask the other model
                model = (model + 1) % len(pool)
                continue
            return "".join(p.get("text", "") for p in content or []).strip()
        last_err = RuntimeError(f"Gemini HTTP {status}: {raw.decode(errors='replace')[:300]}")
        if status == 429 and _mark_exhausted(cur, raw):
            pool.pop(model)  # daily quota gone: drop this model right away and try the next without sleeping
            if not pool:
                raise last_err
            model %= len(pool)
            continue
        if status in (429, 500, 503) and attempt < attempts - 1:  # transient rate limit or overload: switch model
            model = (model + 1) % len(pool)
            if model == 0:  # every model refused: back off before going round again
                time.sleep(5 * (attempt + 1))
            continue
        raise last_err
    raise last_err or RuntimeError("No Gemini models configured")


_hedge = ThreadPoolExecutor(8)
HEDGE_AFTER = 1.2  # s; the lite models answer in ~0.8 s or, at random, ~7-15 s (Google queueing)


def hedged(parts, models, json_mode=False, start=1):
    """gemini() with latency hedging: start `start` requests (1 saves daily quota); every HEDGE_AFTER without an
    answer, start one more on the next model, until each model is racing; first good reply wins."""
    ordered = _active_models(models)
    backups = [ordered[i:] + ordered[:i] for i in range(1, len(ordered))] or [ordered]
    pending = {_hedge.submit(gemini, parts, ordered, json_mode)}
    while backups and len(pending) < start:
        pending.add(_hedge.submit(gemini, parts, backups.pop(0), json_mode))
    error = None
    while pending:
        done, pending = wait(pending, HEDGE_AFTER if backups else None, return_when=FIRST_COMPLETED)
        if not done and backups:  # still slow: a try on the next model usually lands in the fast lane
            pending.add(_hedge.submit(gemini, parts, backups.pop(0), json_mode))
            continue
        for f in done:
            if f.exception() is None:
                return f.result()
            error = f.exception()
    raise error


def streamed(parts, models, on_text):
    """The answer as Gemini writes it: on_text(text so far) on every piece, so the card can type it in.
    Raced like hedged(): one stream, another on the next model every HEDGE_AFTER without a first word; the first to
    speak wins. Any trouble before the end falls back to hedged() (one whole reply), so an answer still comes."""
    body = json.dumps({"contents": [{"parts": parts}]})
    ordered, events, conns = list(_active_models(models)), queue.Queue(), []

    def run(i, model):
        try:
            conn = _checkout()
            conns.append(conn)
            conn.sock.settimeout(10)
            conn.request("POST", f"/v1beta/models/{model}:streamGenerateContent?alt=sse", body,
                         {"Content-Type": "application/json", "x-goog-api-key": API_KEY})
            r = conn.getresponse()
            if r.status != 200:
                return events.put((i, "error", f"HTTP {r.status}"))
            if conn.sock:
                conn.sock.settimeout(30)
            for line in r:  # server-sent events: "data: {json}" lines
                if line.startswith(b"data:"):
                    chunk = json.loads(line[5:])
                    piece = "".join(p.get("text", "") for c in chunk.get("candidates", [])[:1]
                                    for p in c.get("content", {}).get("parts", []))
                    if piece:
                        events.put((i, "text", piece))
            events.put((i, "done", None))
        except Exception as e:  # dropped, timed out, or closed because another stream won
            events.put((i, "error", str(e)))

    started, failed, winner, text = 0, 0, None, ""

    def start():
        nonlocal started
        threading.Thread(target=run, args=(started, ordered[started % len(ordered)]), daemon=True).start()
        started += 1

    for _ in range(min(2, len(ordered))):  # 2 racing from the start, as for the routing call
        start()
    try:
        while True:
            try:
                i, kind, value = events.get(timeout=HEDGE_AFTER if winner is None and started < len(ordered) else 30)
            except queue.Empty:
                if winner is None and started < len(ordered):  # no first word yet: race the next model
                    start()
                    continue
                raise TimeoutError("answer stream stalled")
            if winner is None and kind == "text":
                winner = i
            if winner is not None and i != winner:
                continue  # a slower stream: ignored
            if kind == "text":
                text += value
                on_text(text)
            elif kind == "done" and winner is not None:  # a stream that ends without a word counts as failed
                return text.strip()
            else:
                failed += 1
                if winner is not None or failed >= len(ordered):
                    raise RuntimeError(value)
                if started < len(ordered):
                    start()
    except Exception as e:
        print("answer stream failed, asking for the whole reply:", e)
        return hedged(parts, models)
    finally:
        for conn in conns:  # stop the losing streams
            try:
                conn.close()
            except Exception:
                pass


def wav_bytes(audio):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(RATE)
        w.writeframes((np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes())
    return buf.getvalue()


def voiced_seconds(audio):
    n = len(audio) // VAD_FRAME
    if n == 0:
        return 0.0
    rms = np.sqrt(np.mean(audio[:n * VAD_FRAME].reshape(n, VAD_FRAME) ** 2, axis=1))
    threshold = max(VAD_MIN_RMS, 3 * float(np.percentile(rms, 20)))  # also rises above a noisy room's floor
    smooth = np.convolve(rms, np.ones(VAD_SMOOTH) / VAD_SMOOTH, mode="same")  # clicks are too short to survive
    return np.count_nonzero(smooth > threshold) * VAD_FRAME / RATE


def is_silent(audio):
    if len(audio) < RATE * MIN_SECONDS or float(np.abs(audio).max()) < MIN_PEAK:
        return True
    return voiced_seconds(audio) < MIN_VOICED


# fillers that are never real words; the model leaves some in, so strip them after it ("like" stays: often real)
FILLERS = re.compile(r"(?<!\w)(?:u+h+m*|u+m+|e+r+m*|a+h+|h+m+)(?!\w),?\s*", re.IGNORECASE)
NON_ENGLISH = re.compile(r"[^\x00-ɏ -⁯₠-⃏]")  # any script beyond Latin letters/punctuation
# the model sometimes loops ("get that beats mix get that beats mix"): keep one copy of a back-to-back phrase
REPEATS = re.compile(r"\b(\w+(?:\W+\w+){1,7}?)(?:\W+\1\b)+", re.IGNORECASE)
# the user's own names, fixed in code (a name list in the prompt leaked into unclear audio): sound-alikes -> right
# spelling, in order, from config.json's name_fixes ([[regex, replacement], ...])
NAME_FIXES = [(re.compile(p, re.IGNORECASE), r) for p, r in CFG["name_fixes"]]


TIMESTAMPS = re.compile(r"\s*\b0?0:[0-5]\d(?::[0-5]\d)?\b")  # Gemini's audio timestamps for near-silence; 3:30 stays


def clean_fillers(text, continuing=False):
    if NON_ENGLISH.search(text):  # English only: another script means it misheard noise as something else
        return ""
    text = TIMESTAMPS.sub("", text)
    text = REPEATS.sub(r"\1", text)
    for pattern, name in NAME_FIXES:
        text = pattern.sub(name, text)
    lead = re.match(r"^\s*,\s*", text) if continuing else None  # keep a joining comma on a continuation
    text = FILLERS.sub("", text)
    text = re.sub(r"\s+([,.!?])", r"\1", re.sub(r",\s*([,.!?])", r"\1", text))  # tidy leftover commas
    text = re.sub(r"^[,\s]+", "", text)
    if continuing:
        return (lead.group().strip() + " " if lead and text else "") + text
    return text[:1].upper() + text[1:] if text else text


def join_edit(prev, new, continues):
    """How to type `new` after `prev` (which was pasted with a trailing space): (backspaces, text to paste)."""
    if not continues or not prev:
        return 0, new + " "
    back = 1 + (prev[-1] in ".!?؟")  # drop our trailing space, plus the sentence end it no longer has
    return back, (new if new[:1] in ",،" else " " + new) + " "


WORDS_FILE = os.path.join(config.DATA, "words.txt")


def with_words(prompt):
    """Add the user's own names and terms (words.txt, one per line) so they are spelled right."""
    try:
        with open(WORDS_FILE, encoding="utf-8") as f:
            words = [w.strip() for w in f if w.strip() and not w.lstrip().startswith("#")]
    except FileNotFoundError:
        words = []
    # worded as spelling-only: told "spell these when you hear them", unclear audio came back as just these names
    return prompt + (" Vocabulary hint, for spelling only: " + ", ".join(words)
                     + ". Use one of these only if the speaker clearly says it; never write them otherwise."
                     if words else "")


def _audio_part(audio):  # goes before the prompt: Google's advice, and far fewer misheard words in tests
    peak = float(np.abs(audio).max()) if len(audio) else 0.0
    if 0 < peak < 0.9:  # a quiet mic hurts recognition: bring speech up to full level (gain capped at 50x)
        audio = audio * min(0.9 / peak, 50.0)
    return {"inline_data": {"mime_type": "audio/wav", "data": base64.b64encode(wav_bytes(audio)).decode()}}


def transcribe(audio):
    if is_silent(audio):
        return ""
    return clean_fillers(gemini([_audio_part(audio), {"text": with_words(TRANSCRIBE_PROMPT)}], AUDIO_MODELS))


ASK_MODELS = ("gemini-3.5-flash-lite", "gemini-flash-lite-latest", "gemini-3.1-flash-lite")  # distinct quota buckets, fastest first (3.1 often takes 12-17 s); raced only if slow
ROUTE_PROMPT = (
    "Today is {today}. In this recording the user asks a question out loud. Reply with JSON only: "
    '{{"q": the question as you heard it, cleaned up ("" if no question was asked), '
    '"topics": a list from ["f1", "pl", "laliga", "bundesliga", "seriea", "ligue1", "syria", "weather", "prayer", '
    '"news", "web", "song", "quran", "nextgame", "livescores", "aljazeera", "video"], "search": a short, specific web search query for news/web topics with the likely year '
    '(e.g. "2026 UEFA Champions League final" for the latest winner), else "", '
    '"place": the city if the user named one for weather or prayer times, else "", '
    '"only_table": true if the user just asks for league or F1 standings/tables and nothing else, else false, '
    '"image": the exact English Wikipedia article title of the main person, team, place, thing or event asked about, '
    'correctly spelled even if the user mispronounced it; when the answer is a person (who holds an office, who won, '
    'who scored, who founded...), that person\'s article (e.g. "Vladimir Putin" for "President of Russia"), and '
    'always one for a question about a person ("" only if the question has no clear subject to picture), '
    '"sources": 2 English Wikipedia article titles or short web search queries to fact-check the answer, on '
    'different topics}}. '
    "Use the league and F1 topics for standings, tables, positions and points (all five big leagues = pl, laliga, "
    "bundesliga, seriea, ligue1). Use news for news. Use web for ANYTHING that can change over time: winners, "
    "results, scores, transfers, who currently holds a title or office, prices, releases, records, events, a "
    "person's latest status. Use [] only for timeless things (science, older history, definitions, how-to, maths, "
    "religion). If the recording is a song playing, or the user sings, hums or recites song lyrics (with or "
    "without asking what song it is), recognise the song: topics [\"song\"], search \"<artist> <song title>\", "
    "q \"What song is this?\". If the user recites the Quran or quotes an ayah (in Arabic or translation), or asks "
    "which surah or ayah something is from, find the ayah: topics [\"quran\"], search \"<surah number>:<ayah number>\" "
    "(e.g. \"2:255\"), \"heard\": the Arabic words recited or quoted, in Arabic script, q \"Which surah is this "
    "from?\". If the user names a surah, or asks to play or listen to one (e.g. \"play Surah Yusuf\"): topics "
    "[\"quran\"], search \"<surah number>\" only (e.g. \"12\"), q \"Surah <name>\". If the user says Al Jazeera "
    "or asks for Al Jazeera's live news, channel or stream: topics [\"aljazeera\"], q \"Al Jazeera live\". If the user asks for a "
    "video, or to watch or find something on YouTube (a clip, trailer, tutorial, a channel's latest video...): topics "
    "[\"video\"], search \"<what to type into YouTube's search>\", q the request. If the user asks for live scores, today's scores or results, what the score is, or how a match or club is doing "
    "right now or today: topics [\"livescores\"], search \"<the club or competition named, plain English name>\" or \"\" "
    "for all games (e.g. \"live scores\" -> \"\", \"Chelsea score\" -> \"Chelsea\", \"Premier League scores\" -> "
    "\"Premier League\"). If the user asks when a football club plays next, its next game, match or "
    "fixture: topics [\"nextgame\"], search \"<the club's plain English name, nicknames expanded, no FC/CF>\" (Barca, "
    "Barça, FCB -> Barcelona; Bayern -> Bayern Munich; Atleti -> Atletico Madrid; Spurs -> Tottenham; Man U -> "
    "Manchester United; Juve -> Juventus; Inter -> Inter Milan; PSG -> Paris Saint-Germain). Write accented letters "
    "as plain letters (c, not \\u00e7). The user is Muslim: hear Islamic terms (Allah, the Prophet, salah, Jummah...) as themselves. "
    "The user may speak Arabic, or say names the Arabic way: Barshelona or برشلونة = Barcelona, Rial Madrid or "
    "ريال مدريد = Real Madrid, Liverbool = Liverpool, Manshester = Manchester, Atletico or أتلتيكو = Atletico Madrid. "
    "Treat them exactly like the English names. If the user only says a name or topic with no question (e.g. just "
    "\"Barcelona\"), they want the latest about it: q \"<the name>\", with topics as for a question about it "
    "(a football club: its league table). "
    "If topics is [], also add \"answer\": your reply to the question, like a smart, friendly assistant: correct, "
    "clear and short; a markdown table (at most 4 short columns) or '- ' bullets only where they help; no pictures "
    "or source lines; never religious phrases like inshallah unless asked."
)
ANSWER_PROMPT = (
    "Today is {today}. Answer the user's question like a smart, friendly assistant: correct, clear and short. "
    "Start with the direct answer in one sentence, then only the details that matter.\n"
    "LIVE DATA below was fetched seconds ago. It is newer than your training and overrides anything you remember; "
    "never contradict it. If it does not cover the question, answer from memory and say it may be out of date.\n"
    "Formatting: football league tables, top scorers, assists and F1 standings are drawn by the card itself as "
    "frosted tables with tabs, so never write them out: give 1 or 2 sentences of highlights instead (leader and "
    "gap, who is bottom, top scorer, latest race winner). Other lists of numbers as a markdown table with at "
    "most 4 short columns. Prayer times as a "
    "2-column table. Weather: one line for now, then a short table for the next days. News: '- ' bullets, one "
    "line each. Use '## ' headings only to separate several tables. No intro sentence before a table. "
    "Pieces of LIVE DATA are numbered like [3]: right after a fact taken from one, cite its number in square "
    "brackets, e.g. \"PSG won 4-3 on penalties [7].\" Cite only numbers that appear in LIVE DATA; never invent one. "
    "No pictures or source lines (the card adds them). Never add religious phrases like inshallah "
    "or mashallah unless asked.\n\n"
    "Question: {q}\n\nLIVE DATA:\n{data}"
)  # Sources come from live.py's links (real pages), not from the model.


def sup(n):
    """3 -> '³': citation numbers as the card shows them."""
    return str(n).translate(str.maketrans("0123456789", "⁰¹²³⁴⁵⁶⁷⁸⁹"))


def warm_cards():
    """At startup, one table at a time (Wikipedia throttles bursts): load every league's logos and headshots so the
    first standings card opens fast. Only pictures are kept; the tables themselves are fetched fresh on every ask."""
    try:
        live.quran_text()  # the full Quran text, so a recited ayah is matched without a 2 s download
    except Exception as e:
        print("warm failed: quran", e)
    for topic in ("f1", *live.LEAGUES, "syria"):
        try:
            answer.prefetch(live.gather([topic])[2])
        except Exception as e:  # warming is only a speed-up
            print("warm failed:", topic, e)
        time.sleep(3)  # spaced out: a burst of Wikipedia lookups gets refused (429)


_prev_ask = {"q": "", "a": "", "time": 0.0}  # the last question and answer, so a follow-up needn't repeat it
FOLLOW_UP_SECS = 600  # older than 10 min: a new topic


def follow_up_part():
    """The last ask as context for the route call, or None if there is none recent."""
    if not _prev_ask["q"] or time.time() - _prev_ask["time"] > FOLLOW_UP_SECS:
        return None
    return {"text": f"Earlier the user asked: {_prev_ask['q']!r}, and was answered: {_prev_ask['a']!r}. If this "
                    "recording is a follow-up to that (e.g. \"how old is he?\", \"and last year?\", \"what about "
                    "Madrid?\"), write q, search and image for the full standalone question, with the names filled "
                    "in. If it is a new question, ignore the earlier one."}


def ask(audio, stream=False):
    """Alt+Copilot: the spoken question -> (question, answer text with [link: ...] lines, league panels for the card);
    ('', '', []) if none.
    Two quick calls: hear the question and pick the live data it needs, then answer from that data.
    stream: open the card as soon as the question is known and type the answer into it as Gemini writes it."""
    if is_silent(audio):
        return "", "", []
    today = datetime.date.today().strftime("%A %d %B %Y")
    # 2 racing from the start: this call is on the critical path and Gemini's lite lane is fast or very slow, at random
    context = follow_up_part()
    raw = hedged([_audio_part(audio), *[context] * bool(context), {"text": ROUTE_PROMPT.format(today=today)}],
                 ASK_MODELS, json_mode=True, start=2)
    try:
        route = json.loads(raw)
    except json.JSONDecodeError:  # the model sometimes writes a broken \u escape (seen for "Barça"): drop it, retry
        route = json.loads(re.sub(r"\\u(?![0-9a-fA-F]{4})", "", raw))
    q = (route.get("q") or "").strip()
    if not q:
        print("no question heard:", raw[:200])  # to see why an ask came back empty
        return "", "", []
    _prev_ask.update(q=q, a="", time=time.time())  # cards with no written answer still count as the last topic
    if "song" in (route.get("topics") or []) and route.get("search"):  # cover, artist, lyrics, play button: no 2nd call
        return q, live.song(str(route["search"])), []
    ref = re.fullmatch(r"\s*(\d{1,3})(?::(\d{1,3}))?\s*", str(route.get("search") or ""))
    if "quran" in (route.get("topics") or []) and ref and 1 <= int(ref[1]) <= 114:  # a surah, or one ayah: no 2nd call
        return q, live.quran(ref[1] + (f":{ref[2]}" if ref[2] else ""), str(route.get("heard") or "")), []
    if "video" in (route.get("topics") or []) and route.get("search"):  # thumbnail and an open button: no 2nd call
        return q, live.video(str(route["search"])), []
    if "aljazeera" in (route.get("topics") or []):  # the live Arabic audio, one tap away: no 2nd call
        return q, live.aljazeera(), []
    if "livescores" in (route.get("topics") or []):  # today's games, live first, updating on the card: no 2nd call
        return q, f"[livescores: {route.get('search') or ''}]", []
    if "nextgame" in (route.get("topics") or []) and route.get("search"):  # logos, vs, competition, Qatar time only
        return q, live.next_game(str(route["search"])), []
    # no clear subject ("what is my mentality?"): no picture, rather than a random hit for the question
    image, sources = str(route.get("image") or "").strip(), [str(x) for x in (route.get("sources") or [])[:2]]
    answer.prefetch_lookups([("img", image)] * bool(image) + [("src", x) for x in sources])  # load during the answer
    ready = str(route.get("answer") or "").strip() if not route.get("topics") else ""  # timeless: answered in the 1st call
    if stream and route.get("only_table") is not True:
        answer.open_stream(q, image)  # the card opens now, with the question; the answer types in while the data loads
        if ready:
            answer.stream_text(ready)  # show the answer before pictures and citations finish
    data, links, panels = live.gather(route.get("topics") or [], route.get("search") or q, route.get("place") or "")
    answer.prefetch(panels)  # logos and headshots load while Gemini writes the answer
    if route.get("only_table") is True and panels:  # "PL standings": just the tables, no text (and no 2nd call)
        return q, "", panels
    prompt = [{"text": ANSWER_PROMPT.format(today=today, q=q, data=data or "(none needed)")}]
    text = ready or (streamed(prompt, ASK_MODELS, answer.stream_text) if stream else hedged(prompt, ASK_MODELS))
    cited = [k for k in range(1, len(links) + 1) if f"[{k}]" in text or re.search(rf"\[[\d, ]*\b{k}\b[\d, ]*\]", text)]
    extra = ("".join(f"\n[link: {sup(k)}  {links[k - 1][0]} | {links[k - 1][1]}]" for k in cited) if cited  # cited pages
             else "".join(f"\n[source: {x}]" for x in sources) + "".join(f"\n[link: {t} | {u}]" for t, u in links))
    _prev_ask["a"] = text[:600]  # enough to know who "he" or "they" is, small enough to keep the call fast
    body = f"[image: {image}]\n{text}" if image else text  # the picture on top, where the streamed card shows it
    return q, body.rstrip() + extra, panels


NOTES_PROMPT = (
    "Transcribe all English speech in this recording of a meeting, call or class. Speakers may be quiet, "
    "far from the microphone or on a call: transcribe them too. Delete filler words, false starts and repeats. "
    "Add punctuation and start a new paragraph when the speaker or topic changes. No timestamps, no labels. "
    "Only write words you actually hear; never invent. Skip silence, music and noise. "
    "Output only the transcript, or nothing. "
) + ISLAMIC_TERMS
NOTE_MIN_PEAK = 0.003  # below this a 5-min chunk is empty room (it idles at ~0.002); a far-off teacher is above it


def level(audio):
    """Even out a quiet recording: gain from the loud end of the speech (99.9th percentile), so one cough or
    desk knock no longer sets the volume; capped at 50x, with a soft limiter so boosted knocks don't clip."""
    ref = float(np.percentile(np.abs(audio), 99.9)) if len(audio) else 0.0
    return np.tanh(audio * min(0.6 / ref, 50.0)).astype(np.float32) if ref > 0 else audio


def transcribe_note(audio):
    if not len(audio) or float(np.abs(audio).max()) < NOTE_MIN_PEAK:
        return ""
    text = gemini([_audio_part(level(audio)), {"text": NOTES_PROMPT}], AUDIO_MODELS)
    return clean_fillers(NON_ENGLISH.sub("", text))  # drop a stray foreign word, not the whole 5 minutes


def transcribe_after(audio, prev):
    """Transcribe a follow-up dictation; returns (continues_previous, text)."""
    if is_silent(audio):
        return False, ""
    try:
        out = json.loads(gemini([_audio_part(audio), {"text": with_words(CONTINUE_PROMPT.replace("PREV", prev))}],
                                CONTEXT_MODELS, json_mode=True))
        continues = bool(out.get("continues"))
        return continues, clean_fillers(str(out.get("text", "")), continuing=continues)
    except (ValueError, AttributeError):  # model broke the JSON format: fall back to a plain transcript
        return False, transcribe(audio)


def summarize(text):
    out = json.loads(gemini([{"text": SUMMARY_PROMPT + text}], TEXT_MODELS, json_mode=True))
    summary = out.get("summary", "")
    if isinstance(summary, list):
        summary = "\n".join(summary)
    return out.get("title") or "Voice note", summary


# ---------------- audio ----------------

def record(device, stop, out, bubble=False):
    with device.recorder(samplerate=RATE, blocksize=BUFFER) as rec:
        read = mic_reader(rec)
        while not stop.is_set():
            chunk = read()
            out.append(chunk)
            if bubble:  # feeds the bubble's animation
                feed(chunk)


def to_audio(chunks):
    return np.concatenate(list(chunks)).astype(np.float32) if chunks else np.zeros(0, np.float32)


def mix(a, b):
    n = max(len(a), len(b))
    return np.clip(np.pad(a, (0, n - len(a))) + np.pad(b, (0, n - len(b))), -1, 1).astype(np.float32)


# ---------------- dictation ----------------

_last = {"text": "", "time": 0.0, "window": None, "typed": True,  # the previous dictation, for joining
         "undo": None, "erase": False}  # undo = (chars it typed, text its join removed)


def paste(text, backspaces=0):
    _last["ignore_until"] = time.time() + 1.0  # our own injected keys must not count as the user typing
    old = pyperclip.paste()
    pyperclip.copy(text)
    for _ in range(backspaces):
        keyboard.send("backspace")
    keyboard.send("ctrl+v")
    time.sleep(0.3)
    if old:  # pyperclip reads only text; don't overwrite a copied image with ""
        pyperclip.copy(old)


# Mechvibes (keyboard click sounds) stays muted while typing and plays only while a Nabra key is held.
# Mechvibes has no mute hotkey, so this flips its Windows per-app mute, like the Volume Mixer does.
MECH_TAIL = 0.25  # keep sound on briefly after the key is released so the release click plays
_mech_requests = queue.Queue()
MECH_CHECK = 2.0  # seconds between checks that Mechvibes is still muted


def mechvibes_worker():
    import comtypes
    comtypes.CoInitialize()  # COM is per thread
    from pycaw.pycaw import AudioUtilities
    want_muted, requests = True, [True]  # start muted
    while True:
        try:
            request = requests.pop() if requests else _mech_requests.get(timeout=MECH_CHECK)
        except queue.Empty:
            request = None  # periodic re-check: a restarted Mechvibes (or a new audio session) starts unmuted
        if request is True:  # "now" (erasing) mutes at once, without the tail
            time.sleep(MECH_TAIL)
            if not _mech_requests.empty():  # pressed again meanwhile: stay unmuted
                continue
        if request is not None:
            want_muted = bool(request)
        try:  # re-enumerated each time so a restarted Mechvibes is found again
            for s in AudioUtilities.GetAllSessions():
                if s.Process and s.Process.name().lower() == "mechvibes.exe":
                    if bool(s.SimpleAudioVolume.GetMute()) != want_muted:
                        s.SimpleAudioVolume.SetMute(int(want_muted), None)
        except Exception as e:
            print("mechvibes mute failed:", e)


# ---------------- keyboard language switching ----------------
# shortcut: Windows' own Alt+Shift / Win+Space switcher (ctfmon) is stuck on this PC, so Nabra does it;
# it checks first whether Windows already switched, so it stays harmless once ctfmon works again.
ALTS, SHIFTS, WINS, SPACE = {56, 57400}, {42, 54}, {91, 92}, 57
_lang = {"armed": False}


def language_hotkey(event):
    """True when this key event completes Alt+Shift (on release, nothing else pressed) or Win+Space."""
    sc, down, pressed = event.scan_code, event.event_type == "down", keyboard._pressed_events
    if down and sc == SPACE and not WINS.isdisjoint(pressed):
        return True
    if down and ((sc in ALTS and not SHIFTS.isdisjoint(pressed)) or (sc in SHIFTS and not ALTS.isdisjoint(pressed))):
        _lang["armed"] = True
    elif down and sc not in ALTS | SHIFTS:
        _lang["armed"] = False  # Alt+Shift+Tab and friends are not a language switch
    elif not down and sc in ALTS | SHIFTS and _lang["armed"]:
        _lang["armed"] = False
        # Alt + the Copilot key (which sends Shift) looks like Alt+Shift: that was the AI helper, not a switch
        return not _lang.pop("talk", False)
    return False


def alt_down():
    return bool(ctypes.windll.user32.GetAsyncKeyState(0x12) & 0x8000)  # VK_MENU: either Alt, as Windows sees it


def switch_language():
    user32 = ctypes.windll.user32
    user32.GetKeyboardLayout.restype = user32.GetForegroundWindow.restype = ctypes.c_void_p
    hwnd = user32.GetForegroundWindow()
    tid = user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), None)
    before = user32.GetKeyboardLayout(tid)
    time.sleep(0.15)  # give Windows' own switcher its chance first
    if user32.GetKeyboardLayout(tid) != before:
        return
    n = user32.GetKeyboardLayoutList(0, None)
    layouts = (ctypes.c_void_p * n)()
    user32.GetKeyboardLayoutList(n, layouts)
    others = [h for h in layouts if h != before]
    if others:  # WM_INPUTLANGCHANGEREQUEST
        user32.PostMessageW(ctypes.c_void_p(hwnd), 0x50, 0, ctypes.c_void_p(others[0]))


def on_any_key(event):
    """Typing anything, or moving the cursor, breaks the link to the previous dictation."""
    if language_hotkey(event):
        threading.Thread(target=switch_language, daemon=True).start()
    if (event.event_type == "down" and time.time() > _last.get("ignore_until", 0) and not held()
            and event.scan_code not in COPILOT_EXTRAS | {TALK_SCAN, NOTES_SCAN, ASK_SCAN}):
        _last["typed"] = True


def previous_dictation():
    """Text of the last dictation if the next one may continue it, else ''."""
    fresh = time.time() - _last["time"] < CONTEXT_SECONDS
    same_window = ctypes.windll.user32.GetForegroundWindow() == _last["window"]
    return _last["text"] if fresh and same_window and not _last["typed"] else ""


_shortcut_down = set()  # Nabra keys currently held (swallowed, apps never see them)


def held():
    return TALK_SCAN in _shortcut_down or bool(ASK_SCAN) and ASK_SCAN in _shortcut_down


def mask_start():  # sent off-hook
    ctypes.windll.user32.keybd_event(0xE8, 0, 0, 0)
    ctypes.windll.user32.keybd_event(0xE8, 0, 2, 0)  # KEYEVENTF_KEYUP


def shortcut_blocker(on_notes):
    """Blocking key hook that swallows only the two Nabra keys and passes everything else untouched.
    (keyboard.add_hotkey(suppress=True) held back and replayed modifiers, which broke other shortcuts.)"""
    def hook(event):
        sc = event.scan_code
        if sc == ERASE_SCAN and TALK_SCAN in _shortcut_down:
            if event.event_type == "down" and not _last["erase"]:  # first press only: key repeat does nothing
                _last["erase"] = True  # erase now; releasing the Copilot key then transcribes nothing
                threading.Thread(target=erase_last, daemon=True).start()
            return False
        if sc not in (TALK_SCAN, NOTES_SCAN) and not (ASK_SCAN and sc == ASK_SCAN) or sc == NOTES_SCAN and not MODES["notes"]:
            return True
        talk = sc == TALK_SCAN or bool(ASK_SCAN) and sc == ASK_SCAN  # a hold-to-talk key: dictation or the AI helper
        if event.event_type == "down":
            if sc not in _shortcut_down:  # first press, not key repeat
                # Alt (either side) held: AI helper, not dictation. Windows' own key state as well as the
                # library's: the library's alone missed Alt on some presses and dictated instead
                alt = (sc == ASK_SCAN if ASK_SCAN else  # its own key, or Alt + the dictate key
                       sc == TALK_SCAN and (alt_down() or 56 in keyboard._pressed_events))
                if talk and not MODES["ask" if alt else "dictate"]:
                    return True  # that mode is off: a plain key press for other apps
                ask = alt
                _shortcut_down.add(sc)
                if talk:
                    _last["erase"] = False
                    state["ask"] = ask
                    _lang["talk"] = state["ask"]
                    print("copilot key down, ask mode:", state["ask"])
                    _mech_requests.put(False)  # unmute Mechvibes while held
                    # a tap of unassigned key vkE8 stops the Copilot key's Win press opening Start on release;
                    # not ctrl: with Alt held, Ctrl+Alt+Shift+Win is the Office key and opened office.com
                    threading.Thread(target=mask_start, daemon=True).start()
                if sc == NOTES_SCAN:  # opening/closing audio devices must not stall the key hook
                    _mech_requests.put(False)  # key click for the notes key too
                    threading.Thread(target=on_notes, daemon=True).start()
            return False
        if event.event_type == "up" and sc in _shortcut_down:
            _shortcut_down.discard(sc)
            _mech_requests.put(True)  # either Nabra key released: mute again
            return False
        return True
    return hook


def mic_reader(rec):
    """Drain only audio that has already arrived. soundcard busy-polls (with a slow COM call each pass) when asked
    for audio that isn't there yet, which cost ~10% of a core while idle."""
    start, total = time.perf_counter(), 0

    def read():
        nonlocal total
        time.sleep(READ_WAIT)
        parts = []
        while rec._capture_available_frames():  # private soundcard API, pinned version: lets us never wait
            parts.append(rec.record(numframes=None))
        chunk = np.concatenate(parts).mean(axis=1) if parts else np.zeros(0, np.float32)
        # silent devices (system audio with nothing playing) deliver nothing: fill zeros so streams stay in sync
        gap = int((time.perf_counter() - start) * RATE) - total - len(chunk) - SYNC_SLACK
        if gap > 0:
            chunk = np.concatenate([chunk, np.zeros(gap, np.float32)])
        total += len(chunk)
        return chunk
    return read


def listen(rec):
    """Wait for the hotkey while keeping a short pre-roll, then record until it is released."""
    read, pre = mic_reader(rec), collections.deque(maxlen=PRE_ROLL)
    while not held():
        pre.append(read())
        if any(ctypes.windll.user32.GetAsyncKeyState(b) for b in (1, 2)):  # a mouse click may have moved the cursor
            _last["typed"] = True
    state["mode"] = "recording"
    primed = 0
    chunks, held_samples = list(pre), 0
    while held():
        if not state["ask"] and MODES["ask"] and not ASK_SCAN and alt_down():  # Alt pressed a moment after the key still counts
            state["ask"] = _lang["talk"] = True
            print("alt pressed during hold: ask mode")
        # Prepare a socket for each racing request, in parallel with speech.
        while primed < (2 if state["ask"] else 1):
            primed += 1
            _hedge.submit(_prime, primed)
        chunk = read()
        chunks.append(chunk)
        held_samples += len(chunk)
        feed(chunk)
    if held_samples >= RATE * MIN_SECONDS and not _last["erase"]:
        state["mode"] = "working"  # before the audio device is torn down
    return chunks, held_samples


def beep(event):  # "error", "notes_on" or "notes_off", in the sound set chosen in settings
    config.play(CFG["sound"], event)


def erase_last():
    """Nabra+Backspace: remove the last dictation, so a bad one can simply be said again."""
    same_window = ctypes.windll.user32.GetForegroundWindow() == _last["window"]
    if not (_last["undo"] and same_window and not _last["typed"]):  # typed or clicked since: counts would be wrong
        beep("error")
        return
    count, restore = _last["undo"]
    _mech_requests.put("now")  # else Mechvibes clicks for every backspace: a buzz
    for k in ("left windows", "shift"):  # the held Copilot key's Win+Shift would make these Win+Shift+Backspace
        keyboard.release(k)
    time.sleep(0.1)
    _last["ignore_until"] = time.time() + 1.0
    for _ in range(count):
        keyboard.send("backspace")
    if restore:  # it had joined onto the previous sentence: put back the period and space it took
        keyboard.write(restore)
    _last.update(text="", undo=None, typed=True)


def dictate_loop():
    while True:
        # reopened per dictation: no backlog piles up while transcribing, and a newly plugged-in mic is picked up
        with sc.default_microphone().recorder(samplerate=RATE, blocksize=BUFFER) as rec:
            chunks, held_samples = listen(rec)
        try:
            if _last["erase"]:
                pass  # Nabra+Backspace: the key hook erases, nothing to transcribe
            elif state["ask"] and held_samples >= RATE * MIN_SECONDS:
                started = time.time()
                try:
                    question, reply, panels = ask(to_audio(chunks), stream=True)
                except Exception:
                    answer.end_stream()  # a card that opened for the answer must not stay empty
                    raise
                print(f"asked ({time.time() - started:.1f}s):", question, "->", reply[:80].replace("\n", " "))
                if reply or panels:  # standings-only cards have no text, just the tables
                    answer.show(question, reply, panels)
                else:
                    answer.end_stream()
                    beep("error")
            elif held_samples >= RATE * MIN_SECONDS:  # a quick tap does nothing; only a real hold dictates
                audio, prev = to_audio(chunks), previous_dictation()
                continues, text = transcribe_after(audio, prev) if prev else (False, transcribe(audio))
                print("dictated:", text, "(joined to previous)" if continues else "",  # levels help tune the voice check
                      f"[voice {voiced_seconds(audio):.2f}s, peak {float(np.abs(audio).max()):.3f}]")
                if text:
                    backspaces, typed = join_edit(prev, text, continues)
                    paste(typed, backspaces)
                    _last.update(text=text, time=time.time(), typed=False,
                                 undo=(len(typed), (prev + " ")[-backspaces:] if backspaces else ""),
                                 window=ctypes.windll.user32.GetForegroundWindow())
        except Exception as e:
            print("dictation failed:", e)
            beep("error")
        finally:
            state["mode"], state["ask"] = "idle", False


# ---------------- notetaker ----------------

def safe_name(title):
    return re.sub(r'[\\/:*?"<>|#^\[\]\r\n]', "", title).strip()[:80]


def to_mp3(wav):
    """Shrink a note's recording ~5x with ffmpeg; returns the file to embed (the WAV if encoding fails)."""
    mp3 = wav[:-4] + ".mp3"
    try:
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", wav, "-ac", "1", "-b:a", "48k", mp3],
                       check=True, capture_output=True, timeout=600, creationflags=subprocess.CREATE_NO_WINDOW)
        os.remove(wav)
        return mp3
    except Exception as e:
        print("mp3 encoding failed, keeping the WAV:", e)
        return wav


def finish_note(audio, started):
    stamp = started.strftime("%Y-%m-%d %H%M%S")
    os.makedirs(NOTES_DIR, exist_ok=True)
    wav = os.path.join(NOTES_DIR, stamp + ".wav")
    with open(wav, "wb") as f:
        f.write(wav_bytes(audio))  # kept if anything below fails, so a meeting is never lost
    try:
        n = RATE * CHUNK_SECONDS
        text = "\n\n".join(t for t in (transcribe_note(audio[i:i + n]) for i in range(0, len(audio), n)) if t)
    except Exception as e:
        print(f"transcription failed, audio kept at {wav}: {e}")
        return
    if len(text.split()) < MIN_NOTE_WORDS:
        print(f"note too short to keep ({text!r}), nothing saved")
        beep("error")
        os.remove(wav)
        return
    try:
        title, summary = summarize(text)
    except Exception as e:
        print("title/summary failed, saving transcript only:", e)
        title, summary = "Voice note", ""
    name = f"{stamp} {safe_name(title) or 'Voice note'}"
    os.replace(wav, os.path.join(NOTES_DIR, name + ".wav"))  # recording sits beside its note, same name
    wav = to_mp3(os.path.join(NOTES_DIR, name + ".wav"))
    path = os.path.join(NOTES_DIR, name + ".md")
    with open(path, "w", encoding="utf-8") as f:
        f.write(f"---\ndate: {started.isoformat(timespec='minutes')}\ntags: [voice-note]\n---\n"
                f"# {title}\n\n{embed(os.path.basename(wav))}\n\n"
                f"## Summary\n{summary}\n\n## Transcript\n{text}\n")
    print("note saved:", path)
    if CFG["notes_to"] == "notion":
        try:
            to_notion(title, summary, text)
            print("note sent to Notion")
        except Exception as e:  # the local copy above is kept either way
            print("Notion upload failed, note kept in the folder:", e)


def embed(file):  # Obsidian plays ![[file]]; plain Markdown viewers want a link
    return f"![[{file}]]" if CFG["notes_to"] == "obsidian" else f"[Recording](<{file}>)"


def to_notion(title, summary, text):
    """A new page under the chosen Notion page: summary and transcript (the audio stays in the local folder)."""
    def para(t):  # Notion caps a text run at 2000 characters
        return [{"paragraph": {"rich_text": [{"text": {"content": t[i:i + 2000]}}]}} for i in range(0, len(t), 2000)]
    blocks = ([{"heading_2": {"rich_text": [{"text": {"content": "Summary"}}]}}] + para(summary or "-")
              + [{"heading_2": {"rich_text": [{"text": {"content": "Transcript"}}]}}]
              + [b for p in text.split("\n\n") for b in para(p)])

    def call(method, path, body):
        conn = http.client.HTTPSConnection("api.notion.com", timeout=30)
        conn.request(method, path, json.dumps(body), {"Authorization": "Bearer " + CFG["notion_token"],
                     "Notion-Version": "2022-06-28", "Content-Type": "application/json"})
        reply = conn.getresponse()
        data = json.loads(reply.read() or b"{}")
        if reply.status != 200:
            raise RuntimeError(f"Notion {reply.status}: {data.get('message', '')}")
        return data
    page = call("POST", "/v1/pages", {"parent": {"page_id": config.notion_id(CFG["notion_page"])},
                                      "properties": {"title": {"title": [{"text": {"content": title}}]}},
                                      "children": blocks[:100]})  # 100 blocks per request: the rest go after
    for i in range(100, len(blocks), 100):
        call("PATCH", f"/v1/blocks/{page['id']}/children", {"children": blocks[i:i + 100]})


class Notetaker:
    def __init__(self):
        self.stop = None
        self.lock = threading.Lock()  # each toggle runs in its own thread; never start and stop at once

    def toggle(self):
        with self.lock:
            self._toggle()

    def _toggle(self):
        if self.stop is None:
            self.stop, self.mic, self.sys = threading.Event(), [], []
            self.started = datetime.datetime.now()
            speaker = sc.get_microphone(str(sc.default_speaker().name), include_loopback=True)
            self.threads = [threading.Thread(target=record, args=(dev, self.stop, buf, bubble), daemon=True)
                            for dev, buf, bubble in ((sc.default_microphone(), self.mic, True),
                                                     (speaker, self.sys, False))]
            for t in self.threads:
                t.start()
            state["notes"] = True
            beep("notes_on")
            print("notetaker ON (mic + system audio)")
        else:
            self.stop.set()
            for t in self.threads:
                t.join()
            self.stop = None
            state["notes"] = False
            beep("notes_off")
            print("notetaker OFF, transcribing...")
            audio = mix(to_audio(self.mic), to_audio(self.sys))
            threading.Thread(target=finish_note, args=(audio, self.started)).start()


def main():
    if sys.stdout is None:  # started with pythonw (no console): keep a log so failures are visible
        sys.stdout = sys.stderr = open(os.path.join(config.DATA, "nabra.log"),
                                       "a", encoding="utf-8", buffering=1)
    ctypes.windll.kernel32.CreateMutexW(None, False, "NabraSingleInstance")
    if ctypes.windll.kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS: a second copy would paste twice
        # opened again (taskbar, Start, desktop): Nabra has no window of its own, so show its settings instead
        subprocess.Popen(config.launch("settings"))
        sys.exit("Nabra is already running: opened the settings window.")
    if not API_KEY:  # first run: the settings window asks for the key, then starts Nabra again
        subprocess.Popen(config.launch("settings"))
        sys.exit("No Gemini API key yet: opened the settings window.")
    keyboard.hook(shortcut_blocker(Notetaker().toggle), suppress=True)
    keyboard.hook(on_any_key)
    print(f"{datetime.datetime.now():%Y-%m-%d %H:%M} ready. Hold {CFG['dictate_name']} to dictate, "
          f"{CFG['notes_name']} to toggle notes -> {NOTES_DIR}")
    threading.Thread(target=dictate_loop, daemon=True).start()
    threading.Thread(target=mechvibes_worker, daemon=True).start()
    threading.Thread(target=warm_cards, daemon=True).start()
    Pill().run()  # the bubble's message loop must own the main thread


if __name__ == "__main__":
    main()
