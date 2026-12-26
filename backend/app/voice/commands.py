"""Voice mode: turn what the listener said into one DJ action, plus NQ DJ's spoken answer.

Rule-based on purpose: it answers in microseconds, costs nothing and works offline. The frontend
carries out the action (it owns the decks); this module only decides what was meant.
"""

from __future__ import annotations

import random
import re
import unicodedata
from typing import Any

from app.brain import genres, moods, rules
from app.voice.dj_voice import clean_name, spoken_artist, spoken_title

Track = dict[str, Any]

VIBE_WORDS = {
    "warm-up": ("warm up", "warm-up", "warmup", "ease in", "start slow"),
    "build": ("build", "build it up", "pick it up", "pick up the pace"),
    "peak": ("peak", "turn up", "turn it up", "go hard", "more energy", "harder", "hype", "lit", "banger", "bangers"),
    "cool-down": ("cool down", "cool-down", "cooldown", "chill", "calm", "relax", "slow it down", "bring it down", "mellow", "wind down"),
}
STOP_WORDS = {"play", "me", "some", "a", "an", "the", "song", "songs", "track", "tracks", "music", "please", "by", "of",
              "something", "put", "on", "can", "you", "i", "want", "to", "hear", "drop", "that", "one", "nq", "dj", "hey",
              "and", "for", "us", "now", "next", "mix", "in", "from", "like", "let", "lets", "s", "give", "queue", "up"}

REPLIES: dict[str, list[str]] = {
    "mix_now": ["Say less{c}. Bringing it in now.", "On it{c}. Mixing right now.", "Sharp{c}. Here it comes."],
    "smart_fade": ["Say less{c}. Running a smooth smart fade into the next one.", "On it{c}. Studio fade coming in clean."],
    "fade_out": ["Sharp{c}. Fading it out smooth.", "Say less{c}. Bringing it down with a clean fade-out."],
    "smart_transition": ["Say less{c}. Running an adaptive smart transition.", "On it{c}. Locking pitch and blending cleanly."],
    "auto_pitch": ["Sharp{c}. Smart auto pitch is locked on.", "Say less{c}. Matching deck tempos smoothly."],
    "pick_another": ["No stress{c}, I've got something else.", "Fair{c}. Let me dig for another one."],
    "switch": ["Yebo{c}, left turn coming.", "Switching lanes{c}. Watch this.", "Bold{c}. New direction, right now."],
    "pause": ["Holding it there{c}.", "Paused{c}. Shout when you're ready."],
    "play": ["And we're back{c}.", "Rolling again{c}."],
    "auto_on": ["AUTO is on{c}. Sit back, I've got the decks.", "My booth now{c}. Let's go."],
    "auto_off": ["AUTO is off{c}. Decks are yours."],
    "fm_on": ["NQ FM is on air{c}.", "Radio mode{c}. This is NQ FM."],
    "fm_off": ["Off air{c}. Back to club mode."],
    "voice_off": ["Sharp{c}, I'll keep quiet and let the music talk."],
    "voice_on": ["I'm back on the mic{c}."],
    "volume": ["Done{c}.", "Sorted{c}."],
    "vibe": ["{vibe_line}{c}."],
    "adlib": ["Say less{c}. Dropping a vocal ad-lib from the track.", "Yebo{c}, listen to this ad-lib.",
              "On it{c}. Live vocal chop coming in."],
    "play_track": ["Good ear{c}. {title} coming in.", "{title}? Lekker choice{c}. Mixing it in.", "You got it{c}: {title}."],
    "station": ["Say less{c}. Digging up {query} now, new stuff included.",
                "{query}? Good call{c}. Pulling their records and a few that sit right next to them.",
                "On it{c}. {query} coming up, give me a second to dig."],
    "not_found": ["Eish{c}, I can't find {query} in the crate. Add it and ask me again.",
                  "Nothing like {query} in the crate yet{c}."],
    "now_playing": ["That's {title}{by}{c}.", "You're hearing {title}{by}{c}."],
    "nothing_playing": ["Nothing on the decks yet{c}. Say the word and I'll start."],
    "set_name": ["Lekker to meet you, {name}. I've got you from here.", "Sharp, {name}. That's what I'll call you."],
    "smart_order": ["Smart order locked on {shape}{c}. Every track falls in line.",
                    "Set arranged on {shape}{c}. We're flowing cleanly from here."],
    "smart_order_off": ["Smart order's off{c}. Picking one transition at a time.",
                        "Ordered crate paused{c}. Going back to live picks."],
    "auto_sampler": ["Smart sampler locked on {mode} mode{c}. Every hook hits on beat.",
                     "Auto sampler active on {mode}{c}. Catching phrases right in the pocket."],
    "auto_sampler_off": ["Auto sampler's off{c}. Keeping the decks raw.",
                         "Smart sampler paused{c}. Letting the tracks breathe."],
    "sample_now": ["Grabbing a live sample right off the deck{c}.",
                   "Caught that hook live{c}. Dropping it in."],
    "train_sampler": ["Training the smart sampler on your crate hooks{c}.",
                      "Locking in sampler weights from your best tracks{c}."],
    "mix_style": ["Smart song sample mix is on{c}. Jumping hook-to-hook across your crate.",
                  "On it{c}. Switching mix mode to {mix_style}."],
    "steer_more": ["Say less{c}. Keeping it {genre} from here.", "You got it{c}, {genre} it is. I'll stay in that lane.",
                   "Lekker{c}. More {genre} coming up."],
    "steer_less": ["Heard you{c}. No more {genre} for now.", "Sharp{c}, I'll steer clear of {genre}."],
    "steer_dark": ["Taking it darker{c}. Minor keys, deeper vibe.", "Going moody{c}. Watch this."],
    "steer_bright": ["Brightening it up{c}. Feel-good energy coming.", "Sunshine mode{c}. Happier keys next."],
    "steer_up": ["Pushing the tempo up{c}.", "Speeding it up{c}, a few BPM at a time."],
    "steer_down": ["Easing the tempo down{c}.", "Slowing the pace a touch{c}."],
    "steer_clear": ["Back to my own read of the room{c}.", "Open lane again{c}. I'll pick what fits."],
    "whats_next": ["Next up: {title}{by}{c}.", "Coming up next{c}: {title}{by}."],
    "nothing_next": ["I'm still picking the next one{c}. Give me a second.", "Next track's loading{c}."],
    "recap": ["{recap}", "Here's the story so far{c}. {recap}"],
    "why_this": ["{reason}", "Here's my thinking{c}: {reason}"],
    "set_time": ["We've been going {minutes} minutes{c}, {played} tracks deep.",
                 "{minutes} minutes in{c}, {played} tracks played. Still going."],
    "greeting": ["All good on my side{c}. Decks are warm, how's the vibe?", "Feeling the music{c}. You good?"],
    "thanks": ["Always{c}.", "Any time{c}. That's what I'm here for.", "Sharp sharp{c}."],
    "love": ["Noted{c}, I'll play more like this.", "You've got taste{c}. I'm remembering that one.",
             "Fire, right{c}? More of this coming."],
    "who": ["I'm NQ DJ{c}: your DJ, your station, mixing live.", "NQ DJ{c}. I pick the tracks and I ride the faders."],
    "play_album": ["Locking in the album {album}{c}.", "Starting {album} from the top{c}."],
    "album_not_found": ["I couldn't find an album matching {query} in your crate{c}."],
    "album_mode": ["Switched album listening to {album_mode} mode{c}."],
    "album_stop": ["Stepping out of album mode{c}. Back to live mixing."],
    "tuner": ["Queue tuner set to {tuner}{c}.", "Got it{c}, leaning into {tuner} picks from here."],
    "persona": ["Switching mic style to {persona}{c}.", "You got it{c}, {persona} mode on the mic."],
    "reload": ["PULL IT UP{c}! Running that drop back!", "WHEEL UP{c}! That one deserves a second hit!"],
    "roulette": ["Spinning the wheel{c} - let's see where the booth lands!", "Vibe roulette locked{c} - watch this pivot!"],
    "unknown": ["I didn't catch that{c}. Try: switch it up, mix now, or play a track by name.",
                "Say again{c}? You can ask me to switch it up, mix now, or play something."],
}
VIBE_LINES = {"warm-up": "Easing it right down to a warm-up", "build": "Building it up from here",
              "peak": "Taking it to the peak", "cool-down": "Bringing it down smooth", "auto": "I'll read the room myself"}


# Words speech-to-text often gets wrong for this music, mapped back to what was meant.
_HEARD = [
    (r"\b(g[ -]?com|g[ -]?qom|gqum|gqam|gkom|goom|qom)\b", "gqom"),
    (r"\b(ama[ -]?piano|i'm a piano|a ma piano|yanos?)\b", "amapiano"),
    (r"\bafro ?beats?\b", "afrobeats"),
    (r"\bafro ?house\b", "afro house"),
    (r"\bhip ?hop\b", "hip hop"),
    (r"\b(three|3) ?step\b", "3-step"),
    (r"\b(r ?and ?b|rnb)\b", "r&b"),
]


def _norm(text: str) -> str:
    text = re.sub(r"[^\w\s'&-]", " ", (text or "").lower())
    text = re.sub(r"\s+", " ", text).strip()
    for pattern, word in _HEARD:
        text = re.sub(pattern, word, text)
    return text


def _has(text: str, *phrases: str) -> bool:
    return any(re.search(rf"(?<!\w){re.escape(p)}(?!\w)", text) for p in phrases)


def _tokens(text: str) -> list[str]:
    return [t for t in re.split(r"[^\w&]+", _norm(text)) if t and t not in STOP_WORDS]


def name_key(text: str) -> str:
    """One spelling for a name: "party next door" = PARTYNEXTDOOR, "beyonce" = Beyoncé."""
    return "".join(ch for ch in unicodedata.normalize("NFKD", text.casefold()) if ch.isalnum())


def _as_name(q: str) -> str:
    """People type "john legend"; the DJ says and shows John Legend."""
    return q.title() if q != "that" and q == q.lower() else q


def find_track(query: str, tracks: list[Track], current_id: int | None = None) -> Track | None:
    """Best library match for a spoken request: title / artist words first, then genre."""
    want = _tokens(query)
    if not want:
        return None
    current = next((t for t in tracks if t.get("id") == current_id), None)
    best, best_score, best_fit = None, 0.0, float("-inf")
    for t in tracks:
        if t.get("id") == current_id or t.get("error"):
            continue
        title, artist, genre = (_tokens(t.get(k) or "") for k in ("title", "artist", "genre"))
        blob = " ".join(_norm(t.get(k) or "") for k in ("title", "artist", "genre"))
        hits = sum(1 for w in want if w in title or w in artist)
        ghits = sum(1 for w in want if w in genre)
        partial = sum(1 for w in want if len(w) >= 4 and w in blob)
        score = (2.0 * hits + 1.0 * ghits + 0.5 * max(partial - hits - ghits, 0)) / len(want)
        if _norm(query).endswith(_norm(t.get("title") or "\0")):
            score += 2.0  # the whole title was said
        if score < best_score - 1e-9:
            continue
        # Equal matches (e.g. "play some amapiano" with 100 of them): take the one that mixes
        # best out of the current track - key, tempo and energy - instead of the first in the list.
        fit = 0.0
        if current and current.get("bpm") and t.get("bpm"):
            try:
                fit = rules.rule_score(current, t, "build")
            except Exception:
                fit = 0.0
        if score > best_score + 1e-9 or fit > best_fit:
            best, best_score, best_fit = t, score, fit
    return best if best_score >= 0.5 else None


_ASK = re.compile(
    r"^(?:(?:hey|yo|ok|okay|please|nq|dj|can you|could you|will you|just|now|then)\s+)*"
    r"(?:play|put on|queue(?: up)?|i want to hear|i wanna hear|let me hear|give me|mix in)\s+(?:me\s+|us\s+)?(.+)$")
_ASK_LEAD = re.compile(
    r"^(?:(?:some|more|a|the|any)\s+)*(?:(?:new\s+|latest\s+)?(?:songs?|tracks?|music|tunes?|something|anything|stuff)\s+(?:by|from)\s+|by\s+)?")
_ASK_TAIL = re.compile(r"\s+(?:please|for me|for us|right now|now|songs?|tracks?|music|next)$")
# "play" followed by one of these is a booth command or an open request, not a name.
_NOT_A_NAME = re.compile(
    r"^(?:it|this|that|these|those|something|anything|whatever|music|songs?|tracks?|tunes?|again|next|another|more|less|"
    r"louder|softer|faster|slower|on|the next|next one|a sample|samples?|ad ?-?libs?|hits|bangers?|mix|a mix|my \w+|"
    r"album\b.*|(?:something|anything|another|next|more|sample|song sample)\b.*|energy|vibes?|recap|"
    r"(?:it|this|that)(?: (?:one|song|track|tune))?(?: (?:again|back|now))?|(?:last|same|first) (?:one|song|track|tune)(?: again)?)$")
# "give me a minute" asks for a thing, not a record.
_GIVE_ME_A = re.compile(r"\bgive (?:me|us)\s+(?:an?|your|my)\s")


def _squash(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", _norm(text))


def wanted_name(t: str) -> str | None:
    """The artist or song in "play party next door", or None when it is not a request by name."""
    m = _ASK.match(t)
    if not m or _GIVE_ME_A.search(t):
        return None
    name = _ASK_LEAD.sub("", m.group(1).strip(), count=1).strip()
    if len(name.split()) > 1 and not _has(name, "next door"):
        name = _ASK_TAIL.sub("", name).strip()
    if len(name) < 2 or _NOT_A_NAME.match(name):
        return None
    fam = genres.genre_in_text(name)
    if fam and (name == fam or genres.profile_for_genre(name) and len(name.split()) <= 2):
        return None  # "play some amapiano" is a direction, not a name
    if any(name in words for words in VIBE_WORDS.values()):
        return None
    return name


def request(query: str, tracks: list[Track], current: Track | None = None) -> dict[str, Any]:
    """Play what was asked for by name. A song we have: play_track. An artist, or anything we do not
    have: station, which finds their music (new included) instead of settling for a wrong match."""
    want = _tokens(query) or _norm(query).split()
    key = _squash(query)
    if current and key and key == _squash(current.get("title") or ""):
        return {"action": "not_found", "query": query.strip()}  # it is already playing
    usable = [t for t in tracks if not t.get("error") and t.get("id") != (current or {}).get("id")]
    if len(key) >= 3 and any(key == _squash(a) for t in usable
                             for a in re.split(r",|&| x | feat\.? | ft\.? ", _norm(t.get("artist") or "") + ",")):
        return {"action": "station", "query": query.strip()}
    full = []
    for t in usable:
        title = _norm(t.get("title") or "")
        words = set(_tokens(title)) | set(_tokens(t.get("artist") or ""))
        in_title = any(w in _tokens(title) for w in want) or (len(key) >= 4 and key in _squash(title))
        if in_title and (all(w in words for w in want) or (len(key) >= 4 and key in _squash(title))):
            full.append(t)
    hit = find_track(query, full, (current or {}).get("id")) or (full[0] if full else None)
    if hit:
        return {"action": "play_track", "track_id": hit["id"], "title": hit.get("title") or "that one",
                "artist": hit.get("artist") or ""}
    return {"action": "station", "query": query.strip()}


def _sampler_mode(text: str) -> str:
    for mode, words in (("stutter", ("stutter",)), ("chop", ("chop",)), ("loop", ("loop",)), ("shot", ("shot", "one shot"))):
        if _has(text, *words):
            return mode
    return "auto"


_PRAISE = re.compile(r"\b(?:fire|banger|slaps|lit|heat|hot|a vibe|my jam|my song|so good|amazing|dope|tight)\b")


def parse(text: str, tracks: list[Track], current: Track | None = None) -> dict[str, Any]:
    """-> {action, ...args}. Actions: mix_now, smart_fade, fade_out, smart_transition, auto_pitch, pick_another,
    switch, pause, play, auto_on, auto_off, fm_on, fm_off, voice_on, voice_off, volume{delta|level},
    vibe{vibe}, play_track{track_id,title}, not_found{query}, now_playing, nothing_playing, set_name{name},
    who, unknown."""
    t = _norm(text)
    if not t:
        return {"action": "unknown"}

    m = re.search(r"(?:my name is|my name's|call me|i am called|this is|i'm|i am)\s+([\w' -]{2,40})$", t)
    said = m.group(1) if m else ""
    is_feeling = said.startswith(("feeling", "in the mood", "so ", "not ", "very ", "really ", "kinda ", "just "))
    if m and not is_feeling and not moods.match_text(said)[1] and not _has(t, "play", "mix", "skip") and not _PRAISE.search(t):
        name = clean_name(" ".join(w.capitalize() for w in m.group(1).split()[:3]))
        if name:
            return {"action": "set_name", "name": name}

    if _has(t, "who are you", "what are you", "what's your name", "what is your name", "your name"):
        return {"action": "who"}
    if _has(t, "what's playing", "what is playing", "what song", "which song", "what track", "who is this", "who's this",
            "what is this", "what's this", "name of this"):
        if current:
            return {"action": "now_playing", "title": current.get("title") or "this one", "artist": current.get("artist") or ""}
        return {"action": "nothing_playing"}

    if _has(t, "radio mode", "fm mode", "radio station", "station mode", "nq fm", "go on air"):
        return {"action": "fm_off" if _has(t, "off", "stop", "no more", "disable", "exit") else "fm_on"}
    if _has(t, "stop talking", "be quiet", "shut up", "no talking", "voice off", "mute yourself", "less talking"):
        return {"action": "voice_off"}
    if _has(t, "voice on", "talk to me", "start talking", "you can talk"):
        return {"action": "voice_on"}
    if _has(t, "train sampler", "train the sampler", "train auto sampler", "train smart sampler",
            "teach sampler", "learn samples"):
        return {"action": "train_sampler"}
    if _has(t, "auto sampler off", "sampler off", "disable auto sampler", "stop auto sampler",
            "turn off auto sampler", "disable sampler"):
        return {"action": "auto_sampler_off"}
    if _has(t, "song sample mix", "sample mix", "sample mode mix", "play song samples"):
        return {"action": "mix_style", "mix_style": "sample"}
    if _has(t, "smart song sample", "song sample", "sample of song", "auto song sample"):
        if _has(t, "auto", "on"):
            return {"action": "auto_sampler", "mode": _sampler_mode(t)}
        return {"action": "sample_now"}
    if _has(t, "auto sampler", "smart sampler", "smart auto sampler", "enable auto sampler",
            "turn on auto sampler", "sampler mode", "stutter mode", "chop mode", "loop sampler", "one shot mode"):
        return {"action": "auto_sampler", "mode": _sampler_mode(t)}
    if _has(t, "sample this", "capture sample", "grab a sample", "drop a sample",
            "trigger sample", "play a sample", "live sample", "chop this"):
        return {"action": "sample_now"}
    if _has(t, "auto off", "stop auto", "manual mode", "i'll mix", "let me mix", "take over"):
        return {"action": "auto_off"}
    if _has(t, "wheel up", "reload", "pull it up", "run it back", "rewind that",
               "play that again", "play it again", "play this again", "play that song again", "play this song again"):
        return {"action": "reload"}
    if _has(t, "roulette", "spin the wheel", "vibe roulette", "challenge me"):
        return {"action": "roulette"}
    if _has(t, "exit album", "stop album", "leave album", "album off"):
        return {"action": "album_stop"}
    if _has(t, "purist mode", "gapless mode", "album purist"):
        return {"action": "album_mode", "mode": "purist"}
    if _has(t, "listening party", "party mode", "album party"):
        return {"action": "album_mode", "mode": "party"}
    if _has(t, "discovery mode", "discover mode", "new music mode"):
        return {"action": "tuner", "tuner": "discovery"}
    if _has(t, "familiar mode", "heavy rotation", "my favorites", "my favourites"):
        return {"action": "tuner", "tuner": "familiar"}
    if _has(t, "deep cuts", "deep cut mode", "crate dig"):
        return {"action": "tuner", "tuner": "deep_cuts"}
    if _has(t, "balanced mode", "normal queue"):
        return {"action": "tuner", "tuner": "balanced"}
    if _has(t, "act like an mc", "mc mode", "club mc"):
        return {"action": "persona", "persona": "mc"}
    if _has(t, "chill host", "chill mode", "late night host"):
        return {"action": "persona", "persona": "chill"}
    if _has(t, "crate digger", "selector mode"):
        return {"action": "persona", "persona": "crate_digger"}
    if _has(t, "radio host", "host mode"):
        return {"action": "persona", "persona": "host"}
    m_alb = re.search(r"(?:play|put on|start|listen to)\s+(?:the\s+)?album\s+(.+)$", t)
    if m_alb:
        return {"action": "play_album", "query": m_alb.group(1).strip(),
                "mode": "party" if _has(t, "party", "talk") else "purist"}
    name = wanted_name(t)
    if name:
        return request(name, tracks, current)
    if _has(t, "auto on", "start auto", "auto mode", "take the decks", "you mix", "start the set", "start the mix",
            "start mixing", "start the party", "let's go", "lets go"):
        return {"action": "auto_on"}
    if _has(t, "ad lib", "ad-lib", "adlib", "drop an ad lib", "drop an ad-lib", "drop adlib", "drop ad-lib",
            "hype it", "hype me up", "vocal chop", "vocal ad lib", "vocal ad-lib"):
        return {"action": "adlib"}

    if _has(t, "louder", "volume up", "turn the volume up", "pump the volume"):
        return {"action": "volume", "delta": 0.15}
    if _has(t, "quieter", "softer", "volume down", "turn the volume down", "turn it down", "lower the volume", "too loud"):
        return {"action": "volume", "delta": -0.15}
    m = re.search(r"volume (?:to |at )?(\d{1,3})", t)
    if m:
        return {"action": "volume", "level": min(100, int(m.group(1))) / 100}

    conv = _conversation(t, current)
    if conv:
        return conv

    if _has(t, "switch it up", "switch up", "switch it", "something different", "something new", "something else",
            "change it up", "change the vibe", "change direction", "surprise me", "different genre"):
        return {"action": "switch"}
    if _has(t, "smart fade out", "fade out", "fade it out", "fade out now", "slowly stop", "outro fade"):
        return {"action": "fade_out"}
    if _has(t, "smart fade", "fade in", "fade into the next", "fade next", "smooth fade"):
        return {"action": "smart_fade"}
    if _has(t, "smart transition", "smart mix", "intelligent mix", "best transition"):
        return {"action": "smart_transition"}
    if _has(t, "auto pitch", "smart pitch", "smart auto pitch", "lock pitch", "match pitch"):
        return {"action": "auto_pitch"}
    if _has(t, "smart order off", "order off", "disable smart order", "turn off smart order", "stop smart order"):
        return {"action": "smart_order_off"}
    if _has(t, "smart order", "auto order", "order the set", "arrange the set", "plan the set",
            "journey order", "build order", "peak order", "peak time order", "wave order",
            "chill order", "afterhours order"):
        shape = "auto"
        if _has(t, "wave"):
            shape = "wave"
        elif _has(t, "chill", "afterhours"):
            shape = "chill"
        elif _has(t, "peak"):
            shape = "peak"
        elif _has(t, "build"):
            shape = "build"
        elif _has(t, "journey"):
            shape = "journey"
        return {"action": "smart_order", "shape": shape}
    if _has(t, "mix now", "mix it now", "mix it in", "skip", "next song", "next track", "next one", "next", "drop it",
            "bring it in", "go to the next"):
        return {"action": "mix_now"}
    if _has(t, "pick another", "another one", "not this one", "not that one", "don't play that", "veto", "choose another",
            "different song", "different track"):
        return {"action": "pick_another"}
    if _has(t, "pause", "stop the music", "stop playing", "hold on", "stop"):
        return {"action": "pause"}
    if _has(t, "resume", "continue", "carry on", "unpause", "play again") or t in ("play", "play music", "play the music"):
        return {"action": "play"}

    for vibe, words in VIBE_WORDS.items():
        if _has(t, *words) and not (t.startswith("play ") and find_track(text, tracks, current.get("id") if current else None)):
            return {"action": "vibe", "vibe": vibe}

    if _has(t, "play", "put on", "drop", "queue", "i want to hear", "let me hear", "give me", "mix in"):
        hit = find_track(text, tracks, current.get("id") if current else None)
        if hit:
            return {"action": "play_track", "track_id": hit["id"], "title": hit.get("title") or "that one",
                    "artist": hit.get("artist") or ""}
        fam = genres.genre_in_text(t)
        if fam:  # "play some amapiano" with no title match: stay in that genre
            return {"action": "steer", "genre": fam, "mode": "more"}
        return {"action": "not_found", "query": " ".join(_tokens(text)) or "that"}
    return _small_talk(t) or {"action": "unknown"}


def _small_talk(t: str) -> dict[str, Any] | None:
    """Only when nothing else in the message asked for something."""
    if _has(t, "how are you", "how's it going", "hows it going", "how you doing", "sup", "what's up", "whats up",
            "howzit", "hello", "hi", "hey", "yo", "hey there", "good morning", "good evening"):
        return {"action": "greeting"}
    if _has(t, "thank you", "thanks", "thank u", "appreciate it", "ngiyabonga", "enkosi"):
        return {"action": "thanks"}
    return None


_LESS = r"(?:no more|less|enough|stop playing|stop with the|not feeling the|tired of|done with|skip the|no)"
_MORE = r"(?:more|only|stick to|stick with|stay on|stay with|keep it|keep the|nothing but|all|go full|switch to|go)"


def _conversation(t: str, current: Track | None) -> dict[str, Any] | None:
    """Talking to the DJ: requests that steer the next picks, questions about the set, small talk."""
    fam = genres.genre_in_text(t)
    if fam:
        if re.search(rf"\b{_LESS}\b(?:\s+\w+){{0,2}}\s*$", t) or re.search(rf"\b{_LESS}\s+(?:\w+\s+){{0,2}}?{re.escape(fam.split()[0])}", t):
            return {"action": "steer", "genre": fam, "mode": "less"}
        if re.search(rf"\b{_MORE}\s+(?:\w+\s+){{0,2}}?{re.escape(fam.split()[0])}", t):
            return {"action": "steer", "genre": fam, "mode": "only" if _has(t, "only", "nothing but") else "more"}
    # Mood words count as a request, not a title ("play Dark Horse" stays a track request).
    mood_ctx = r"(?:something|more|go|get|make it|keep it|bit|little|vibe|feel|mood)"
    if _has(t, "darker", "deeper", "moodier", "sadder", "in my feels") or re.search(
            rf"\b{mood_ctx}\s+(?:\w+\s+)?(?:dark|moody|sad|emotional|deep)\b", t):
        return {"action": "steer", "mood": "dark"}
    if _has(t, "brighter", "happier", "more uplifting", "feel good", "feel-good", "cheer it up") or re.search(
            rf"\b{mood_ctx}\s+(?:\w+\s+)?(?:happy|bright|uplifting|sunny|cheerful)\b", t):
        return {"action": "steer", "mood": "bright"}
    if _has(t, "faster", "speed it up", "speed up", "tempo up", "up the tempo", "bpm up", "quicker"):
        return {"action": "steer", "tempo": "up"}
    if _has(t, "slower", "tempo down", "lower the tempo", "bpm down"):
        return {"action": "steer", "tempo": "down"}
    if _has(t, "anything goes", "back to normal", "your choice", "you pick", "you choose", "clear requests",
            "reset requests", "play anything", "dealer's choice", "do your thing"):
        return {"action": "steer_clear"}
    if _has(t, "what's next", "whats next", "what is next", "what's coming", "what is coming", "next up",
            "what are you playing next", "what will you play next"):
        return {"action": "whats_next"}
    if _has(t, "why this", "why did you play", "why did you pick", "why that", "why this song", "why this track",
            "why did you choose"):
        return {"action": "why_this"}
    if _has(t, "recap", "set summary", "sum up the set", "how's the set", "hows the set", "how has the set been",
            "what have we played", "what did we play", "set so far"):
        return {"action": "recap"}
    if _has(t, "how long", "how many tracks", "how many songs"):
        return {"action": "set_time"}
    if _has(t, "i love this", "love this", "this is fire", "this slaps", "banger", "what a tune", "great song",
            "great track", "i like this", "this is hard", "good song"):
        if current and not _has(t, "turn up", "louder"):
            return {"action": "love", "track_id": current.get("id"), "title": current.get("title") or "this one",
                    "artist": current.get("artist") or ""}
    return None


CROWD_READ = [
    "Two {genre} skips{c}. Heard you, moving on from {genre}.",
    "Okay{c}, {genre} isn't landing right now. Switching lanes.",
    "Reading the room{c}: less {genre}, more of what you're feeling.",
]


def crowd_read_line(genre: str, listener: str = "", rng: random.Random | None = None) -> str:
    return (rng or random).choice(CROWD_READ).format(genre=genre, c=f", {listener}" if listener else "")


def reply(cmd: dict[str, Any], listener: str = "", rng: random.Random | None = None) -> str:
    """NQ DJ's spoken answer to a command."""
    key = cmd["action"]
    if key == "steer":
        key = ("steer_" + {"less": "less"}.get(cmd.get("mode") or "", "more")) if cmd.get("genre") else \
            ("steer_" + cmd["mood"]) if cmd.get("mood") else ("steer_" + cmd.get("tempo", "up"))
    elif key == "whats_next" and not cmd.get("title"):
        key = "nothing_next"
    pick = (rng or random).choice(REPLIES.get(key, REPLIES["unknown"]))
    artist = spoken_artist(cmd.get("artist"))
    return pick.format(
        c=f", {listener}" if listener else "",
        title=spoken_title(cmd.get("title")) or "that one", by=f" by {artist}" if artist else "", name=cmd.get("name", listener),
        query=_as_name(cmd.get("query", "that")), vibe_line=VIBE_LINES.get(cmd.get("vibe", ""), "On it"),
        shape=cmd.get("shape", "auto"), mode=cmd.get("mode", "auto"), mix_style=cmd.get("mix_style", "sample"),
        genre=cmd.get("genre", "that"), reason=cmd.get("reason") or "it fit the key, the tempo and the energy",
        minutes=cmd.get("minutes", 0), played=cmd.get("played", 0), recap=cmd.get("text") or "Nothing to recap yet, we are just getting started.",
        album=cmd.get("album", "that album"), album_mode=cmd.get("mode", "purist"),
        tuner=cmd.get("tuner", "balanced").replace("_", " "), persona=cmd.get("persona", "auto").replace("_", " "),
    )
