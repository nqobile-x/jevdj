"""The MC's own book of lines: written by hand, filled with checked facts, never the same one twice in a row.

Each entry is (delivery, line). Fields: {artist} {title} {album} {name}. A line is only picked when the
DJ really has every field in it, so nothing here can claim an album or a name that is not known.
"""

from __future__ import annotations

import random
import re
from collections import deque
from string import Formatter

LOUD = [
    ("hyped", "Ayyy, that's {artist}! Straight off {album}. Shabang!"),
    ("hyped", "{artist}! {artist}! Don't stand there, move!"),
    ("excited", "Oh, we're doing this one? {title}. Okay. Okay!"),
    ("hyped", "If you know this one, make some noise. {artist}!"),
    ("excited", "Hold on, hold on. {title}! Turn that up."),
    ("playful", "You know who this is. Don't make me say it. Okay fine, it's {artist}."),
    ("hyped", "Hands. Let me see hands. This is {title}!"),
    ("excited", "{artist}, off {album}. I've been waiting all set to play this."),
    ("hyped", "Nobody sit down. Nobody. {artist}!"),
    ("playful", "I was going to save this one. I lied. {title}!"),
    ("excited", "Whoever asked for {artist}, I heard you. Let's go!"),
    ("hyped", "Big one. Big one! {artist}, {title}."),
    ("playful", "{name}, if you're sitting down right now, we need to talk. {artist}!"),
    ("hyped", "Wheel it, load it, here it is. {title}!"),
    ("excited", "That's {album} right there. That's {artist}. Come on!"),
]
MID = [
    ("cool", "{artist}. {album}. That's it, that's the announcement."),
    ("playful", "Tell me you don't know this one and I'll know you're lying. {artist}."),
    ("cool", "Quick one for the people who actually listen. {title}, {artist}."),
    ("warm", "This is {artist}. I play this one for me, but you can stay."),
    ("playful", "Somebody's about to text their ex. {artist}, {title}."),
    ("cool", "Yeah. {artist}. I'll leave that there."),
    ("warm", "Go back and play the whole {album} after this. Trust me. {artist}."),
    ("playful", "Don't Shazam it, I'll just tell you. {title}, by {artist}."),
    ("cool", "Alright, new page. {artist}."),
    ("warm", "Say hello to {artist}. {title}. Good one, this."),
    ("playful", "{name}, I picked this with you in mind. Don't let me down. {title}."),
    ("cool", "You heard that switch? That's {artist} walking in."),
    ("warm", "Off {album}, this one. {artist}. Still holds up."),
    ("playful", "If you're washing dishes, use the spoon as a mic. {artist}!"),
    ("cool", "{title}. Give it eight bars, then talk to me."),
    ("warm", "Been a minute since I played {artist}. My fault. Here."),
]
QUIET = [
    ("low and slow", "Mm. {artist}. I'm not even going to talk over this one."),
    ("laid back", "This is off {album}. If you know, you're already gone."),
    ("warm", "Okay. Phones down for {artist}, please and thank you."),
    ("low and slow", "{title}. Yeah. Just this for a while."),
    ("laid back", "No rush. {artist}. We've got time."),
    ("warm", "Whoever you're thinking about, this one's about them too. {artist}."),
    ("smooth", "Slowing it down. That's {artist}, {title}."),
    ("low and slow", "Shh. Listen to how {artist} comes in."),
    ("laid back", "{album}. {artist}. Say less."),
    ("warm", "{name}, sit with this one for a second. It's {artist}."),
    ("smooth", "I'll be quiet now. {title}."),
]
# Extra lines for a scene, used only for music from that scene.
SCENES: dict[str, list[tuple[str, str]]] = {
    "mzansi": [
        ("cool", "Yoh. {artist}. Wait for that log drum."),
        ("hyped", "Haibo! {title}! Who gave me this song?"),
        ("playful", "Somebody's aunty is about to take over the dance floor. {artist}!"),
        ("hyped", "Mzansi, stand up! {artist}!"),
        ("playful", "Eish, my neighbours are going to call again. {title}."),
        ("cool", "Sho. {artist} doesn't miss, hey."),
        ("excited", "Aweh! {title}! You already know the moves."),
        ("warm", "Straight from home, this one. {artist}, {title}."),
    ],
    "gqom": [
        ("hyped", "Durban, talk to them! {artist}!"),
        ("cool", "Yoh. This one's heavy. {title}."),
        ("excited", "Haibo, mind the speakers! {artist}!"),
    ],
    "rap": [
        ("cool", "Bars. Just bars. {artist}."),
        ("hyped", "{artist} on the mic, so I'll get off mine. {title}!"),
        ("playful", "Rap along, but if you miss a word I'm telling everybody. {title}."),
        ("cool", "{artist}. Listen to what they're actually saying on this."),
    ],
    "house": [
        ("cool", "Heads down for this one. {title}."),
        ("smooth", "I'm going to let this one roll. {artist}."),
        ("warm", "Eyes closed, two-step. {artist}."),
    ],
    "afro": [
        ("hyped", "Lagos to London to Joburg, this one's for everybody. {artist}!"),
        ("playful", "Waist is not optional on this one. {title}."),
        ("cool", "{artist}. Easy money."),
    ],
    "caribbean": [
        ("hyped", "Pull up! {artist}! Pull up!"),
        ("cool", "Bassline first, questions later. {title}."),
    ],
    "rnb": [
        ("smooth", "Sing it if you've got the range. {artist}."),
        ("playful", "Everybody's a singer for the next three minutes. {title}."),
        ("low and slow", "It's {artist}. You know what time it is."),
    ],
}
SCENE_OF = {
    "amapiano": "mzansi", "kwaito": "mzansi", "lekompo": "mzansi", "maskandi": "mzansi", "gqom": "gqom",
    "hip hop": "rap", "phonk": "rap", "house": "house", "deep house": "house", "afro house": "house",
    "techno": "house", "tech house": "house", "melodic": "house", "3-step": "mzansi", "afrobeats": "afro",
    "highlife": "afro", "dancehall": "caribbean", "reggae": "caribbean", "soca": "caribbean",
    "r&b": "rnb", "soul & funk": "rnb",
}
INTRO = [
    ("warm", "You made it, {name}. NQ DJ here. Let's start with {artist}."),
    ("warm", "Hey. NQ DJ. No speech, just music. {artist}, {title}."),
    ("playful", "Alright, NQ DJ is on, so whatever you were doing, stop. This is {artist}."),
    ("cool", "NQ DJ. First one's {title}, by {artist}. Then we'll see where you take me."),
    ("playful", "{name}! There you are. NQ DJ. I started without you. {artist}."),
]
SWITCH = [
    ("playful", "You asked for different, I've got different. {artist}."),
    ("cool", "Okay, scrap that. New plan. {title}."),
    ("playful", "Fine, {name}, have it your way. {artist}."),
    ("excited", "Hard left! {artist}, {title}!"),
    ("cool", "Say no more. {artist}."),
]


def _fits(line: str, facts: dict[str, str]) -> bool:
    return all(facts.get(field) for _, field, _, _ in Formatter().parse(line) if field)


def pick(facts: dict[str, str], *, feel: str = "mid", family: str | None = None, mode: str = "next",
         used: deque[str] | None = None, rng: random.Random | None = None) -> tuple[str, str] | None:
    """(delivery, line) for this moment, or None when nothing is known about the song. Remembers what it used."""
    rng = rng or random.Random()
    if mode in ("intro", "switch"):
        pool = list(INTRO if mode == "intro" else SWITCH)
    else:
        scene = SCENES.get(SCENE_OF.get(family or "", ""), [])
        calm = {"low and slow", "smooth", "laid back", "warm"}
        scene = [e for e in scene if (e[0] in calm) == (feel == "quiet")] if feel == "quiet" else \
            [e for e in scene if feel == "loud" or e[0] not in ("hyped", "excited")]
        pool = {"loud": LOUD, "quiet": QUIET}.get(feel, MID) + scene * 2  # the scene's own lines come up more
    pool = [e for e in pool if _fits(e[1], facts)]
    if not pool:
        return None
    fresh = [e for e in pool if used is None or e[1] not in used] or pool
    how, line = rng.choice(fresh)
    if used is not None:
        used.append(line)
    text = re.sub(r"([!?])\.", r"\1", line.format(**facts))  # a title that ends in ! or ?
    return how, text


def claims_only_facts(text: str, facts: dict[str, str], listener: str) -> bool:
    """A line somebody else wrote: every name in it must be one we gave them.

    Capitalised words that do not open a sentence are names. If one is not part of the known facts, the
    line is making something up (a wrong album is the usual one)."""
    known = " ".join([*facts.values(), listener, "NQ DJ FM I I'm I'll I've I'd Joburg Mzansi Yoh Haibo Aweh Eish Sho Okay"])
    known_words = {re.sub(r"[^a-z0-9]", "", w.lower()) for w in re.split(r"[\s-]+", known)}
    if not facts.get("album") and re.search(r"\b(?:off|album|record called)\b", text, re.I):
        return False
    for sentence in re.split(r"(?<=[.!?:])\s+", text):
        for word in re.split(r"[\s-]+", sentence)[1:]:
            bare = re.sub(r"[^A-Za-z0-9']", "", word)
            key = re.sub(r"[^a-z0-9]", "", re.sub(r"'s$", "", bare.lower()))
            if bare[:1].isupper() and key and key not in known_words:
                return False
    return True
