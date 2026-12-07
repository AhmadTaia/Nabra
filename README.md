<p align="center"><img src="logo.png" width="140" alt="Nabra logo"></p>

<h1 align="center">Nabra</h1>

<p align="center">Voice dictation for Windows, powered by Google Gemini. <i>Nabra</i> (نبرة) means "tone" in Arabic.</p>

- **Dictate**: hold a key, speak, let go. Your words are typed wherever the cursor is. Tap Backspace while holding the key to erase the last dictation.
- **Notetaker**: press a key to start recording your mic and your computer's sound (meetings, lectures). Press it again to stop. Nabra writes a transcript, a title and a summary to a Markdown note, with the recording saved beside it.
- **AI helper**: hold Alt plus the dictate key (or a key of its own) and ask a question out loud. The answer opens in a frosted-glass card, with live data for news, weather, football tables, F1 standings, prayer times, songs and Quran ayahs.

A small bubble at the bottom of the screen shows when Nabra is listening.

Nabra only needs your own Gemini API key, and the free tier is enough for dictation.

## Install

1. Download **[Install-Nabra.bat](https://github.com/AhmadTaia/Nabra/releases/latest/download/Install-Nabra.bat)** (Windows 10 or 11).
2. Double-click it. If Windows says "Windows protected your PC", click **More info**, then **Run anyway**.

It downloads Nabra (about 35 MB, with its own copy of Python and everything it needs, so there is nothing else to install), adds **Nabra** and **Nabra Settings** to your Start menu, and starts it. The settings window then asks for your free Gemini key (see below). To update later, run the same file again: your settings are kept.

[ffmpeg](https://ffmpeg.org/download.html) on your PATH is optional: without it, notes keep their recording as WAV instead of MP3.

### From the code

With [Python 3.11+](https://www.python.org/downloads/):

```powershell
git clone https://github.com/AhmadTaia/nabra.git
cd nabra
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
```

Then double-click **Start Nabra.bat**. On the first start, the settings window opens and asks for your key.

## Settings

Open the settings window any time: press Start and type **Nabra Settings**, or double-click **Nabra Settings.bat** in the Nabra folder. The first time you save, Nabra adds **Nabra** and **Nabra Settings** to your Start menu (right-click either one in Start to pin it to the taskbar; pinning the open settings window instead makes a button that does nothing). The window has four tabs.

![Nabra settings, Shortcuts tab](settings_preview.png)

### Getting your Gemini API key

The **Get started** tab walks you through this:

1. Click **Open** to go to [Google AI Studio](https://aistudio.google.com/apikey) and sign in with any Google account.
2. Click **Create API key**. Pick any project, or let it make one for you. The key is free.
3. Copy the key (it starts with `AIza`) and click **Paste** in Nabra. Nabra checks the key with Google right away; **Test key** runs the check again.
4. Click **Save**. Nabra starts in the background.

The free tier has a daily limit that is plenty for dictation. If Nabra starts beeping errors late in the day, you hit the limit, and it resets the next day. If `GEMINI_API_KEY` is already set in your environment, you can leave the box empty.

### Other settings

| Tab | Setting | What it does |
|---|---|---|
| Shortcuts | Dictate | Click the key button, then press the key you want to hold to dictate. The default is the Copilot key. |
| Shortcuts | Notetaker | The key that starts and stops a note. The default is the Menu key (Fn+Copilot on some laptops). |
| Shortcuts | AI helper | Alt + your dictate key by default. Click the button and press any key to give it its own key; press your dictate key there to go back to Alt + Dictate. |
| Shortcuts | On/off switches | Turn off any mode you don't use. Its key then goes back to your other apps. At least one mode stays on. |
| Look & sound | Bubble colour | Pick a mode in the glass picker, then drag on the colour wheel and the brightness slider. A live preview shows the bubble in that colour; **Reset** brings back the default. |
| Look & sound | Sounds | **Classic**, **Soft**, **Chime** or **Off**. Nabra beeps when the notetaker starts or stops and when something goes wrong. Click a set to hear it. |
| Notes | Save notes to | **Obsidian**: pick a folder inside your vault, and recordings play inside the note. **Folder**: any folder; notes are plain Markdown with a link to the recording. **Notion**: each note also becomes a page under a Notion page you choose. The audio stays in the local folder, because Notion's API doesn't take audio uploads this way. |

**Apple Notes and Samsung Notes** aren't offered, because neither lets a Windows app add notes. Apple Notes has no Windows app or API, and Samsung Notes on Windows has no import or automation. Pick a folder that syncs instead, such as OneDrive.

**Notion setup**:

1. Create an integration at [notion.so/my-integrations](https://www.notion.so/my-integrations) and copy its token.
2. Open the Notion page you want notes under, choose ••• → Connections, and add your integration.
3. Paste the token and the page's link into Nabra's settings.

Settings are saved in `config.json` next to the code. Git ignores that file, so your key and paths stay on your PC. Pressing **Save** restarts Nabra so new keys and settings take effect (unless the notetaker is recording).

**Pick keys you don't use for anything else.** Nabra swallows the dictate and notetaker keys, so other apps never see them. Good choices are the Copilot key, F13 to F24, Pause, Scroll Lock or Insert.

### Optional extras

- `words.txt`: names and terms you want spelled your way, one per line (lines starting with `#` are ignored). Use it sparingly: listed names sometimes show up when the audio is unclear.
- `name_fixes` in `config.json`: for a name the model keeps misspelling, add `[regex, replacement]` pairs. They are applied in order, for example `[["\\bjon+\\b", "Jon"]]`.
- If [Mechvibes](https://mechvibes.com/) is running, Nabra mutes it while you type and lets it click only while a Nabra key is held.

## Tests

```powershell
.venv\Scripts\python test_nabra.py
```

## Privacy

Your audio is sent to Google's Gemini API to be transcribed and answered. If you choose Notion, notes also go to Notion. Nothing else leaves your PC. The AI helper looks up public sites such as Wikipedia, ESPN and weather services for live data. The log file `nabra.log` stays local and is ignored by git.

## Credits

The settings window uses [Geist and Geist Serif](https://github.com/vercel/geist-font) by Vercel, bundled in `fonts/` under the SIL Open Font License (`fonts/OFL-Geist.txt`). The answer card uses [Manrope](https://github.com/googlefonts/manrope), also bundled in `fonts/` under the SIL Open Font License (`fonts/OFL-Manrope.txt`). Nabra loads them for itself only; nothing is installed on your PC. `logo.ico` is there if you want the logo on a desktop shortcut to **Start Nabra.bat** (Properties → Change Icon).

## License

Nabra is released under the [MIT License](LICENSE). The bundled Geist and Manrope fonts keep their own SIL Open Font License.
