# Genre playbook

How working DJs mix each genre, and how NQ DJ's brain follows it. The rules live in
`backend/app/brain/genres.py`; `rules.py` and the AI brain (`jev.py`) both read them.

## Tempo gaps

| Gap between tracks | What a DJ does | What NQ DJ does |
| --- | --- | --- |
| 1-5% | Beatmatch and blend | Synced blends allowed |
| 5-10% | Ride the pitch over a few tracks, or meet in the middle | Pitch bridge (`smart_transition`) or a short move |
| 10%+ | Hide the change: cut on the phrase, echo out, reverb wash, beatless section | Echo out, wash out, quick cut lead |
| 2:1 | Half or double time jump | `bpm_ratio` treats 90 and 180 as compatible |

While building a set the brain now prefers the next track slightly faster (0.4-4%), and slightly
slower in the cool-down, the way a DJ rides the tempo up by about 1 BPM a track.

## Genres

| Genre | Phrase | Blend | Key | Signature moves |
| --- | --- | --- | --- | --- |
| Amapiano, 3-step, afro house | 8 bars | 16-32 bars | matters | Log drum swap, long blend, one log drum at a time |
| Deep house | 8 | up to 64 | matters a lot | Long EQ blend, bass swap on the phrase |
| House, tech house | 8 | 16-32 | moderate | Bass swap, one bassline at a time |
| Techno | 16 | up to 64 | less critical | Long hypnotic layering |
| Gqom | 8 | 16 | low | Cuts, chops, loop rolls, double drops |
| Trance, progressive, melodic techno | 16 | 32-64 | essential | Mix on the breakdown, long blend |
| Drum & bass | 16 | 8-16 | moderate | Double drop, quick cut |
| Dubstep | 16 | 8 | moderate | Drop to drop, quick cut |
| Big room, EDM | 16 | 16 | high | Drop to drop |
| Hip hop, trap, drill | 8 | 8 | barely on a cut | Quick cut, echo out, chop, word play, brake |
| R&B | 8 | 8 | high | Echo out, short blend |
| Afrobeats, dancehall | 8 | 8-16 | moderate | Short blends, cuts on the hook |
| Pop | 8 | 8 | high | Short mixes on the chorus |
| Hardstyle, rawstyle | 16 | 16 | moderate | Kick swap on the phrase, one distorted kick at a time, drop to drop at 150-160 BPM |
| Maskandi | 8 | 4 | high | Let the izihlabo guitar intro play, echo out or cut at the end of a verse |

Highlife and bongo flava now read as afrobeats, so they get its short blends and hook cuts.

Song-based genres (hip hop, R&B, pop) skip DJ intros and play the part people know, so the brain
puts long blends last for them. When the set switches between club music and song-based music,
it hides the change with an echo out or a wash instead of playing two grooves side by side.

## BPM detection

Beat trackers often report half or double the real tempo. NQ DJ now folds the tempo into the
range of the track's genre tag: drum & bass stays at 170-180 instead of halving to 88, and slow
hip hop and R&B stay in the 60-80s instead of doubling. Tracks with no genre tag keep the old
85-175 fold.

## Sources

- EDM Ghost Production: mixing by genre, and mixing across BPMs
- Pioneer DJ blog and DJ school guides on phrasing, EQ swaps and harmonic mixing
- Amapiano DJ guides on log drum and vocal stacking

## Pro craft added (December 2026)

| Rule | What a pro does | What NQ DJ does |
| --- | --- | --- |
| Drop on the first vocal | Hip hop and R&B DJs cue the first word or the hook and drop it on the one | Song records (hip hop, R&B, afrobeats, pop, dancehall) enter on the phrase where their first vocal lands, not the beat intro |
| Cut after the hook | Play a verse, let the hook land, cut on the one | Cuts and echo outs from song records stay on the phrase instead of waiting for a gap in the vocals; blends still dodge vocal clashes |
| Don't sweat amapiano | Keep amapiano near 110-116 BPM, don't pitch it up | Riding the tempo never pushes a track past its genre's range |
| Mix after the payload | Tech house DJs mix only once the drop has landed | Added to the brain's genre tips |

Sources: Pioneer DJ "mixing techniques behind every major genre", Blackout Audio "How to DJ hip-hop and open format sets", Digital DJ Pool transitions guide, TEMPUS amapiano guide.

## Pro craft added (December 2026)

| Rule | What a pro does | What NQ DJ does |
| --- | --- | --- |
| Drop on the first vocal | Hip hop and R&B DJs cue the first word or the hook and drop it on the one | Song records enter on the phrase where their first vocal lands, not the beat intro |
| Cut after the hook | Play a verse, let the hook land, cut on the one | Cuts and echo outs from song records stay on the phrase instead of waiting for a gap in the vocals; blends still dodge vocal clashes |
| Don't sweat amapiano | Keep amapiano near 110-116 BPM | Riding the tempo never pushes a track past its genre's range |
| Mix after the payload | Tech house DJs mix only once the drop has landed | In the brain's genre tips |

## No home genre

NQ DJ is open format. Rock, soul and funk, latin, jazz, gospel, country, UK garage and baile funk now have
their own profiles next to the club genres. Untagged tracks are no longer guessed as amapiano by default:
specific genre names in the title or artist count for every genre ("reggaeton", "drum and bass"), everyday
words do not ("Country Grammar" is rap), and amapiano needs real log-drum evidence (heavy sub and percussion).

Sources: Pioneer DJ "mixing techniques behind every major genre", Blackout Audio "How to DJ hip-hop and open
format sets", Digital DJ Pool transitions guide, TEMPUS amapiano guide, NaJade open format guide.

## Global Open-Format Expansion & Pro Transitions

NQ DJ covers 34 global genre families with zero home-genre bias:
- **Club & Bass:** jersey club, phonk, disco / nu-disco, psytrance, UK garage, drum & bass, dubstep, house, tech house, deep house, afro house, amapiano, 3-step, gqom, kwaito, techno, big room, melodic.
- **Song & Organic:** hip hop, r&b, afrobeats, dancehall / reggaeton, baile funk, latin, soul & funk, rock, jazz, gospel, country, pop, lo-fi, ambient, desi (bhangra/bollywood), arabic, classical.
- **Breakdown Bridge (`breakdown_bridge`):** 16-bar melodic/electronic handoff that sweeps the outgoing track into a reverb wash while the incoming track builds underneath with lows killed, then slams the bass swap as the incoming drop hits.
- **Loop Out (`loop_out`):** 8-bar tight tail loop (2-4 bars) on short outros with a rising high-pass and echo tail so the incoming track enters cleanly on the one.
- **Rollercoaster Energy Wave:** After 3+ consecutive peak-energy tracks (>= 0.76), NQ DJ inserts a breather dip so the set breathes like a real club or radio journey.
- **BPM Airlock Bridge:** When steering toward a distant tempo (>12% gap), NQ DJ rewards stepping-stone tracks that bridge the tempo cleanly.

## The DJ trains itself (December 2026)

Fire and nah taps still teach the brain the most, but it now also learns from what the listener does:

- Skipping the live track within 45 seconds of a mix counts as a soft nah (-0.5) on the move that
  brought it in, and as a skip in the taste memory.
- Letting a track play for 90 seconds or more without a skip counts as a soft fire (+0.2) on its move.
- A late skip, a skip of another track, or a move the brain doesn't know teaches nothing.

The bonus per move stays shrunk toward zero and capped at plus or minus 0.5, so a few skips nudge
the choice without taking a move off the table.

Sources for the new genres: vibesdj.io and r/DJs on hardstyle tempo (150-160 BPM, 145-160 in practice);
the UNISA journal and maskandi guides on the izihlabo guitar intro.

## Self-improvement loop (December 2026)

On top of the skip and full-play scores, NQ DJ now improves itself over time (code in
`backend/app/brain/evolve.py`):

1. **Per-genre learning.** Once a genre has 3 or more ratings for a move, that genre's own
   preference counts for 60% of the move's bonus when the DJ mixes into a track of that genre.
2. **Exploring.** In a genre it barely knows (under 12 scored mixes) it tries a runner-up move
   20% of the time, then 8% once it knows the genre. It only explores outside SMOOTH flair.
3. **Self-checks.** Every 12 scored mixes it works out how many landed. If that is 20 points or more
   below the average of its last 3 good windows, it rolls back what it taught itself in that
   window and explores only 3% of the time until the next check.

Guardrails:

- It only chooses among the moves the rules already allow for that pair, so key, tempo and genre
  safety always win.
- Every learned bonus stays capped at plus or minus 0.5.
- A rollback never removes the listener's own fire or nah ratings.
- RESET SELF-LEARNING in the learning panel (or `POST /brain/evolution/reset`) wipes only what the
  DJ taught itself. The older RESET still clears every rating.
- `GET /brain/evolution` shows the generation, rollbacks, mode, progress to the next check and the
  best move per genre.
