"""Nabra's settings: config.json beside the code (git ignores it). Edit it with settings.py (Nabra Settings.bat)."""
import json, os, re, sys
try:
    import winsound
except ImportError:  # not Windows: sounds are simply silent
    winsound = None

# your files (config.json, nabra.log, words.txt): beside the code, or for the installed app (whose own folder is
# read-only in the Store version) in %LOCALAPPDATA%\Nabra
DATA = (os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "Nabra") if getattr(sys, "frozen", False)
        else os.path.dirname(os.path.abspath(__file__)))
os.makedirs(DATA, exist_ok=True)
PATH = os.path.join(DATA, "config.json")
DEFAULTS = {
    "api_key": "",                 # empty: the GEMINI_API_KEY / GOOGLE_API_KEY environment variable is used
    "dictate_key": 110, "dictate_name": "Copilot",          # scan codes: physical keys, any keyboard layout
    "notes_key": 93, "notes_name": "Fn+Copilot (Menu)",
    "ask_key": 0, "ask_name": "",                            # AI helper: its own key, or 0 = Alt + the dictate key
    "notes_to": "folder",          # "obsidian", "folder" or "notion"
    "notes_folder": os.path.join(os.path.expanduser("~"), "Documents", "Nabra Notes"),
    "notion_token": "", "notion_page": "",
    "name_fixes": [],              # [[regex, replacement], ...] for names the model keeps misspelling
    "modes": {"dictate": True, "notes": True, "ask": True},  # a mode that is off leaves its key to other apps
    "colors": {"dictate": "#9650ff", "notes": "#ff46a5", "ask": "#3c8cff"},  # the bubble's glow per mode
    "sound": "classic",            # a SOUNDS name, or "off"
}
# (frequency Hz, milliseconds) tones for each event
SOUNDS = {
    "classic": {"error": [(300, 170)], "notes_on": [(600, 80), (900, 80)], "notes_off": [(900, 80), (600, 80)]},
    "soft": {"error": [(220, 120)], "notes_on": [(440, 60), (660, 60)], "notes_off": [(660, 60), (440, 60)]},
    "chime": {"error": [(520, 80), (390, 130)], "notes_on": [(880, 70), (1320, 110)],
              "notes_off": [(1320, 70), (880, 110)]},
    "off": {},
}


def play(sound, event):
    """Blocks while it plays, like winsound.Beep."""
    for freq, ms in SOUNDS.get(sound, SOUNDS["classic"]).get(event, ()):
        winsound and winsound.Beep(freq, ms)


def launch(part):
    """Command that starts a part of Nabra ("nabra" or "settings") without a console: the installed Nabra.exe
    (app.py bundled) with --settings for the window, or pythonw running the script when run from the code."""
    if getattr(sys, "frozen", False):
        return [sys.executable] + ["--settings"] * (part == "settings")
    pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return [pythonw if os.path.exists(pythonw) else sys.executable,
            os.path.join(os.path.dirname(os.path.abspath(__file__)), part + ".py")]


def load():
    try:
        with open(PATH, encoding="utf-8") as f:
            saved = json.load(f)
    except FileNotFoundError:
        saved = {}
    # nested settings merge key by key, so a config from an older version still gets new modes and colours
    return {k: {**v, **saved.get(k, {})} if isinstance(v, dict) else saved.get(k, v) for k, v in DEFAULTS.items()}


def save(cfg):
    tmp = PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)
    os.replace(tmp, PATH)  # never leaves a half-written config behind


def notion_id(link):
    """A Notion page link or id -> the page id (last 32-hex or dashed UUID in it), or ''."""
    found = re.findall(r"(?<![0-9a-f])([0-9a-f]{32}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})(?![0-9a-f])",
                       link.lower())
    return found[-1].replace("-", "") if found else ""
