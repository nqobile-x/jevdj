# NQ DJ

[![NQ DJ promo - click for the full 49s video with sound](docs/media/jevdj-promo.gif)](docs/media/jevdj-promo.mp4)

**[Watch the full promo (49s, with sound)](docs/media/jevdj-promo.mp4)** ·
**[Live demo for social (38s, vertical)](docs/media/jevdj-social.mp4)**, a real screen recording of
the app arranging and mixing a set (music: NQ DJ Originals, royalty-free)

AI DJ with a Virtual-DJ style interface. NQ DJ (AI brain: TypeSafe System One) picks every next track and
transition. The browser beat-matches and mixes your own music files with the Web Audio API.
Groq writes and speaks short DJ lines, Spotify-DJ style.

## Run

```bash
# backend (terminal 1)
cd backend
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m uvicorn app.main:app --reload

# frontend (terminal 2)
cd frontend
npm install
npm run dev          # http://localhost:5173
```

Keys go in `.env` (copy `.env.example`). Without a TypeSafe key everything runs on the rule-based
brain. Without a Groq key the voice uses template lines and the browser's own speech.

## Add music

1. Copy mp3 / wav / flac / aiff / m4a files into `MUSIC_DIR` (default `C:\Users\nqobile\Music`). Subfolders are fine.
2. Press **SCAN** in the library. Each track is analysed once (BPM grid, Camelot key, energy,
   vocal density, safe mix-in/out windows) and cached in SQLite. Shift-click SCAN to re-analyse.
3. Turn **AUTO** on.

Lossless files stay lossless: files are served as-is (AIFF is converted to FLAC for the browser),
mixing runs in 32-bit float, and REC writes 24-bit WAV. Tempo sync resamples, as in any DJ app.

Streaming services (Spotify, Apple Music) cannot be mixed: their audio is DRM protected.
For SA music as files: Traxsource and Beatport (amapiano, afro house, deep house, WAV/FLAC), Bandcamp, iTunes.

Check the analyser against tracks you know:

```bash
cd backend
.venv\Scripts\python -m app.analysis.check "C:\Users\nqobile\Music\some track.mp3"
```

## Try it without music

`backend/dev/make_originals.py` synthesises **NQ DJ Originals**: 8 royalty-free amapiano / afro house
tracks (110-120 BPM, mellow to peak-time) that are safe for videos and posts.
`python dev/serve_demo.py originals` runs the backend against them with a separate database.
`backend/dev/make_demo_tracks.py` synthesises 12 test-tone tracks with known BPM and key
(`python dev/serve_demo.py` serves those).
`backend/dev/jev_smoke.py` asks the real NQ DJ one of each question type.

## Controls

| Where | What |
|---|---|
| Top bar | AUTO, vibe (auto / warm-up / build / peak / cool-down), VOICE, FM, REC (24-bit WAV), SOUND, VOL (set export lives in SET LIST) |
| Decks | CUE, PLAY, SYNC, pitch (+-8%), drag a track onto a deck, click a waveform to seek |
| Mixer | GAIN, HI / MID / LOW (full kill), FILTER (left low-pass, right high-pass), channel faders, crossfader. Double-click resets. MIX ▶ mixes now: pick a move or AUTO (NQ DJ picks) |
| Library | SMART ORDER arranges the whole set (JOURNEY / BUILD / PEAK TIME); the table becomes the queue with an energy arc strip |
| AI panel | VETO, PICK ANOTHER, MIX NOW, SWITCH IT UP, live decision log with confidence |
| Keys | Space play/pause live deck, Q / W cue deck A / B |

Mascot: drop your art at `frontend/public/mascot.png` (or .svg / .gif / .webp) and it replaces
the built-in NQ DJ in the booth. It bobs on the beat, thinks while NQ DJ chooses, works the decks
during a mix and talks when the voice plays.

## SMART ORDER

One tap arranges the whole pool (your library, or the Audius station) into a set:

- **Energy arc**: every slot has a target energy. JOURNEY warms up, peaks around 70% and brings it
  home; BUILD climbs all the way; PEAK TIME puts the hottest block first. Targets are percentiles
  of *your* pool, so the high-energy tracks cluster together whatever the library sounds like.
- **Smooth neighbours**: each pair is scored on Camelot key and tempo; a greedy chain plus a local
  search (segment reversals and moves) minimises rough mixes (`backend/app/brain/order.py`).
- AUTO then plays the order; the set phase follows the arc. NQ DJ still picks every transition and
  the pre-listen still checks every mix. SWITCH IT UP or a manual pick re-arranges the rest of the
  set from what is playing; new tracks get a place automatically.

## How the brain decides

1. Rules pre-filter to <= 20 candidates (BPM +-8% incl. half/double time, Camelot-compatible,
   not in the last 30 plays), relaxing step by step if the library is small.
2. NQ DJ **Choice** picks the next track from text cards, with set phase, last tracks, your
   overrides and your taste memory (genres you let play, tracks you skip) as context.
3. NQ DJ **Score** rates smoothness of the top 3; the smoothest wins.
4. NQ DJ **Choice** picks the transition style and **Noul** checks for vocals at the mix point
   (shifts to the next instrumental phrase if > 0.6).
5. In auto vibe, NQ DJ **Score** moves the set phase every 5 tracks.

Below 0.40 confidence (NQDJ_CONFIDENCE_THRESHOLD), or offline, `brain/rules.py` decides and the AI panel marks it RULES.

Transitions (all beat-aligned on the outgoing downbeat): `long_blend` (EQ fade, bass swap
halfway), `quick_cut` (high-pass build then cut), `filter_fade` (high-pass sweep out),
`echo_out` (1-beat echo tail, then drop).

## Tests

```bash
cd backend && .venv\Scripts\python -m pytest -q
cd frontend && npx tsc -b
```

## Desktop app

NQ DJ runs as its own window - no terminals, no browser tab.

```bash
cd frontend && npm install && npm run build      # once, and after UI changes
cd desktop && npm install                        # once
cd desktop && npm start
```

The **NQ DJ** shortcut on the Windows desktop does the same. The app starts the backend on a free
local port, shows the booth when it is ready and stops the backend when you close the window.
`desktop/main.js` is the whole shell; `desktop/make_icon.py` redraws the icon.

Other devices on your Wi-Fi (phone, tablet): run the backend with
`.venv\Scripts\python -m uvicorn app.main:app --host 0.0.0.0 --port 8000` and open
`http://<this-pc-ip>:8000`. The layout adapts down to phone width. Browsers only allow the microphone
on a secure page, so on those devices type your requests instead of talking.

## Talk to NQ DJ (voice mode)

Hold **TALK** in the AI panel (or press `/` and type). NQ DJ answers on the mic and does it:

| Say | It does |
|---|---|
| "switch it up", "something different" | new direction |
| "mix now", "skip", "next" | mixes into the next track now |
| "play some gqom", "play Water by Tyla" | finds it in the crate and mixes it in (best key/tempo fit first) |
| "turn it up", "cool down", "chill" | changes the vibe |
| "louder", "volume to 40" | speaker volume |
| "radio mode", "radio mode off" | NQ FM on / off |
| "what's playing", "who are you" | tells you |
| "call me Thandi" | changes the name it uses |
| "pause", "carry on", "auto on", "auto off", "stop talking" | what it says |

Understanding the request is local and instant (no API, works offline). Talking needs `GROQ_API_KEY`
(Whisper hears you); typing needs nothing.

On first start NQ DJ asks your name and uses it on the mic. It is stored on that machine, so anyone
you give the app to gets asked for theirs. The name button next to SEND changes it.

## NQ FM (radio mode)

**FM** in the top bar puts NQ DJ on air: a line on every track and a station ident every third one,
like a live radio show. Lines are written from real facts about the mix (key and tempo move, energy,
time of day, how deep the set is) with a rotating angle, so they do not repeat. Spoken audio is cached
by its text and idents never call the text model, so the voice API is used as little as possible.
Without Groq it still talks: built-in lines and the Windows voice.

## SOUND (output tuning)

**SOUND** in the top bar tunes the output for what you are listening on: FLAT (bit-true, no
processing), PHONES, LAPTOP (small speakers), BIG (PA / car), NIGHT. It sits after the recorder tap,
so REC always captures the untouched 24-bit master. VOL works the same way.

## More in 0.2

- **SET LIST** in the AI panel: the live tracklist of the set, with TXT / JSON export.
- `?` shows every shortcut. New: `Shift+A` AUTO, `M` mix now, `N` pick another, `/` ask NQ DJ.
- The avatar is driven by the real audio: live spectrum in the visor, halo on the kick, lip-sync when
  NQ DJ talks, red antenna when it is listening or on air.
- Pausing the live deck in AUTO now waits for you instead of starting another track.
- Removing a local track from the crate sticks (it used to come back on the next scan).
- Renamed from JevDJ. Old `JEVDJ_*` environment variables and the existing `jevdj.db` keep working.
