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
