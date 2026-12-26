"""Genre craft: how the world's best DJs mix each style, as data the brain can use.

Every genre family carries the habits that working DJs share for it (sources: Pioneer DJ,
Digital DJ Tips, DJ TechTools and genre guides, summarised in docs/GENRE_PLAYBOOK.md):

- kind: "club" tracks are built to be mixed (long drum-led intros and outros, long blends),
  "melodic" tracks live on the breakdown (long blends, key matters most), "bass" tracks are
  arranged around the drop (short, punchy, 16-bar phrases, double drops), "song" tracks are
  vocal-led records with little or no DJ intro (short blends, cuts, echo outs).
- tempo: the native BPM range, so half/double-time detection folds to the right octave.
- phrase: bars per phrase. Changes land on phrase boundaries.
- blend_bars: a typical long blend for the style.
- harmonic: 0..1, how loud a key clash is in this style (trance 0.95, gqom 0.3).
- signature: the moves DJs reach for first in this style, best first.
- bass: the low-end element that gets swapped (only one bassline at a time).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

Track = dict[str, Any]


@dataclass(frozen=True)
class GenreProfile:
    family: str
    kind: str
    tempo: tuple[float, float]
    phrase: int
    blend_bars: int
    harmonic: float
    signature: tuple[str, ...]
    bass: str
    tip: str
    keep_intro: bool = False  # the intro is part of the song (maskandi's izihlabo guitar): never skip it


PROFILES: dict[str, GenreProfile] = {p.family: p for p in (
    GenreProfile("amapiano", "club", (104, 118), 8, 32, 0.7,
                 ("log_drum_swap", "long_blend", "smart_transition", "smart_fade"), "log drum",
                 "swap the log drums like basslines, one at a time, over 16-32 bars; never stack two vocal leads; "
                 "keep it 110-116 BPM and don't pitch it up - the aim is not to sweat"),
    GenreProfile("3-step", "club", (114, 126), 8, 16, 0.5,
                 ("log_drum_swap", "long_blend", "chop", "loop_roll"), "log drum",
                 "percussion-led: shorter 16-bar blends, swap the bass on the phrase, chops land well"),
    GenreProfile("afro house", "club", (117, 127), 8, 32, 0.7,
                 ("long_blend", "log_drum_swap", "filter_fade", "smart_fade"), "sub",
                 "hypnotic 32-bar blends, percussion layers sit well together, bass swap on the phrase"),
    GenreProfile("deep house", "club", (114, 126), 8, 64, 0.8,
                 ("long_blend", "smart_fade", "filter_fade", "wash_out"), "sub",
                 "patient 32-64 bar blends with a gradual bass swap; pads and vocals make key clashes obvious"),
    GenreProfile("house", "club", (118, 130), 8, 32, 0.65,
                 ("long_blend", "filter_fade", "smart_transition", "loop_roll"), "bassline",
                 "16-32 bar blends, bass swap on the phrase, keep one bassline at a time"),
    GenreProfile("tech house", "club", (122, 130), 8, 16, 0.45,
                 ("long_blend", "loop_roll", "quick_cut", "filter_fade"), "bassline",
                 "the groove is sacred: only mix once the drop has landed, tight 16-bar blends, quick cuts on the phrase, "
                 "short vocal loops and echo outs on the vocals"),
    GenreProfile("techno", "club", (125, 150), 16, 64, 0.35,
                 ("long_blend", "filter_fade", "wash_out", "loop_roll"), "kick",
                 "long hypnotic layered blends on 16-bar phrases, filters and FX for flair; texture over key"),
    GenreProfile("gqom", "club", (118, 132), 8, 16, 0.3,
                 ("quick_cut", "chop", "loop_roll", "double_drop"), "kick",
                 "raw and broken: hard cuts and chops on the phrase, double up the drops at peak time"),
    GenreProfile("kwaito", "club", (95, 118), 8, 16, 0.5,
                 ("long_blend", "chop", "echo_out", "quick_cut"), "bassline",
                 "slowed-down house swing: 16-bar blends or a chop on the hook"),
    GenreProfile("melodic", "melodic", (120, 145), 16, 64, 0.95,
                 ("long_blend", "breakdown_bridge", "filter_fade", "smart_fade", "wash_out"), "sub",
                 "mix on the breakdown so the incoming drop lands as one moment; never cut a breakdown short; key is essential"),
    GenreProfile("drum & bass", "bass", (160, 185), 16, 16, 0.5,
                 ("double_drop", "quick_cut", "long_blend", "echo_out"), "reese",
                 "16-bar phrases, line the drops up for a double drop, one bassline at a time, rewind when the crowd earns it"),
    GenreProfile("dubstep", "bass", (135, 152), 16, 8, 0.5,
                 ("quick_cut", "double_drop", "echo_out", "rewind"), "sub",
                 "half-time feel: build tension and land the next drop hard, short decisive mixes"),
    GenreProfile("big room", "bass", (124, 134), 16, 16, 0.7,
                 ("double_drop", "loop_roll", "quick_cut", "tease"), "kick",
                 "drop to drop: time the incoming drop to the outgoing build, FX risers, double drops"),
    GenreProfile("hip hop", "song", (60, 115), 8, 8, 0.25,
                 ("quick_cut", "echo_out", "chop", "word_play", "brake"), "808",
                 "song-based: play a verse, let the hook land, then cut on the one into the next record's first vocal or hook; "
                 "echo out for tempo jumps, loop a bar to set up a drop, key barely matters on a cut"),
    GenreProfile("r&b", "song", (58, 112), 8, 8, 0.6,
                 ("echo_out", "smart_fade", "loop_out", "word_play", "filter_fade"), "808",
                 "smooth vocal records: echo out the last line, loop a short outro if needed, bring the next one in on its first vocal or hook, "
                 "short blends only over the instrumental bits"),
    GenreProfile("afrobeats", "song", (90, 118), 8, 16, 0.5,
                 ("smart_transition", "echo_out", "loop_out", "chop", "quick_cut"), "bassline",
                 "vocal-led party records: 8-16 bar blends over the drum intro, echo out the hook, don't layer two singers, "
                 "cuts land on the next record's first vocal"),
    GenreProfile("dancehall", "song", (85, 115), 8, 8, 0.4,
                 ("quick_cut", "rewind", "echo_out", "chop"), "bassline",
                 "sound-system and dembow culture: quick cuts, drop-mixing on the one, reloads and rewinds on the hook"),
    GenreProfile("uk garage", "club", (128, 140), 8, 16, 0.6,
                 ("quick_cut", "chop", "long_blend", "echo_out"), "sub",
                 "shuffled 2-step swing: 16-bar blends on the phrase, cut on the vocal hooks, keep the skippy hats locked"),
    GenreProfile("baile funk", "song", (125, 150), 8, 8, 0.25,
                 ("quick_cut", "chop", "echo_out", "rewind"), "808",
                 "tamborzao rhythm and MC chants: fast cuts and chops on the hook, key barely matters"),
    GenreProfile("latin", "song", (85, 130), 8, 8, 0.55,
                 ("quick_cut", "echo_out", "smart_fade", "filter_fade"), "bassline",
                 "salsa, bachata, cumbia and latin pop: let the coro land, cut or echo out at the end of it, "
                 "keep the clave feel - never blend two different clave patterns for long"),
    GenreProfile("soul & funk", "song", (85, 125), 8, 8, 0.65,
                 ("smart_fade", "echo_out", "loop_out", "quick_cut", "filter_fade"), "bassline",
                 "live drummers drift: short overlaps, loop a tight 2-4 bar groove if the outro is short, cut on the one at the end of the chorus"),
    GenreProfile("rock", "song", (80, 180), 8, 4, 0.7,
                 ("quick_cut", "echo_out", "smart_fade", "brake"), "bassline",
                 "live-band records with no DJ intro: cut on the one after the chorus or echo out the last chord, "
                 "no long beat blends"),
    GenreProfile("jazz", "song", (60, 200), 8, 4, 0.85,
                 ("smart_fade", "echo_out", "wash_out", "filter_fade"), "bassline",
                 "swing and live tempo: fade between tunes at the end of a chorus or solo, never force a beat blend"),
    GenreProfile("gospel", "song", (60, 140), 8, 8, 0.75,
                 ("smart_fade", "echo_out", "quick_cut", "filter_fade"), "bassline",
                 "choir and keys carry it: let the last chorus ring out with an echo, bring the next in on its first vocal"),
    GenreProfile("country", "song", (70, 140), 8, 4, 0.7,
                 ("quick_cut", "echo_out", "smart_fade", "filter_fade"), "bassline",
                 "story songs: play through the chorus, cut or echo out at its end, short overlaps only"),
    GenreProfile("pop", "song", (88, 132), 8, 8, 0.7,
                 ("echo_out", "quick_cut", "loop_out", "smart_fade", "word_play"), "bassline",
                 "radio records with short intros: cut from the end of the chorus into the next verse or hook, keep overlaps short"),
    GenreProfile("jersey club", "club", (130, 146), 8, 8, 0.35,
                 ("chop", "quick_cut", "loop_roll", "echo_out"), "kick",
                 "triplet kick patterns and bed-squeak phrasing: tight 4-8 bar chops, vocal stabs, fast high-energy cuts"),
    GenreProfile("phonk", "bass", (115, 145), 8, 8, 0.35,
                 ("quick_cut", "brake", "chop", "echo_out"), "808",
                 "memphis and drift cowbell drops: sharp phrase cuts, vinyl brakes, heavy 808 impact on the one"),
    GenreProfile("lo-fi", "song", (68, 96), 8, 8, 0.75,
                 ("smart_fade", "wash_out", "echo_out", "loop_out"), "sub",
                 "warm unhurried dusty beats: gentle fades, reverb washes, zero jarring cuts"),
    GenreProfile("ambient", "melodic", (60, 110), 16, 16, 0.9,
                 ("wash_out", "smart_fade", "filter_fade"), "pad",
                 "beatless textures and drones: long harmonic reverb overlaps, never force a beat blend"),
    GenreProfile("disco", "club", (110, 128), 8, 16, 0.7,
                 ("long_blend", "filter_fade", "loop_out", "smart_fade"), "bassline",
                 "live-drummer swing with lush strings: 16-bar phrase blends, watch vocal and string pockets"),
    GenreProfile("psytrance", "melodic", (136, 152), 16, 32, 0.85,
                 ("long_blend", "breakdown_bridge", "filter_fade"), "rolling bass",
                 "locked 16-bar rolling bass swaps and breakdown bridges; keep one rolling bassline at a time"),
    GenreProfile("desi", "song", (90, 132), 8, 8, 0.55,
                 ("quick_cut", "chop", "echo_out", "word_play"), "dhol",
                 "dhol rhythm and bollywood/bhangra hooks: cut cleanly after the chorus or chop on the dhol break"),
    GenreProfile("arabic", "song", (95, 132), 8, 8, 0.55,
                 ("quick_cut", "echo_out", "filter_fade", "loop_out"), "darbuka",
                 "darbuka and maqam phrasing: respect vocal ornamentation, cut on the percussion break"),
    GenreProfile("hardstyle", "bass", (145, 162), 16, 16, 0.6,
                 ("double_drop", "quick_cut", "long_blend", "echo_out"), "kick",
                 "kick-led at 150-160 BPM: swap the kicks on the 16-bar phrase, never stack two distorted kicks, "
                 "land the next drop on the outgoing climax"),
    GenreProfile("maskandi", "song", (90, 160), 8, 4, 0.7,
                 ("smart_fade", "echo_out", "quick_cut", "filter_fade"), "bassline",
                 "Zulu guitar story songs that open on an izihlabo guitar intro: let the intro play, "
                 "cut or echo out at the end of a verse, never force a beat blend on live guitar",
                 keep_intro=True),
    GenreProfile("classical", "song", (55, 180), 8, 4, 0.9,
                 ("smart_fade", "wash_out", "echo_out"), "strings",
                 "orchestral dynamics and rubato tempo: fade gently at natural phrase endings, never beat-blend"),
    # --- around the world ---
    GenreProfile("reggae", "song", (65, 100), 8, 8, 0.6,
                 ("echo_out", "rewind", "quick_cut", "smart_fade"), "bassline",
                 "one-drop and roots: let the bassline breathe, dub the last line out with an echo, rewind the big tune"),
    GenreProfile("reggaeton", "song", (85, 105), 8, 8, 0.4,
                 ("quick_cut", "chop", "echo_out", "rewind"), "808",
                 "dembow drums match from song to song: cut on the one into the next hook, chop the dembow to tease"),
    GenreProfile("soca", "song", (110, 165), 8, 8, 0.4,
                 ("quick_cut", "chop", "rewind", "echo_out"), "bassline",
                 "carnival energy: quick cuts from hook to hook, never let the road go quiet"),
    GenreProfile("cumbia", "song", (80, 112), 8, 8, 0.55,
                 ("quick_cut", "smart_fade", "echo_out", "loop_out"), "bassline",
                 "the guacharaca shuffle carries it: swap on the phrase, short overlaps on the percussion"),
    GenreProfile("brazilian", "song", (75, 140), 8, 8, 0.65,
                 ("smart_fade", "echo_out", "quick_cut", "loop_out"), "bassline",
                 "samba, pagode, forro, sertanejo: live percussion drifts, so fade or cut at the end of the refrain"),
    GenreProfile("regional mexican", "song", (80, 170), 8, 4, 0.6,
                 ("quick_cut", "echo_out", "smart_fade", "brake"), "tuba",
                 "corridos, banda, norteno: story songs in 3 and 4, cut after the last line, no beat blends"),
    GenreProfile("highlife", "song", (95, 130), 8, 8, 0.65,
                 ("smart_fade", "echo_out", "loop_out", "quick_cut"), "bassline",
                 "rolling guitars and horns: loop a clean guitar bar, bring the next groove in over the percussion"),
    GenreProfile("soukous", "song", (105, 145), 8, 8, 0.65,
                 ("smart_fade", "loop_out", "quick_cut", "echo_out"), "bassline",
                 "wait for the sebene: the fast guitar section is the dance floor, mix on it, never before it"),
    GenreProfile("kizomba", "song", (78, 105), 8, 16, 0.75,
                 ("smart_fade", "filter_fade", "echo_out", "loop_out"), "sub",
                 "slow close dancing: long gentle fades, keep the key and the tempo steady for the couples"),
    GenreProfile("kuduro", "club", (125, 145), 8, 8, 0.3,
                 ("quick_cut", "chop", "loop_roll", "double_drop"), "kick",
                 "raw Luanda and Lisbon drums: fast cuts and chops, stack the percussion, key barely matters"),
    GenreProfile("coupe decale", "song", (110, 150), 8, 8, 0.4,
                 ("quick_cut", "chop", "echo_out", "rewind"), "bassline",
                 "Abidjan party drums and shout-outs: cut on the one, chop the animation, keep it moving"),
    GenreProfile("gengetone", "song", (85, 110), 8, 8, 0.35,
                 ("quick_cut", "chop", "rewind", "echo_out"), "808",
                 "Nairobi street anthems: hook to hook cuts, the crowd wants the chorus"),
    GenreProfile("singeli", "club", (175, 220), 8, 8, 0.25,
                 ("quick_cut", "chop", "loop_roll", "double_drop"), "kick",
                 "Dar es Salaam at 200 BPM: tight loops and hard cuts, never a long blend"),
    GenreProfile("lekompo", "club", (104, 122), 8, 16, 0.5,
                 ("log_drum_swap", "chop", "long_blend", "quick_cut"), "log drum",
                 "Limpopo bounce: swap the bass on the phrase over 8-16 bars, chop the chant to lift it"),
    GenreProfile("shangaan electro", "club", (165, 190), 8, 8, 0.35,
                 ("quick_cut", "chop", "loop_roll", "echo_out"), "marimba",
                 "fast Tsonga marimbas and chants: short loops, cuts on the phrase"),
    GenreProfile("mbaqanga", "song", (95, 150), 8, 8, 0.7,
                 ("smart_fade", "echo_out", "quick_cut", "filter_fade"), "bassline",
                 "township jive with a live band: fade or cut at the end of the chorus, leave the bass runs alone"),
    GenreProfile("sungura", "song", (110, 160), 8, 4, 0.7,
                 ("smart_fade", "quick_cut", "echo_out", "loop_out"), "bassline",
                 "Zimbabwean guitar conversations: let the guitars finish their line, then cut or fade"),
    GenreProfile("mbalax", "song", (95, 150), 8, 4, 0.55,
                 ("quick_cut", "echo_out", "smart_fade", "chop"), "bassline",
                 "sabar drums play across the beat: never layer two of them, cut on a drum break"),
    GenreProfile("rai", "song", (88, 130), 8, 8, 0.6,
                 ("echo_out", "quick_cut", "filter_fade", "smart_fade"), "darbuka",
                 "rai, chaabi and gnawa: the voice bends between notes, so echo out before the next singer"),
    GenreProfile("ethiopian", "song", (80, 150), 8, 4, 0.75,
                 ("smart_fade", "echo_out", "quick_cut", "wash_out"), "bassline",
                 "pentatonic horns and a rolling 6/8: fade on the end of a phrase, no beat blend into 4/4"),
    GenreProfile("flamenco", "song", (80, 190), 8, 4, 0.8,
                 ("smart_fade", "echo_out", "wash_out", "quick_cut"), "guitar",
                 "12-beat compas and live clapping: let the cadence resolve, then fade"),
    GenreProfile("balkan", "song", (90, 165), 8, 8, 0.55,
                 ("quick_cut", "echo_out", "chop", "brake"), "tuba",
                 "brass and odd meters: cut on the one after a brass hit, never blend a 7/8 with a 4/4"),
    GenreProfile("turkish", "song", (80, 132), 8, 8, 0.6,
                 ("echo_out", "quick_cut", "filter_fade", "smart_fade"), "darbuka",
                 "microtonal strings and voices clash fast: echo out, cut on the percussion break"),
    GenreProfile("persian", "song", (85, 135), 8, 8, 0.6,
                 ("quick_cut", "echo_out", "smart_fade", "filter_fade"), "bassline",
                 "6/8 dance records: stay in 6/8 for a run of songs, cut at the end of the chorus"),
    GenreProfile("greek", "song", (75, 135), 8, 4, 0.65,
                 ("echo_out", "smart_fade", "quick_cut", "filter_fade"), "bassline",
                 "bouzouki and laiko: let the last line ring, bring the next intro in clean"),
    GenreProfile("k-pop", "song", (85, 140), 8, 8, 0.6,
                 ("quick_cut", "echo_out", "word_play", "chop"), "808",
                 "songs change section every 8 bars: cut from the last chorus into the next pre-chorus or dance break"),
    GenreProfile("j-pop", "song", (85, 180), 8, 4, 0.75,
                 ("quick_cut", "echo_out", "smart_fade", "loop_out"), "bassline",
                 "busy chords and key changes: check the key at the end of the song, short overlaps, cut after the chorus"),
    GenreProfile("c-pop", "song", (65, 135), 8, 8, 0.75,
                 ("smart_fade", "echo_out", "quick_cut", "wash_out"), "bassline",
                 "big ballads and dance pop: let the last chorus finish, fade into a clean intro"),
    GenreProfile("dangdut", "song", (85, 145), 8, 8, 0.5,
                 ("quick_cut", "echo_out", "chop", "smart_fade"), "gendang",
                 "koplo drums drive the floor: cut on the drum fill, keep the gendang rolling"),
    GenreProfile("vinahouse", "club", (128, 145), 8, 16, 0.4,
                 ("quick_cut", "double_drop", "loop_roll", "long_blend"), "kick",
                 "bouncy offbeat bass: drop to drop on the phrase, roll the build, one bass at a time"),
    GenreProfile("blues", "song", (55, 140), 12, 4, 0.7,
                 ("smart_fade", "echo_out", "quick_cut", "wash_out"), "bassline",
                 "12-bar form, not 8: wait for the turnaround, then fade or cut on the one"),
    GenreProfile("metal", "song", (80, 210), 8, 4, 0.55,
                 ("quick_cut", "brake", "echo_out", "smart_fade"), "guitar",
                 "wall-to-wall guitars never layer: hard cut after the last riff or brake it to silence"),
    GenreProfile("synthwave", "club", (80, 124), 8, 16, 0.8,
                 ("long_blend", "filter_fade", "smart_fade", "wash_out"), "synth bass",
                 "steady machine drums and wide pads: 16-bar filtered blends in key, wash the pads out"),
    GenreProfile("breakbeat", "club", (120, 145), 8, 16, 0.45,
                 ("chop", "long_blend", "quick_cut", "loop_roll"), "sub",
                 "chop the breaks: loop two bars, bring the next break in on the phrase, one bassline at a time"),
    GenreProfile("trip hop", "song", (65, 105), 8, 8, 0.7,
                 ("smart_fade", "wash_out", "echo_out", "loop_out"), "sub",
                 "smoky and slow: loop the drums, wash the vocal away, never rush the change"),
    GenreProfile("eurodance", "club", (125, 158), 8, 16, 0.65,
                 ("quick_cut", "long_blend", "loop_roll", "double_drop"), "bassline",
                 "riff, verse, chorus: mix riff to riff on the phrase, cut into the hook everybody knows"),
    GenreProfile("gabber", "bass", (155, 200), 16, 16, 0.3,
                 ("quick_cut", "double_drop", "loop_roll", "long_blend"), "kick",
                 "distorted kicks fill everything: swap kicks on the 16, never stack two"),
    GenreProfile("footwork", "club", (150, 168), 8, 8, 0.35,
                 ("chop", "quick_cut", "loop_roll", "double_drop"), "808",
                 "Chicago juke at 160: chop the samples, cut every 8, leave gaps for the dancers"),
    GenreProfile("celtic", "song", (80, 200), 8, 4, 0.8,
                 ("smart_fade", "echo_out", "quick_cut", "filter_fade"), "bodhran",
                 "jigs and reels turn every 8 bars: finish the turn, then fade or cut on the one"),
)}

# Aliases matched as whole words against the genre tag, longest first, so "melodic techno"
# wins over "techno" and "afro house" over "house".
_ALIASES: dict[str, tuple[str, ...]] = {
    "amapiano": ("amapiano", "ama piano", "private school piano", "sgija", "yanos"),
    "3-step": ("3-step", "3 step", "three step", "3step"),
    "afro house": ("afro house", "afrohouse", "afro-house", "afro tech", "afro-tech", "afrotech"),
    "deep house": ("deep house", "deep-house", "soulful house"),
    "tech house": ("tech house", "tech-house", "minimal"),
    "techno": ("techno", "hard techno", "industrial techno", "peak time techno"),
    "gqom": ("gqom", "bacardi", "sgubhu"),
    "kwaito": ("kwaito",),
    "melodic": ("trance", "progressive house", "progressive trance", "melodic techno", "melodic house",
                "uplifting"),
    "drum & bass": ("drum & bass", "drum and bass", "drum n bass", "drum'n'bass", "drumnbass", "dnb", "d&b",
                    "jungle", "liquid funk", "neurofunk"),
    "dubstep": ("dubstep", "riddim", "bass music", "brostep"),
    "big room": ("big room", "edm", "electro house"),
    "hip hop": ("hip hop", "hip-hop", "hiphop", "rap", "drill", "trap", "boom bap", "grime", "motswako"),
    "r&b": ("r&b", "rnb", "r'n'b", "r and b", "rhythm and blues", "neo soul", "neo-soul"),
    "afrobeats": ("afrobeats", "afrobeat", "afropop", "afro pop", "afro-pop", "afro fusion", "afro-fusion", "afroswing",
                  "alte", "bongo flava"),
    "dancehall": ("dancehall", "ragga", "bashment", "shatta"),
    "pop": ("pop", "dance pop", "dance-pop", "electropop", "synth pop", "synthpop"),
    "uk garage": ("uk garage", "ukg", "2-step", "2 step", "speed garage", "bassline house"),
    "baile funk": ("baile funk", "funk carioca", "brazilian funk", "funk brasileiro", "phonk brasileiro"),
    "latin": ("latin", "salsa", "bachata", "merengue", "latin pop", "tango", "son cubano", "timba", "mambo"),
    "soul & funk": ("soul", "funk", "motown", "boogie", "go-go"),
    "rock": ("rock", "indie", "alternative", "punk", "grunge", "emo", "classic rock", "hard rock"),
    "jazz": ("jazz", "swing", "bebop", "smooth jazz", "acid jazz", "big band"),
    "gospel": ("gospel", "worship", "praise", "christian"),
    "country": ("country", "bluegrass", "americana", "folk"),
    "house": ("house", "garage house", "funky house", "jackin"),
    "jersey club": ("jersey club", "jersey", "club jersey"),
    "phonk": ("phonk", "drift phonk", "memphis phonk", "brazilian phonk"),
    "lo-fi": ("lo-fi", "lofi", "lo fi", "chillhop", "chill beats"),
    "ambient": ("ambient", "drone", "new age", "soundscape", "downtempo"),
    "disco": ("disco", "nu disco", "nu-disco", "boogie disco", "italo disco"),
    "psytrance": ("psytrance", "psy-trance", "psy trance", "goa", "full-on"),
    "desi": ("bhangra", "bollywood", "desi", "punjabi", "hindi pop", "tamil", "telugu", "kollywood", "tollywood", "qawwali", "bengali"),
    "arabic": ("arabic", "shaabi", "mahraganat", "khaleeji", "dabke"),
    "classical": ("classical", "orchestral", "soundtrack", "cinematic", "score"),
    "hardstyle": ("hardstyle", "rawstyle", "euphoric hardstyle", "hard dance"),
    "maskandi": ("maskandi", "maskanda", "umaskandi"),
    "reggae": ("reggae", "roots reggae", "dub reggae", "lovers rock", "rocksteady", "ska"),
    "reggaeton": ("reggaeton", "regueton", "reggaeton latino", "dembow", "perreo", "neoperreo"),
    "soca": ("soca", "calypso", "bouyon", "chutney soca"),
    "cumbia": ("cumbia", "cumbia villera", "vallenato", "champeta"),
    "brazilian": ("brazilian", "samba", "bossa nova", "pagode", "forro", "sertanejo", "mpb", "piseiro", "axe music"),
    "regional mexican": ("regional mexican", "regional mexicano", "corridos", "corridos tumbados", "banda", "norteno",
                         "mariachi", "ranchera"),
    "highlife": ("highlife", "hiplife", "palm wine music", "juju music"),
    "soukous": ("soukous", "ndombolo", "congolese rumba", "rumba congolaise", "lingala"),
    "kizomba": ("kizomba", "zouk", "tarraxinha", "tarraxo", "semba", "ghetto zouk"),
    "kuduro": ("kuduro", "batida", "afro portuguese"),
    "coupe decale": ("coupe decale", "coupé décalé", "coupe-decale", "zouglou", "biama"),
    "gengetone": ("gengetone", "genge", "arbantone", "kapuka", "kenyan drill"),
    "singeli": ("singeli",),
    "lekompo": ("lekompo", "bolobedu", "bolobedu house", "sepedi house", "ko mmino"),
    "shangaan electro": ("shangaan electro", "tsonga", "xitsonga", "tsonga disco", "xigaza"),
    "mbaqanga": ("mbaqanga", "mqashiyo", "township jive", "isicathamiya", "marabi", "kwela"),
    "sungura": ("sungura", "chimurenga", "zimdancehall", "jit music", "mbira"),
    "mbalax": ("mbalax", "sabar", "wassoulou", "desert blues", "tuareg"),
    "rai": ("rai", "raï", "chaabi", "gnawa", "maghreb"),
    "ethiopian": ("ethiopian", "ethio-jazz", "ethio jazz", "amharic", "tizita", "eritrean"),
    "flamenco": ("flamenco", "rumba flamenca", "bulerias", "sevillanas"),
    "balkan": ("balkan", "turbo folk", "turbofolk", "manele", "chalga", "balkan brass", "klezmer"),
    "turkish": ("turkish", "turkce pop", "arabesk", "anatolian rock", "turkish pop"),
    "persian": ("persian", "iranian", "persian pop", "bandari"),
    "greek": ("greek", "laiko", "laika", "rebetiko", "bouzouki"),
    "k-pop": ("k-pop", "kpop", "k pop", "korean pop", "k-r&b", "korean hip hop"),
    "j-pop": ("j-pop", "jpop", "j pop", "city pop", "japanese pop", "anime", "j-rock", "vocaloid"),
    "c-pop": ("c-pop", "cpop", "mandopop", "cantopop", "chinese pop"),
    "dangdut": ("dangdut", "koplo", "dangdut koplo", "funkot"),
    "vinahouse": ("vinahouse", "viet house", "v-pop", "vpop"),
    "blues": ("blues", "delta blues", "blues rock", "chicago blues"),
    "metal": ("metal", "heavy metal", "death metal", "black metal", "thrash", "metalcore", "nu metal", "deathcore"),
    "synthwave": ("synthwave", "retrowave", "outrun", "darksynth", "vaporwave"),
    "breakbeat": ("breakbeat", "breakbeats", "nu skool breaks", "big beat", "florida breaks"),
    "trip hop": ("trip hop", "trip-hop", "triphop"),
    "eurodance": ("eurodance", "eurobeat", "italodance", "hands up", "happy hardcore"),
    "gabber": ("gabber", "hardcore techno", "frenchcore", "speedcore", "uptempo hardcore"),
    "footwork": ("footwork", "chicago juke", "ghetto house", "juke"),
    "celtic": ("celtic", "irish folk", "irish", "scottish folk", "ceilidh"),
}
_PATTERNS: list[tuple[re.Pattern[str], str]] = sorted(
    ((re.compile(r"(?<![a-z0-9])" + re.escape(alias) + r"(?![a-z0-9])"), fam)
     for fam, aliases in _ALIASES.items() for alias in aliases),
    key=lambda p: -len(p[0].pattern),
)

DEFAULT_TEMPO = (85.0, 175.0)
FOLD_SLACK = 0.10  # a tagged track up to 10% outside its genre range keeps its detected tempo


def profile_for_genre(genre: str | None) -> GenreProfile | None:
    """Profile for a free-text genre tag ("Afro House", "Drum & Bass", "hip-hop/rap"), or None."""
    g = (genre or "").strip().lower()
    if not g:
        return None
    if g in PROFILES:
        return PROFILES[g]
    for pat, fam in _PATTERNS:
        if pat.search(g):
            return PROFILES[fam]
    return None


# Everyday words that name a genre in a request ("more rock") but not reliably in a song title
# ("Country Grammar" is rap, "Soul Sister" is pop): skipped when guessing a genre from a title.
TITLE_UNSAFE = frozenset({
    "soul", "funk", "praise", "christian", "worship", "country", "folk", "swing", "indie", "alternative", "emo",
    "latin", "banda", "rock", "metal", "punk", "pop", "house", "rap", "trap", "drill", "minimal", "jungle", "disco",
    "uplifting", "boogie", "tango", "samba", "edm", "reggae", "alte", "2 step", "2-step", "grime", "garage",
    "blues", "irish", "celtic", "greek", "turkish", "persian", "iranian", "brazilian", "ethiopian", "korean pop",
    "balkan", "anime", "rai", "juke", "outrun", "thrash", "hands up", "tamil", "bengali", "telugu", "tsonga", "ska",
    "mambo", "lingala", "maghreb", "ragga", "sabar", "tuareg", "genge", "batida", "swing", "banda", "biama",
    "score", "arabic", "classical", "ambient", "disco", "jersey", "downtempo", "soundtrack", "cinematic",
})
_TITLE_PATTERNS = [(p, f) for p, f in _PATTERNS
                   if p.pattern.replace("(?<![a-z0-9])", "").replace("(?![a-z0-9])", "").replace("\\", "")
                   not in TITLE_UNSAFE]


def genre_in_text(text: str, title: bool = False) -> str | None:
    """First genre family named anywhere in free text ("give me more amapiano" -> amapiano).
    title=True only trusts specific genre names (amapiano, drum & bass, reggaeton), not everyday words."""
    g = (text or "").lower()
    for pat, fam in (_TITLE_PATTERNS if title else _PATTERNS):
        if pat.search(g):
            return fam
    return None


def profile(t: Track | None) -> GenreProfile | None:
    """Profile from the track's genre tag. Titles are not used: 'Deep Purple' is not deep house."""
    if not t:
        return None
    return profile_for_genre(t.get("genre"))


def family(t: Track | None) -> str:
    p = profile(t)
    return p.family if p else ""


def fold_bpm(bpm: float, genre: str | None = None) -> float:
    """Fold a detected tempo into the genre's native octave (176 stays 176 for drum & bass,
    146 becomes 73 for trap-style hip hop). Unknown genres fold into 85-175."""
    if bpm <= 0:
        return bpm
    p = profile_for_genre(genre)
    lo, hi = p.tempo if p else DEFAULT_TEMPO
    if p and lo * (1 - FOLD_SLACK) <= bpm <= hi * (1 + FOLD_SLACK):
        # Close to the genre's range already: an uptempo 120 BPM hip hop cut is not a 60 BPM one.
        return bpm
    best, best_d = bpm, float("inf")
    for mult in (0.25, 0.5, 1.0, 2.0, 4.0):
        x = bpm * mult
        d = 0.0 if lo <= x <= hi else min(abs(x - lo), abs(x - hi))
        if d < best_d - 1e-9:
            best, best_d = x, d
    return best


def tempo_prior(genre: str | None) -> float:
    """Where a beat tracker should start looking: the middle of the genre's range, else 118 BPM."""
    p = profile_for_genre(genre)
    if not p:
        return 118.0
    lo, hi = p.tempo
    return round((lo * hi) ** 0.5, 1)


def pair_harmonic(a: Track | None, b: Track | None) -> float:
    """How much a key clash would be heard between these two (the more melodic one decides)."""
    vals = [p.harmonic for p in (profile(a), profile(b)) if p]
    return max(vals) if vals else 0.6


def pair_phrase(a: Track | None, b: Track | None) -> int:
    vals = [p.phrase for p in (profile(a), profile(b)) if p]
    return max(vals) if vals else 8


def blend_bars(a: Track, b: Track, default: int = 32) -> int:
    """Long-blend length for the pair: the shorter habit wins, so a song never gets 64 bars."""
    pa, pb = profile(a), profile(b)
    vals = [p.blend_bars for p in (pa, pb) if p]
    if not vals:
        return default
    bars = min(vals)
    if pa and pb and pa.family != pb.family:
        bars = min(bars, 16)  # crossing genres: get there, don't linger
    return int(max(8, min(64, bars)))


def is_switch(a: Track, b: Track) -> bool:
    """A real genre switch (different kind of music, e.g. house into hip hop)."""
    pa, pb = profile(a), profile(b)
    return bool(pa and pb and pa.kind != pb.kind)


def playbook(a: Track, b: Track) -> str:
    """One line of genre craft for the AI brain: what a great DJ would do with this pair."""
    pa, pb = profile(a), profile(b)
    if not pa and not pb:
        return "genres unknown: phrase-match on 8 bars, one bassline at a time"
    if pa and pb and pa.family == pb.family:
        return (f"{pa.family} into {pb.family}: {pa.tip}. Phrases of {pa.phrase} bars, "
                f"blends around {pa.blend_bars} bars, go-to moves: {', '.join(pa.signature[:3])}")
    parts = []
    for side, p in (("outgoing", pa), ("incoming", pb)):
        if p:
            parts.append(f"{side} {p.family} ({p.kind}): {p.tip}")
    if pa and pb and pa.kind != pb.kind:
        parts.append("genre switch: hide the change with an echo out, a reverb wash or a cut on the phrase, "
                     "or move through a beatless section; don't run two different grooves side by side for long")
    return ". ".join(parts)
