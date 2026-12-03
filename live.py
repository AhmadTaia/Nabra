"""Live data for the AI helper, fetched the moment a question is asked so answers are current.

All sources are free and need no key (Gemini's own Google Search grounding returns 429 on this free API key).
Each fetcher returns (text for the model, [(title, url) links the user can open to check it]).
"""
import datetime, html as html_lib, json, re, threading, unicodedata, urllib.parse, urllib.request, xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor

import config

LEAGUES = {"pl": ("eng.1", "Premier League"), "laliga": ("esp.1", "La Liga"), "bundesliga": ("ger.1", "Bundesliga"),
           "seriea": ("ita.1", "Serie A"), "ligue1": ("fra.1", "Ligue 1")}
WMO = ("0 clear, 1-3 partly cloudy to overcast, 45/48 fog, 51-57 drizzle, 61-67 rain, 71-77 snow, 80-82 showers, "
       "85-86 snow showers, 95-99 thunderstorm")


def _get(url):
    # descriptive agent: Wikipedia throttles anonymous-looking clients with 429
    agent = "Nabra/1.2 (https://github.com/AhmadTaia/Nabra; personal desktop voice assistant, low volume)"
    # no-cache: ask CDNs for the current table, not a copy from before the last game
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": agent, "Cache-Control": "no-cache"}),
                                  timeout=6).read()


def _json(url):
    return json.loads(_get(url))


def _row(rank, name, main, cols=(), logo="", sub="", face=""):
    """One line of a card panel: rank, logo url, name, small subtitle, (label, value) columns, the bold main value,
    and for players/drivers a headshot url (the logo then shows as a small team badge on it)."""
    return {"rank": str(rank), "logo": logo, "name": name, "sub": sub, "cols": list(cols), "main": main, "face": face}


def football(key):
    """Text for the model plus a panel for the card: the table and the top scorers / assists, with team logos."""
    code, name = LEAGUES[key]
    with ThreadPoolExecutor(2) as pool:
        table, stats = pool.map(_json, (f"https://site.api.espn.com/apis/v2/sports/soccer/{code}/standings",
                                        f"https://site.api.espn.com/apis/site/v2/sports/soccer/{code}/statistics"))
    league, rows = table["children"][0], []
    for e in league["standings"]["entries"]:
        s = {x["name"]: x.get("displayValue", "") for x in e["stats"]}
        logo = (e["team"].get("logos") or [{}])[0].get("href", "")
        rows.append((int(s.get("rank") or 99), _row(s.get("rank"), e["team"]["displayName"], ("Pts", s.get("points")),
                     [("P", s.get("gamesPlayed")), ("GD", s.get("pointDifferential"))], logo)))
    views = {"Table": [r for _, r in sorted(rows, key=lambda x: x[0])]}
    for cat, label, short in (("goalsLeaders", "Top scorers", "G"), ("assistsLeaders", "Assists", "A")):
        leaders = next((c["leaders"] for c in stats.get("stats", []) if c.get("name") == cat), [])[:15]
        views[label] = [_row(i + 1, l["athlete"]["displayName"], (short, str(int(l["value"]))),
                             [("M", (re.findall(r"Matches: (\d+)", l.get("displayValue", "")) or [""])[0])],
                             ((l["athlete"].get("team") or {}).get("logos") or [{}])[0].get("href", ""),
                             (l["athlete"].get("team") or {}).get("displayName", ""))
                        for i, l in enumerate(leaders)]
    players = {r["name"] for v in ("Top scorers", "Assists") for r in views[v]}
    # ESPN has no soccer headshots: Wikipedia, asking "Name" and "Name (footballer)" at once (a plain name can be a
    # disambiguation page); the plain article wins when both have a picture
    with ThreadPoolExecutor(2) as pool:
        plain, alt = pool.map(lambda suffix: wiki_thumbs([p + suffix for p in players], 96), ("", " (footballer)"))
    faces = {p: plain.get(p) or alt.get(p + " (footballer)", "") for p in players}
    for v in ("Top scorers", "Assists"):
        for r in views[v]:
            r["face"] = faces.get(r["name"], "")
    def lines(view):
        return "\n".join(f"{r['rank']}. {r['name']}{' (' + r['sub'] + ')' if r['sub'] else ''}: "
                         + ", ".join(f"{k} {v}" for k, v in r["cols"] + [r["main"]]) for r in views[view])
    text = (f"{name} table ({league.get('name', '')}), live from ESPN:\n{lines('Table')}\n"
            f"{name} top scorers:\n{lines('Top scorers')}\n{name} assists:\n{lines('Assists')}")
    panel = {"title": name, "short": {"pl": "PL", "laliga": "La Liga", "seriea": "Serie A"}.get(key, name), "views": views}
    return text, [(f"{name} table · ESPN", f"https://www.espn.com/soccer/standings/_/league/{code}")], panel


_thumbs = {}  # (title, size) -> url: a crest or headshot rarely changes, so ask Wikipedia once per run


def wiki_thumbs(titles, size=64):
    """{article title: thumbnail url} for up to 50 titles in one Wikipedia call (crests, headshots), remembered.
    pilicense=any because crests are non-free images."""
    wanted = list(titles)
    titles = [t for t in wanted if (t, size) not in _thumbs]
    if not titles:
        return {t: _thumbs[t, size] for t in wanted}
    try:
        q = _json("https://en.wikipedia.org/w/api.php?" + urllib.parse.urlencode(
            {"action": "query", "titles": "|".join(titles), "prop": "pageimages", "piprop": "thumbnail",
             "pithumbsize": size, "pilicense": "any", "redirects": 1, "format": "json", "formatversion": 2}))["query"]
    except Exception as e:  # no pictures is fine, the table still shows
        print("wiki thumbs failed:", e)
        return {}
    thumbs = {p["title"]: p["thumbnail"]["source"] for p in q["pages"] if "thumbnail" in p}
    moved = {r["from"]: r["to"] for r in q.get("redirects", []) + q.get("normalized", [])}
    _thumbs.update({(t, size): thumbs.get(moved.get(t, t), "") for t in titles})  # only after a good reply
    return {t: _thumbs[t, size] for t in wanted}


def syria():
    """ESPN has no Syrian league: use the current season's Wikipedia page (its table has a Pts column)."""
    found = _json("https://en.wikipedia.org/w/api.php?" + urllib.parse.urlencode(
        {"action": "query", "list": "search", "srsearch": "Syrian Premier League season", "srlimit": 10, "format": "json"}))
    title = max(s["title"] for s in found["query"]["search"] if re.match(r"\d{4}\W\d\d Syrian Premier League$", s["title"]))
    html = _json("https://en.wikipedia.org/w/api.php?" + urllib.parse.urlencode(
        {"action": "parse", "page": title, "prop": "text", "format": "json", "formatversion": 2}))["parse"]["text"]
    table = next(t for t in re.findall(r'<table class="wikitable.*?</table>', html, re.S) if ">Pts" in t)
    rows = [html_lib.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>|\[\w+\]", " ", r))).strip()
            for r in re.findall(r"<tr.*?</tr>", table, re.S)]
    url = "https://en.wikipedia.org/wiki/" + urllib.parse.quote(title.replace(" ", "_"))
    # "1 Al-Karamah 7 5 2 0 15 1 +14 17 Qualification..." -> pos, team, played, W D L GF GA, GD, points
    cells = [re.match(r"(\d+) (\D+?) (\d+) \d+ \d+ \d+ \d+ \d+ ([+\-−]?\d+) (\d+)\b", r) for r in rows]
    clubs = [urllib.parse.unquote(m[1]).replace("_", " ") if m else ""  # each row links its club's article
             for m in (re.search(r'<a href="/wiki/([^"#]+)"', r) for r in re.findall(r"<tr.*?</tr>", table, re.S))]
    logos = wiki_thumbs([c for c in clubs if c])
    panel = {"title": "Syrian Premier League", "short": "Syria", "views": {"Table": [
        _row(m[1], m[2], ("Pts", m[5]), [("P", m[3]), ("GD", m[4].replace("−", "-"))], logos.get(club, ""))
        for m, club in zip(cells, clubs) if m]}}
    return f"{title} table, from Wikipedia (header row first):\n" + "\n".join(rows), [(f"{title} · Wikipedia", url)], panel


F1_SLUG = {"red_bull": "redbullracing", "rb": "racingbulls"}
F1_DARK = {"mercedes", "audi", "astonmartin", "cadillac"}  # their colour logo is black/grey: use the white one


def f1_logo(team):
    """formula1.com's transparent team logo; shortcut: 2026 set, change the year when the teams change."""
    slug = F1_SLUG.get(team["constructorId"], team["constructorId"].replace("_", ""))
    return ("https://media.formula1.com/image/upload/c_fit,h_64/q_auto/v1740000000/common/f1/2026/"
            f"{slug}/2026{slug}logo{'white' if slug in F1_DARK else ''}.webp")


def f1():
    base = "https://api.jolpi.ca/ergast/f1/current/"
    with ThreadPoolExecutor(3) as pool:
        drivers, teams, last = pool.map(_json, (base + "driverStandings.json", base + "constructorStandings.json",
                                                base + "last/results.json"))
    d = drivers["MRData"]["StandingsTable"]["StandingsLists"][0]
    t = teams["MRData"]["StandingsTable"]["StandingsLists"][0]
    race = last["MRData"]["RaceTable"]["Races"][0]
    lines = [f"F1 {d['season']} standings after round {d['round']}, live from the Jolpica F1 API.", "Drivers:"]
    lines += [f"{s['position']}. {s['Driver']['givenName']} {s['Driver']['familyName']} ({s['Constructors'][0]['name']}): "
              f"{s['points']} pts, {s['wins']} wins" for s in d["DriverStandings"]]
    lines += ["Constructors:"] + [f"{s['position']}. {s['Constructor']['name']}: {s['points']} pts" for s in t["ConstructorStandings"]]
    lines += [f"Latest race: {race['raceName']} ({race['date']}), podium: " +
              ", ".join(f"{r['position']}. {r['Driver']['givenName']} {r['Driver']['familyName']}" for r in race["Results"][:3])]
    faces = wiki_thumbs({urllib.parse.unquote(s["Driver"]["url"].rsplit("/", 1)[1]).replace("_", " ") for s in d["DriverStandings"]}, 96)
    face = lambda s: faces.get(urllib.parse.unquote(s["Driver"]["url"].rsplit("/", 1)[1]).replace("_", " "), "")
    panel = {"title": f"F1 {d['season']} · after round {d['round']}", "short": "F1", "views": {
        "Drivers": [_row(s["position"], f"{s['Driver']['givenName']} {s['Driver']['familyName']}", ("Pts", s["points"]),
                         [("Wins", s["wins"])], f1_logo(s["Constructors"][0]), s["Constructors"][0]["name"], face(s))
                    for s in d["DriverStandings"]],
        "Constructors": [_row(s["position"], s["Constructor"]["name"], ("Pts", s["points"]), [("Wins", s["wins"])],
                             f1_logo(s["Constructor"])) for s in t["ConstructorStandings"]]}}
    return "\n".join(lines), [("F1 standings · formula1.com", "https://www.formula1.com/en/results/latest/drivers")], panel


def locate(place):
    """(lat, lon, name) of the named place, or of this PC (from its IP) when none is named."""
    if place:
        r = _json("https://geocoding-api.open-meteo.com/v1/search?" + urllib.parse.urlencode({"name": place, "count": 1}))["results"][0]
        return r["latitude"], r["longitude"], f"{r['name']}, {r.get('country', '')}"
    ip = _json("https://ipinfo.io/json")
    lat, lon = ip["loc"].split(",")
    return float(lat), float(lon), f"{ip.get('city', '')}, {ip.get('country', '')}"


def weather(place):
    lat, lon, name = locate(place)
    w = _json("https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode({
        "latitude": lat, "longitude": lon, "timezone": "auto", "forecast_days": 4,
        "current": "temperature_2m,apparent_temperature,relative_humidity_2m,wind_speed_10m,weather_code",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max"}))
    text = (f"Weather for {name}, live from Open-Meteo (°C, km/h; weather codes: {WMO}).\n"
            f"Now: {json.dumps(w['current'])}\nNext days: {json.dumps(w['daily'])}")
    return text, [(f"Weather in {name} · Open-Meteo", f"https://open-meteo.com/en/docs#latitude={lat}&longitude={lon}")]


def prayer(place):
    lat, lon, name = locate(place)
    d = _json(f"https://api.aladhan.com/v1/timings?latitude={lat}&longitude={lon}")["data"]
    times = ", ".join(f"{k} {d['timings'][k]}" for k in ("Fajr", "Sunrise", "Dhuhr", "Asr", "Maghrib", "Isha"))
    hijri = d["date"]["hijri"]
    text = (f"Prayer times today for {name} ({d['date']['readable']}, {hijri['day']} {hijri['month']['en']} {hijri['year']} AH), "
            f"method: {d['meta']['method']['name']}, live from Aladhan: {times}")
    return text, [(f"Prayer times for {name} · Aladhan", "https://aladhan.com/prayer-times-api")]


QATAR = datetime.timezone(datetime.timedelta(hours=3), "Qatar")  # UTC+3 all year (no daylight saving)


def next_game(team):
    """'Barcelona' -> card text: one [match: club | logo | opponent | logo | competition | date | time] line for the
    club's next game in any competition (ESPN), the asked-for club first, kick-off in Qatar time."""
    # "FC Barcelona" finds the reserve side first and "FCB" nothing: search the bare name first, then as said, and
    # take the best-ranked soccer club that actually has a game coming up
    bare = re.sub(r"^(?:fc|cf|afc|sc|ac|as|ss|ssc|rc|cd|sl|sv|vfb|vfl)\s+|\s+(?:fc|cf|afc|sc)$", "", team.strip(), flags=re.I)
    seen, game = set(), None
    for name in dict.fromkeys((bare, team)):
        found = _json("https://site.web.api.espn.com/apis/search/v2?" + urllib.parse.urlencode(
            {"query": name, "limit": 5, "type": "team"}))
        for club in (c for r in found.get("results", []) for c in r.get("contents", [])
                     if c.get("sport") == "soccer" and "~t:" in c.get("uid", "")):
            cid = club["uid"].rsplit("~t:", 1)[1]
            if cid in seen:
                continue
            seen.add(cid)
            events = _json(f"https://site.api.espn.com/apis/site/v2/sports/soccer/all/teams/{cid}/schedule?fixture=true")["events"]
            game = next((e for e in events if e["competitions"][0]["status"]["type"]["state"] != "post"), None)
            if game:
                break
        if game:
            break
    if not game:
        raise LookupError(f"no upcoming game found for {team!r} on ESPN")
    sides = sorted(game["competitions"][0]["competitors"], key=lambda c: c["team"].get("id") != cid)  # asked club first
    logo = lambda c: (c["team"].get("logos") or [{}])[0].get("href") or c["team"].get("logo") or "https://"
    kick = datetime.datetime.fromisoformat(game["date"].replace("Z", "+00:00")).astimezone(QATAR)
    days = (kick.date() - datetime.datetime.now(QATAR).date()).days
    day = {0: "Today", 1: "Tomorrow"}.get(days, f"{kick:%A}") + f", {kick.day} {kick:%B %Y}"
    if game["competitions"][0]["status"]["type"]["state"] == "in":
        day = "Live now"
    clean = lambda s: str(s).replace("|", "/")
    return "[match: " + " | ".join(clean(x) for x in (
        sides[0]["team"]["displayName"], logo(sides[0]), sides[1]["team"]["displayName"], logo(sides[1]),
        (game.get("league") or {}).get("name", ""), day, kick.strftime("%I:%M %p").lstrip("0") + " Qatar time")) + "]"


BIG_COMPS = ("champions league", "premier league", "laliga", "la liga", "serie a", "bundesliga", "ligue 1",
             "europa league", "conference league", "saudi", "qatar", "copa del rey", "fa cup", "coppa", "dfb", "coupe")


def scores(query=""):
    """Today's football from ESPN's scoreboard (every competition it covers), live games first: a list of
    {home, away, home_logo, away_logo, score: (h, a) or None, status, state, comp, stats}. query: a club or competition
    to show only its games ("" = all); if nothing matches, all games are returned with matched=False."""
    events = _json("https://site.api.espn.com/apis/site/v2/sports/soccer/all/scoreboard")["events"]
    plain = lambda t: unicodedata.normalize("NFKD", str(t)).encode("ascii", "ignore").decode().lower()
    out = []
    for e in events:
        c = e["competitions"][0]
        sides = sorted(c["competitors"], key=lambda x: x.get("homeAway") != "home")
        state = c["status"]["type"]["state"]  # pre, in, post
        kick = datetime.datetime.fromisoformat(e["date"].replace("Z", "+00:00")).astimezone(QATAR)
        status = (c["status"]["type"].get("shortDetail") or "" if state == "in" else
                  "FT" if state == "post" else kick.strftime("%I:%M %p").lstrip("0"))
        stat = lambda side, name: next((s.get("displayValue") for s in side.get("statistics", []) if s["name"] == name), None)
        stats = ""
        if state != "pre":
            poss = [stat(x, "possessionPct") for x in sides]
            shots = [(stat(x, "totalShots"), stat(x, "shotsOnTarget")) for x in sides]
            bits = []
            if all(poss) and sum(map(float, poss)) > 0:  # small leagues report zeros: no stats rather than 0% – 0%
                bits.append(f"Possession {float(poss[0]):.0f}% – {float(poss[1]):.0f}%")
            if all(a for a, _ in shots) and any(float(a) for a, _ in shots):
                bits.append("Shots " + " – ".join(f"{a} ({b or 0})" for a, b in shots))
            stats = "   ·   ".join(bits)
        out.append({"home": sides[0]["team"]["displayName"], "away": sides[1]["team"]["displayName"],
                    "home_logo": sides[0]["team"].get("logo") or "", "away_logo": sides[1]["team"].get("logo") or "",
                    "score": (sides[0].get("score", "0"), sides[1].get("score", "0")) if state != "pre" else None,
                    "status": status, "state": state, "comp": c.get("altGameNote") or "", "kick": kick, "stats": stats,
                    "names": plain(" ".join(filter(None, [c.get("altGameNote")] + [x["team"].get(k) for x in sides
                                   for k in ("displayName", "shortDisplayName", "name", "abbreviation")])))})
    big = lambda comp: next((i for i, k in enumerate(BIG_COMPS) if k in comp.lower()), len(BIG_COMPS))
    out.sort(key=lambda m: ({"in": 0, "pre": 1, "post": 2}[m["state"]], big(m["comp"]), m["comp"], m["kick"]))
    want = [w for w in re.findall(r"[a-z0-9]+", plain(query)) if w not in ("fc", "cf", "live", "score", "scores", "the")]
    picked = [m for m in out if all(w in m["names"] for w in want)] if want else out
    return picked or out, bool(picked) or not want


def aljazeera():
    """Card text for Al Jazeera Arabic's live audio: its logo and a button to aljazeera.net's live audio page."""
    logo = "https://www.aljazeera.net/apple-touch-icon.png"  # the plain gold emblem, square, no wordmark
    return (f"[song: Al Jazeera Live | Live news in Arabic · Al Jazeera Arabic | {logo} | "
            "https://www.aljazeera.net/audio/live]")


def youtube_music(query):
    """YouTube Music link that plays the top YouTube result for query (opens in the browser, signed in), else a
    YouTube Music search. shortcut: reads YouTube's results page, falls back to the search if that page changes."""
    try:
        html = _get("https://www.youtube.com/results?" + urllib.parse.urlencode({"search_query": query}))
        found = re.search(rb'"videoId":"([\w-]{11})"', html)
        if found:
            return f"https://music.youtube.com/watch?v={found[1].decode()}"
    except Exception as e:
        print("youtube lookup failed:", e)
    return "https://music.youtube.com/search?" + urllib.parse.urlencode({"q": query})


_quran, _quran_lock = [], threading.Lock()  # [(surah, ayah, words, word pairs)] for all 6236 ayat, loaded once


def _plain(text):
    """Arabic reduced for matching: no harakat or tatweel, one form of alef, ya and ta marbuta."""
    text = re.sub(r"[ً-ٰٟۖ-ۭـ]", "", text)
    return text.translate(str.maketrans("أإآٱىة", "اااايه")).split()


def quran_text():
    """Every ayah, as plain words, from alquran.cloud (1.4 MB, ~2 s; warmed at startup)."""
    with _quran_lock:
        if not _quran:
            for s in _json("https://api.alquran.cloud/v1/quran/quran-simple-clean")["data"]["surahs"]:
                for a in s["ayahs"]:
                    words = _plain(a["text"])
                    _quran.append((s["number"], a["numberInSurah"], set(words), set(zip(words, words[1:]))))
    return _quran


def find_ayah(heard, hint=None):
    """The ayah whose words best match what was recited, as (surah, ayah), or None when nothing matches well.
    Word pairs count most (they pin the place); hint (Gemini's guess) only breaks ties."""
    words = _plain(heard)
    pairs = set(zip(words, words[1:]))
    if len(words) < 2:
        return None
    score = lambda q: (2 * len(pairs & q[3]) + len(set(words) & q[2]), (q[0], q[1]) == hint)
    best = max(quran_text(), key=score)
    return (best[0], best[1]) if len(pairs & best[3]) >= min(2, len(pairs)) else None


def quran(ref, heard=""):
    """'12' (a whole surah) or '2:255' (an ayah) -> card text: a [song: ...] header with a play button for Sheikh
    Maher Al-Muaiqly's recitation, then the surah from the asked ayah (or the first) to its end as one flowing
    Arabic text, like a mushaf page, each ayah closed by its small end-of-ayah sign. The recited words, when
    given, pick the ayah by matching the full text, not the guess."""
    surah_no, _, ayah_no = ref.partition(":")
    if ayah_no and heard:
        try:
            found = find_ayah(heard, (int(surah_no), int(ayah_no)))
            if found and found != (int(surah_no), int(ayah_no)):
                print(f"quran: heard words match {found[0]}:{found[1]}, not the guessed {ref}")
                surah_no, ayah_no = map(str, found)
        except Exception as e:  # matching is a check; the guess still works without it
            print("quran match failed:", e)
    surah_no, first = int(surah_no), int(ayah_no or 1)
    with ThreadPoolExecutor(1) as pool:
        play = pool.submit(recitation, surah_no, first)
        arabic = _json(f"https://api.alquran.cloud/v1/surah/{surah_no}/quran-uthmani"
                       f"?offset={first - 1}&limit=300")["data"]  # the longest surah has 286 ayahs
    where = f" · from Ayah {first}" if ayah_no else ""  # no Arabic name in this line: Tk lays a right-to-left
    # phrase inside an English line out word-reversed
    lines = [f"[song: Surah {arabic['englishName']}{where} | {arabic['englishNameTranslation']} · "
             f"{arabic['numberOfAyahs']} ayahs · {arabic['revelationType']} · recited by Maher Al-Muaiqly | https:// | "
             f"{play.result()} {music_link('Maher Al Muaiqly Surah ' + arabic['englishName'], find=False)}]"] + [f"[arabic: {arabic['name']}]"] * (not ayah_no)
    digits = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")
    texts = [a["text"].lstrip("﻿") for a in arabic["ayahs"]]
    words = texts[0].split(" ")
    # every ayah 1 here opens with the 4-word Bismillah (Al-Fatiha's is ayah 1 itself; At-Tawbah has none):
    # it goes on its own centred line, as in a mushaf
    if first == 1 and surah_no not in (1, 9) and len(words) > 4 and words[0].startswith("بِسْمِ"):
        lines.append(f"[arabic: {' '.join(words[:4])}]")
        texts[0] = " ".join(words[4:])
    # U+06DD + Arabic digits: the font draws the ornate circle round the number, inline, the size of the text
    lines.append("[arabic: " + " ".join(f"{t} ۝{str(a['numberInSurah']).translate(digits)}"
                                        for t, a in zip(texts, arabic["ayahs"])) + "]")
    return "\n".join(lines)


MAHER = "https://cdn.mp3quran.net/audio/maher-muaiqly/r3/"  # all 114 surahs, and mp3quran times every ayah (read 133)


def recitation(surah, ayah=1):
    """Sheikh Maher Al-Muaiqly's recitation of the surah, as an mp3 link that starts at the ayah (#t=seconds)."""
    url = f"{MAHER}{surah:03}.mp3"
    if ayah > 1:
        try:
            timing = _json(f"https://mp3quran.net/api/v3/ayat_timing?surah={surah}&read=133")
            url += f"#t={next(t['start_time'] for t in timing if t['ayah'] == ayah) / 1000:.1f}"
        except Exception as e:  # no timing: the surah from its start
            print("ayah timing failed:", e)
    return url


MUSIC_APPS = {"spotify": "https://open.spotify.com/search/{}", "apple": "https://music.apple.com/search?term={}",
              "youtube": "https://music.youtube.com/search?q={}"}


def music_link(query, find=True):
    """Link for query in the music app chosen in settings: on YouTube Music the top result itself (find), else a
    search there (Spotify and Apple Music have no lookup without signing the app in)."""
    app = config.load().get("music_app", "youtube")
    if app == "youtube" and find:
        return youtube_music(query)
    return MUSIC_APPS.get(app, MUSIC_APPS["youtube"]).format(urllib.parse.quote(query))


def song(query):
    """Song the user sang or played -> card text: a [song: title | artist | cover | play url] line, then [lyrics]
    and the lyrics. iTunes (names, cover), lrclib (lyrics) and a YouTube search (video for the play button), at once."""
    def itunes():
        return _json("https://itunes.apple.com/search?" + urllib.parse.urlencode(
            {"term": query, "entity": "song", "limit": 1}))["results"][0]

    def lyrics():
        hits = _json("https://lrclib.net/api/search?" + urllib.parse.urlencode({"q": query}))
        return next((h["plainLyrics"] for h in hits if h.get("plainLyrics")), "")

    with ThreadPoolExecutor(3) as pool:
        meta, words, play = pool.submit(itunes), pool.submit(lyrics), pool.submit(music_link, query)
    try:
        m = meta.result()
        title, artist, cover = m["trackName"], m["artistName"], m["artworkUrl100"].replace("100x100", "600x600")
    except Exception:  # not on iTunes: keep the name Gemini heard, no cover
        title, artist, cover = query, "", ""
    try:
        words = words.result()
    except Exception as e:
        print("lyrics failed:", e)
        words = ""
    play = play.result()
    title, artist = title.replace("|", "/"), (artist or " ").replace("|", "/")  # | separates the fields
    head = f"[song: {title} | {artist} | {cover or 'https://'} | {play}]"
    return head + ("\n[lyrics]\n" + words if words else "\n(No lyrics found for this song.)")


def news(query):
    """Google News headlines with their outlet, date and summary; each numbered [#k] so the answer can cite it."""
    url = ("https://news.google.com/rss/search?" + urllib.parse.urlencode({"q": query}) + "&" if query
           else "https://news.google.com/rss?") + "hl=en-US&gl=US&ceid=US:en"
    items = list(ET.fromstring(_get(url)).iter("item"))[:6]
    lines = []
    for k, it in enumerate(items, 1):
        summary = re.sub(r"<[^>]+>|&nbsp;", " ", it.findtext("description") or "")
        summary = re.sub(r"\s+", " ", html_lib.unescape(summary)).strip()
        lines.append(f"[#{k}] {it.findtext('title')} ({it.findtext('pubDate')})"
                     + (f": {summary[:220]}" if summary and not summary.startswith(it.findtext("title")[:40]) else ""))  # often just the headline again
    text = f"Latest news{' for ' + repr(query) if query else ''}, live from Google News:\n" + "\n".join(lines)
    return text, [(it.findtext("title"), it.findtext("link")) for it in items]


def wiki(query):
    """The top 3 matching articles' intros, and from the best one the paragraphs that match the question most
    (the answer is often deep in the article, not in its intro); each article numbered [#k] so the answer can cite it."""
    api = "https://en.wikipedia.org/w/api.php?"
    with ThreadPoolExecutor(2) as pool:  # both at once: the top match's full text no longer waits for the intros
        whole = pool.submit(_json, api + urllib.parse.urlencode({
            "action": "query", "generator": "search", "gsrsearch": query, "gsrlimit": 1, "prop": "extracts",
            "explaintext": 1, "format": "json"}))
        pages = _json(api + urllib.parse.urlencode({
            "action": "query", "generator": "search", "gsrsearch": query, "gsrlimit": 3, "prop": "extracts|info",
            "exintro": 1, "explaintext": 1, "exlimit": 3, "inprop": "url", "format": "json"})).get("query", {})
        pages = sorted(pages.get("pages", {}).values(), key=lambda p: p.get("index", 0))  # no match: no pages
        deep = ""
        try:
            full = next(iter(whole.result()["query"]["pages"].values()), {}).get("extract", "") if pages else ""
            words = {w for w in re.findall(r"\w{4,}", query.lower())}
            paras = [x.strip() for x in full.split("\n") if len(x.strip()) > 80][1:]
            best = sorted(paras, key=lambda x: -len(words & set(re.findall(r"\w{4,}", x.lower()))))[:3]
            deep = "".join(f"\n{x[:700]}" for x in best if words & set(re.findall(r"\w{4,}", x.lower())))
        except Exception as e:  # the intros still answer most questions
            print("wiki detail failed:", e)
    text = "\n\n".join(f"[#{k}] Wikipedia article '{p['title']}' (current version):\n{p.get('extract', '')[:1200]}"
                       + (f"\nMore from this article:{deep}" if k == 1 and deep else "") for k, p in enumerate(pages, 1))
    return text, [(p["title"] + " · Wikipedia", p["fullurl"]) for p in pages]


def gather(topics, search="", place=""):
    """Fetch every topic at once. Returns (live data text for the prompt, links, card panels). A failed source is
    noted, not fatal. Fetchers return (text, links) or, for league tables, (text, links, panel)."""
    jobs = []
    for t in topics:
        if t in LEAGUES:
            jobs.append((t, football, (t,)))
        elif t in ("f1", "syria"):
            jobs.append((t, {"f1": f1, "syria": syria}[t], ()))
        elif t in ("weather", "prayer"):
            jobs.append((t, {"weather": weather, "prayer": prayer}[t], (place,)))
        elif t == "news":
            jobs.append((t, news, (search,)))
        elif t == "web":
            jobs += [("web news", news, (search,)), ("web wiki", wiki, (search,))]
    texts, links, panels = [], [], []
    with ThreadPoolExecutor(8) as pool:
        futures = [(name, pool.submit(fn, *args)) for name, fn, args in jobs]
        for name, f in futures:
            try:
                text, more, *panel = f.result()
                base = len(links)  # [#k] in a source's text -> its place in the one numbered list of links
                texts.append(re.sub(r"\[#(\d+)\]", lambda m: f"[{base + int(m[1])}]", text))
                links += more
                panels += panel
            except Exception as e:
                print("live data failed:", name, e)
                texts.append(f"({name}: live data unavailable right now)")
    return "\n\n".join(texts), links, panels


if __name__ == "__main__":  # smoke test against the real services
    import sys
    text, links, panels = gather(sys.argv[1:] or ["pl", "f1", "syria", "weather", "prayer", "news"], "Champions League final")
    print(text.encode("ascii", "replace").decode()[:6000], links, sep="\n")
    for p in panels:
        print(p["title"], {v: len(r) for v, r in p["views"].items()}, next(iter(p["views"].values()))[0])
