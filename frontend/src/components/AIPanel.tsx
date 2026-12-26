import type { AutoState } from "../audio/autodj";
import type { Soundboard } from "../audio/soundboard";
import { useEffect, useState } from "react";
import { api, type CommandResult } from "../api";
import type { BoothMomentum, ChatMessage, CrateProfile, Decision, DJPersona, EvolutionStatus, GenreMasteryReport, LearnedStyle, MixCraftReport, NextChoiceCard, QueueTuner, RadioStatus, SamplerBankItem, TasteDNA } from "../types";
import { AskDJ } from "./AskDJ";
import { SetList } from "./SetList";

/** Window event App fires when the server reports a self-improvement check. */
export const EVOLUTION_EVENT = "nq:evolution";

/** Badge text for who decided: "jev" is the wire name of the AI brain, shown as NQ DJ. */
const srcLabel = (s: string) => (s === "jev" ? "NQ DJ" : s.toUpperCase());

const STYLE_LABEL: Record<string, string> = {
  long_blend: "LONG BLEND", quick_cut: "QUICK CUT", filter_fade: "FILTER FADE", echo_out: "ECHO OUT",
  wash_out: "WASH OUT", brake: "BRAKE", loop_roll: "LOOP ROLL", chop: "CHOP", tease: "TEASE", rewind: "REWIND",
  log_drum_swap: "LOG DRUM SWAP", word_play: "WORD PLAY", double_drop: "DOUBLE DROP", siren_spin: "SIREN SPIN",
  stem_mashup: "STEM MASHUP", smart_fade: "SMART FADE", smart_transition: "SMART TRANSITION",
  breakdown_bridge: "BRK BRIDGE", loop_out: "LOOP OUT", drum_bridge: "DRUM BRIDGE",
};

const KIND_LABEL: Record<string, string> = {
  next_track: "NEXT", smoothness: "SMOOTH", transition_style: "STYLE", vocal_check: "VOCALS",
  set_phase: "PHASE", override: "OVERRIDE", voice: "VOICE", source: "SOURCE", grid_fix: "GRID", feedback: "RATED",
  prelisten: "EARS", soundboard: "FX PAD", sampler: "SAMPLER", training: "TRAINED", voice_cmd: "ASKED", order: "ORDER",
};

const SAMPLER_KEY_LABEL: Record<string, string> = {
  air_horn: "AIR HORN", dub_siren: "DUB SIREN", log_drum: "LOG DRUM", whistle: "WHISTLE",
  laser: "LASER", sub_drop: "808 DROP", vocal_chunk: "VOX CHUNK", beat_chunk: "BEAT CHOP",
  live_mashup: "4B MASHUP", song_adlib: "SONG AD-LIB",
  riser: "RISER", crash: "CRASH", scratch: "SCRATCH", claps: "CLAP BUILD", shout: "SHOUT", reverse: "REVERSE",
  stab: "STAB", perc: "PERC FILL", synth_drop: "SYNTH DROP", crowd: "CROWD",
  "mode:shot": "MODE: SHOT", "mode:loop": "MODE: LOOP", "mode:stutter": "MODE: STUTTER", "mode:chop": "MODE: CHOP",
};

function Conf({ value }: { value: number | null | undefined }) {
  if (value == null) return <span className="conf none">--</span>;
  const cls = value >= 0.75 ? "hi" : value >= 0.55 ? "mid" : "lo";
  return (
    <span className={`conf ${cls}`}>
      <i style={{ width: `${value * 100}%` }} />
      <b className="mono">{value.toFixed(2)}</b>
    </span>
  );
}

function answerText(a: unknown): string {
  if (a == null) return "-";
  return typeof a === "string" ? a : JSON.stringify(a);
}

interface Props {
  auto: AutoState;
  decisions: Decision[];
  soundboard: Soundboard;
  onVeto: () => void;
  onPickAnother: () => void;
  onMixNow: () => void;
  onSwitch: () => void;
  radio: RadioStatus | null;
  onRate: (v: 1 | -1) => void;
  onRateMove: (value: 1 | -1) => void;
  playedTick: number; // bumps when a track starts, so the set list refreshes
  onCommand: (text: string) => Promise<CommandResult>;
  canTranscribe: boolean;
  listener: string;
  onRename: () => void;
  onListening: (on: boolean) => void;
  tuner?: QueueTuner;
  onTuner?: (t: QueueTuner) => void;
  persona?: DJPersona;
  onPersona?: (p: DJPersona) => void;
  chatMessages?: ChatMessage[];
  onClearChat?: () => void;
  momentum?: BoothMomentum | null;
  choices?: NextChoiceCard[];
  onPickChoice?: (trackId: number) => void;
  onHypeTap?: () => void;
  onReload?: () => void;
  onRoulette?: () => void;
  rouletteSpinning?: boolean;
}

function Learned({ soundboard, onClose }: { soundboard: Soundboard; onClose: () => void }) {
  const [styles, setStyles] = useState<Record<string, LearnedStyle> | null>(null);
  const [samplerWeights, setSamplerWeights] = useState<Record<string, LearnedStyle>>({});
  const [bank, setBank] = useState<SamplerBankItem[]>([]);
  const [profile, setProfile] = useState<CrateProfile | null>(null);
  const [training, setTraining] = useState(false);
  const [trainingSampler, setTrainingSampler] = useState(false);
  const [evolution, setEvolution] = useState<EvolutionStatus | null>(null);
  const [mastery, setMastery] = useState<GenreMasteryReport | null>(null);
  const [trainingAll, setTrainingAll] = useState(false);
  const [craft, setCraft] = useState<MixCraftReport | null>(null);
  const [trainingMix, setTrainingMix] = useState(false);
  const [armReset, setArmReset] = useState(false);

  const refreshStyles = () =>
    api.learning().then((l) => setStyles(l.styles)).catch(() => undefined);

  useEffect(() => {
    let live = false; // a server event already arrived: it is newer than the first fetch
    let gone = false;
    void api.evolution().then((evo) => {
      if (!live && !gone) setEvolution(evo);
    }).catch(() => undefined);
    void api.brainMastery().then(setMastery).catch(() => undefined);
    void api.mixCraft().then(setCraft).catch(() => undefined);
    const onEvo = (ev: Event) => {
      live = true;
      const next = (ev as CustomEvent<EvolutionStatus>).detail;
      setEvolution((prev) => {
        // A finished check (kept or rolled back) changes what was learned, so refresh the weights too.
        if (prev && (next.rollbacks !== prev.rollbacks || next.generation !== prev.generation)) void refreshStyles();
        return next;
      });
    };
    window.addEventListener(EVOLUTION_EVENT, onEvo);
    return () => {
      gone = true;
      window.removeEventListener(EVOLUTION_EVENT, onEvo);
    };
  }, []);

  useEffect(() => {
    if (!armReset) return;
    const t = window.setTimeout(() => setArmReset(false), 4000);
    return () => window.clearTimeout(t);
  }, [armReset]);

  const resetSelfLearning = () => {
    if (!armReset) {
      setArmReset(true);
      return;
    }
    setArmReset(false);
    void api.resetEvolution().then((evo) => {
      setEvolution(evo);
      void refreshStyles();
    }).catch(() => undefined);
  };

  useEffect(() => {
    void api.learning().then((l) => {
      setStyles(l.styles);
      if (l.sampler) setSamplerWeights(l.sampler);
      if (l.profile) setProfile(l.profile);
      if (l.profile?.sampler_bank) setBank(l.profile.sampler_bank);
      soundboard.applyLearned(l.sampler, l.profile?.sampler_bank);
    }).catch(() => setStyles({}));
    void api.samplerStatus().then((s) => {
      setSamplerWeights(s.sampler ?? {});
      setBank(s.bank ?? []);
      soundboard.applyLearned(s.sampler, s.bank);
    }).catch(() => undefined);
  }, [soundboard]);

  const runTrain = async () => {
    setTraining(true);
    try {
      const r = await api.trainBrain();
      setStyles(r.styles);
      setProfile(r.profile);
      const nextSampler = r.sampler ?? r.profile?.trained_sampler;
      if (nextSampler) setSamplerWeights(nextSampler);
      if (r.profile?.sampler_bank) setBank(r.profile.sampler_bank);
      soundboard.applyLearned(nextSampler, r.profile?.sampler_bank);
    } finally {
      setTraining(false);
    }
  };

  const runTrainSampler = async () => {
    setTrainingSampler(true);
    try {
      const r = await api.trainSampler();
      setSamplerWeights(r.sampler ?? {});
      setBank(r.bank ?? []);
      if (r.profile) setProfile(r.profile);
      soundboard.applyLearned(r.sampler, r.bank);
    } finally {
      setTrainingSampler(false);
    }
  };

  const runTrainMixing = async () => {
    setTrainingMix(true);
    try {
      setCraft(await api.trainMixing());
    } finally {
      setTrainingMix(false);
    }
  };

  const runTrainAll = async () => {
    setTrainingAll(true);
    try {
      const rep = await api.trainAllGenres();
      setMastery(rep);
      void refreshStyles();
    } finally {
      setTrainingAll(false);
    }
  };

  const rows = Object.entries(styles ?? {}).sort((a, b) => b[1].bonus - a[1].bonus);
  const samplerRows = Object.entries(samplerWeights).sort((a, b) => b[1].bonus - a[1].bonus);
  return (
    <div className="learned">
      <div className="learned-head">
        <span className="lbl">TRAINED DJ CRATE & MOVE MEMORY</span>
        <button className="btn tiny go" disabled={training} onClick={() => void runTrain()} title="Re-analyse BPM, Camelot keys, vocals, and harmonic pairs across your Local + YouTube/Audius crate">
          {training ? "TRAINING..." : "TRAIN DJ"}
        </button>
        <button className="btn tiny go" disabled={trainingSampler} onClick={() => void runTrainSampler()} title="Mine top vocal/drum hooks across your crate and train Auto Sampler weights">
          {trainingSampler ? "MINING..." : "TRAIN SAMPLER"}
        </button>
        <button
          className="btn tiny warn"
          onClick={() => void api.resetLearning().then(() => {
            setStyles({});
            setSamplerWeights({});
            setBank([]);
            soundboard.applyLearned({}, []);
          })}
        >
          RESET
        </button>
        <button className="btn tiny" onClick={onClose}>CLOSE</button>
      </div>
      {profile && profile.total_tracks > 0 && (
        <div className="crate-summary">
          <div className="mono small">
            <b>{profile.total_tracks} TRACKS</b> ({profile.local_tracks} local · {profile.youtube_tracks} YouTube/TikTok · {profile.audius_tracks} Audius) · <b className="ok">{profile.smooth_pair_pct}%</b> harmonic pairs · {profile.vocal_led_pct}% vocal
          </div>
          {profile.bpm_clusters.length > 0 && (
            <div className="dim small">
              BPM sweet spots: {profile.bpm_clusters.map((c) => `${c.band} (${c.count})`).join(", ")} · Keys: {profile.top_keys.map((k) => `${k.camelot} (${k.count})`).join(", ")}
            </div>
          )}
        </div>
      )}
      {bank.length > 0 && (
        <div className="crate-summary mono small">
          <b className="ok">{bank.length} HOOKS MINED</b>: {bank.slice(0, 3).map((b) => `${b.title} [${b.best_mode.toUpperCase()} @${b.slice_s.toFixed(0)}s]`).join(" · ")}
        </div>
      )}
      {rows.length === 0 ? <div className="dim">Nothing yet. Click TRAIN DJ or rate mixes with 🔥 / 👎 and NQ DJ leans toward what fits your crate.</div> : rows.map(([s, v]) => (
        <div key={s} className="learned-row">
          <span>{STYLE_LABEL[s] ?? s}</span>
          <span className="mono dim">🔥 {v.up} · 👎 {v.down}</span>
          <span className="bias"><i style={{ left: `${50 + v.bonus * 100}%` }} /></span>
        </div>
      ))}
      {samplerRows.length > 0 && (
        <>
          <div className="lbl sampler-mem-head">SAMPLER PAD & MODE TASTE</div>
          {samplerRows.map(([s, v]) => (
            <div key={`sampler-${s}`} className="learned-row">
              <span>{SAMPLER_KEY_LABEL[s] ?? s.toUpperCase()}</span>
              <span className="mono dim">🔥 {v.up} · 👎 {v.down}</span>
              <span className="bias"><i style={{ left: `${50 + v.bonus * 100}%` }} /></span>
            </div>
          ))}
        </>
      )}
      {evolution && <SelfImprovement evo={evolution} armed={armReset} onReset={resetSelfLearning} />}
      {mastery && (
        <div className="mastery-card">
          <div className="mastery-head">
            <span className="lbl">{`${mastery.total_genres}-GENRE MASTERY`}</span>
            <span className="mono small ok">
              {mastery.perfect_genres}/{mastery.total_genres} PERFECT · {mastery.overall_score}% AVG · {mastery.cross_genre_score}% BRIDGE
            </span>
            <button
              className="btn tiny go"
              disabled={trainingAll}
              onClick={() => void runTrainAll()}
              title="Run unbiased training & evaluation loop across every genre it knows"
            >
              {trainingAll ? "TRAINING..." : `TRAIN ALL ${mastery.total_genres} GENRES`}
            </button>
          </div>
        </div>
      )}
      {craft && (
        <div className="mastery-card">
          <div className="mastery-head">
            <span className="lbl">SMOOTH MIX CRAFT</span>
            <span className="mono small ok" title="Share of mixes that blend for a phrase or more (cuts only where the genre cuts), and the critic score from -1 to +1">
              {craft.smooth_pct}% SMOOTH · CRITIC {craft.score >= 0 ? "+" : ""}{craft.score.toFixed(2)} · {craft.contexts} SITUATIONS
              {craft.before ? ` · WAS ${craft.before.smooth_pct}%` : ""}
            </span>
            <button
              className="btn tiny go"
              disabled={trainingMix}
              onClick={() => void runTrainMixing()}
              title="Self-play: practise 12,000 transitions, grade each like a DJ would, and learn the smoothest move for every situation (about 2 minutes)"
            >
              {trainingMix ? "PRACTISING..." : "TRAIN SMOOTH MIXING"}
            </button>
          </div>
        </div>
      )}
      <div className="dim small">Preferences and crate training guide NQ DJ's choice. Musical safety rules (keys, tempo) always win.</div>
    </div>
  );
}

function SelfImprovement({ evo, armed, onReset }: { evo: EvolutionStatus; armed: boolean; onReset: () => void }) {
  const genreRows = Object.entries(evo.genres).sort((a, b) => b[1].mixes - a[1].mixes).slice(0, 6);
  const last = evo.history[evo.history.length - 1];
  const pct = Math.round((evo.window.scored / evo.window.size) * 100);
  return (
    <section className="evo" aria-label="Self-improvement">
      <div className="evo-head">
        <span className="lbl">SELF-IMPROVEMENT</span>
        <span className={`evo-mode ${evo.mode}`}>{evo.mode === "cautious" ? "PLAYING IT SAFE" : "LEARNING"}</span>
        <button className={`btn tiny ${armed ? "warn" : ""}`} onClick={onReset} aria-label={armed ? "Tap again to reset self-learning" : "Reset self-learning"}>
          {armed ? "TAP AGAIN" : "RESET SELF-LEARNING"}
        </button>
      </div>
      <div className="mono small">
        GEN <b>{evo.generation}</b> · ROLLBACKS <b>{evo.rollbacks}</b>
        {evo.baseline !== null && <> · LANDING <b className="ok">{Math.round(evo.baseline * 100)}%</b></>}
      </div>
      <div className="evo-window" role="progressbar" aria-label="Mixes until the next self-check"
        aria-valuemin={0} aria-valuemax={evo.window.size} aria-valuenow={evo.window.scored}>
        <i style={{ width: `${Math.min(100, pct)}%` }} />
        <span className="mono small">{evo.window.scored}/{evo.window.size} MIXES TO NEXT SELF-CHECK</span>
      </div>
      {last && <div className="dim small">Last check: {last.note}</div>}
      {evo.ears && evo.ears.checks > 0 && (
        <div className="dim small mono">
          EARS: {evo.ears.checks} checks
          {evo.ears.avg_score !== null && ` · ${evo.ears.avg_score}/10`}
          {evo.ears.avg_beat_error_ms !== null && ` · ${evo.ears.avg_beat_error_ms}ms`}
          {evo.ears.last_adjustment && ` · ${evo.ears.last_adjustment}`}
        </div>
      )}
      {genreRows.length > 0 && genreRows.map(([fam, g]) => {
        const gp = evo.params?.[fam];
        return (
          <div key={fam} className="learned-row">
            <span>{fam.toUpperCase()}</span>
            <span className="mono dim">
              {g.mixes} mixes · best {STYLE_LABEL[g.best_move] ?? g.best_move}
              {gp ? ` · x${gp.bar_scale.toFixed(2)} · swap ${Math.round(gp.bass_swap_ratio * 100)}%` : ""}
            </span>
            <span className="bias"><i style={{ left: `${50 + g.bonus * 100}%` }} /></span>
          </div>
        );
      })}
    </section>
  );
}

function TasteDNAPanel({ momentum, onClose }: { momentum?: BoothMomentum | null; onClose: () => void }) {
  const [dna, setDna] = useState<TasteDNA | null>(null);
  useEffect(() => {
    void api.tasteDna().then(setDna).catch(() => undefined);
  }, []);
  if (!dna) return <div className="learned"><div className="dim">Loading Taste DNA...</div></div>;
  return (
    <div className="learned taste-dna">
      <div className="learned-head">
        <span className="lbl">TASTE DNA · {momentum?.rank ?? "WARM-UP SELECTOR"}</span>
        <button className="btn tiny" onClick={onClose}>CLOSE</button>
      </div>
      <div className="crate-summary mono small">
        <b>{dna.total_plays} PLAYS</b> · {dna.total_minutes} MIN · <b>{dna.liked_count} LOVED</b> · {dna.album_count} ALBUMS
        {dna.bpm_range && <> · BPM {dna.bpm_range.min}-{dna.bpm_range.max} (MED {dna.bpm_range.median})</>}
      </div>
      {momentum && (
        <div className="crate-summary mono small">
          BEST STREAK <b>{momentum.stats.best_streak}</b> · RELOADS <b>{momentum.stats.total_reloads}</b> · SEAMLESS <b>{momentum.stats.total_seamless}</b>
          {momentum.stats.unlocked.length > 0 && <> · BADGES <b>{momentum.stats.unlocked.length}</b></>}
        </div>
      )}
      {dna.top_genres.length > 0 && (
        <div className="dna-bars">
          {dna.top_genres.map((g) => (
            <div key={g.genre} className="learned-row">
              <span>{g.genre.toUpperCase()}</span>
              <span className="mono dim">{g.pct}%</span>
              <span className="bias"><i style={{ left: "50%", width: `${Math.min(50, g.pct / 2)}%` }} /></span>
            </div>
          ))}
        </div>
      )}
      {dna.top_artists.length > 0 && (
        <div className="dim small">Top artists: {dna.top_artists.map((a) => `${a.artist} (${a.count})`).join(", ")}</div>
      )}
    </div>
  );
}

const TUNERS: [QueueTuner, string][] = [["balanced", "BAL"], ["familiar", "FAM"], ["discovery", "DISC"], ["deep_cuts", "DEEP"]];
const PERSONAS: [DJPersona, string][] = [["auto", "AUTO"], ["mc", "MC"], ["host", "HOST"], ["crate_digger", "DIG"], ["chill", "CHILL"]];

export function AIPanel({
  auto, decisions, soundboard, onVeto, onPickAnother, onMixNow, onSwitch, radio, onRate, onRateMove, playedTick,
  onCommand, canTranscribe, listener, onRename, onListening, tuner = "balanced", onTuner, persona = "auto", onPersona,
  chatMessages = [], onClearChat, momentum = null, choices = [], onPickChoice, onHypeTap, onReload, onRoulette, rouletteSpinning = false,
}: Props) {
  const [showLearned, setShowLearned] = useState(false);
  const [showSet, setShowSet] = useState(false);
  const [showDna, setShowDna] = useState(false);
  const next = auto.next;
  const plan = auto.plan;
  const canOverride = auto.enabled && auto.status === "ready";
  return (
    <section className="ai panel">
      <header className="panel-head">
        <span className="panel-title">AI PANEL</span>
        <span className={`status status-${auto.status}`}>{auto.status.toUpperCase()}</span>
        {auto.message && <span className="dim ellipsis">{auto.message}</span>}
        <span className="spacer" />
        <button className={`btn tiny ${showDna ? "on" : ""}`} onClick={() => setShowDna((v) => !v)} title="Your live Taste DNA profile">TASTE DNA</button>
        <button className={`btn tiny ${showSet ? "on" : ""}`} onClick={() => setShowSet((v) => !v)} title="What has played in this set">SET LIST</button>
      </header>

      <div className="ai-now">
        <div className="row">
          <span className="lbl">FROM</span>
          <span className="val ellipsis">
            {radio?.active
              ? <>{radio.source === "stream" ? "YOUTUBE / TIKTOK" : "AUDIUS"} · {radio.query ?? `trending ${radio.genre ?? ""}`} <span className="dim">({radio.ready} ready{radio.adding ? `, preparing ${radio.adding}` : ""})</span></>
              : "YOUR LIBRARY"}
          </span>
        </div>
        <div className="row">
          <span className="lbl">NEXT</span>
          <span className="val ellipsis">{next ? `${next.track.artist ? next.track.artist + " - " : ""}${next.track.title}` : "-"}</span>
          {next && <span className={`src src-${auto.nextManual ? "user" : next.source}`}>{auto.nextManual ? "YOU" : srcLabel(next.source)}</span>}
          <Conf value={next?.confidence} />
        </div>
        <div className="row">
          <span className="lbl">WHY</span>
          <span className="val ellipsis dim">{next ? next.reason + (next.fallback ? ` (${next.fallback})` : "") : "-"}</span>
        </div>
        <div className="row">
          <span className="lbl">MIX</span>
          <span className="val">
            {plan ? `${STYLE_LABEL[plan.style]} · ${plan.bars} bars` : "-"}
            {plan?.shifted_for_vocals && <span className="tag">VOCAL SHIFT</span>}
          </span>
          {plan && <span className={`src src-${plan.source}`}>{srcLabel(plan.source)}</span>}
          <Conf value={plan?.confidence} />
        </div>
        <div className="row" title="NQ DJ renders the next mix in advance and listens to it: beats, loudness, keys, vocals, gaps">
          <span className="lbl">EARS</span>
          <span className="val ellipsis">
            {!auto.ears ? <span className="dim">-</span>
              : auto.ears.status === "listening" ? <span className="hot">pre-listening the next mix...</span>
              : auto.ears.status === "skipped" ? <span className="dim">no time to pre-listen this one</span>
              : <>
                {auto.ears.switchedFrom && <span className="tag">CHANGED PLAN</span>}{" "}
                {[...(auto.ears.report?.fixes ?? []), ...(auto.ears.report?.issues ?? []).map((i) => `heard: ${i}`)].join(" · ") || "sounds clean"}
              </>}
          </span>
          {auto.ears?.report && <Conf value={auto.ears.report.score / 10} />}
        </div>
        <div className="countdown">
          {auto.status === "mixing" ? (
            <span className="mono hot">MIXING NOW</span>
          ) : auto.barsToMix != null ? (
            <><span className="mono big">{Math.ceil(auto.barsToMix)}</span><span className="lbl">BARS TO MIX</span></>
          ) : (
            <span className="lbl">{auto.enabled ? "waiting for a plan" : "AUTO is off"}</span>
          )}
          {auto.lastVoice && <span className="voice-line ellipsis">“{auto.lastVoice.text}”</span>}
        </div>
        <div className="rate-row" title="What NQ DJ does to the song by itself, between mixes. FLAIR sets how wild it gets">
          <span className="lbl">LIVE MOVE</span>
          <span className="val ellipsis">
            {auto.move ? <><span className="hot">{auto.move.label}</span> {auto.move.reason}</> : "-"}
          </span>
          <button className={`btn tiny ${auto.move?.rated === 1 ? "on-fire" : ""}`} disabled={!auto.move} onClick={() => onRateMove(1)} aria-label="More moves like that" title="More of that move">🔥</button>
          <button className={`btn tiny ${auto.move?.rated === -1 ? "on-nah" : ""}`} disabled={!auto.move} onClick={() => onRateMove(-1)} aria-label="Fewer moves like that" title="Less of that move">👎</button>
        </div>
        <div className="rate-row">
          <span className="lbl">LAST MIX</span>
          <span className="val ellipsis">{auto.lastMix ? `${STYLE_LABEL[auto.lastMix.style] ?? auto.lastMix.style} into ${auto.lastMix.into}` : "-"}</span>
          {momentum?.last_grade && (
            <span className="tag grade-pill" title="Live transition grade">
              {momentum.last_grade.label} {momentum.last_grade.score.toFixed(1)}
            </span>
          )}
          <button className={`btn tiny ${auto.lastMix?.rated === 1 ? "on-fire" : ""}`} disabled={!auto.lastMix} onClick={() => onRate(1)} title="That was fire: do more like it">🔥</button>
          <button className={`btn tiny ${auto.lastMix?.rated === -1 ? "on-nah" : ""}`} disabled={!auto.lastMix} onClick={() => onRate(-1)} title="Nah: do less of that">👎</button>
          <button className="btn tiny" onClick={() => setShowLearned((v) => !v)} title="What NQ DJ has learned from your ratings">LEARNED</button>
        </div>
        {showLearned && <Learned soundboard={soundboard} onClose={() => setShowLearned(false)} />}
        {showDna && <TasteDNAPanel momentum={momentum} onClose={() => setShowDna(false)} />}
        {showSet && <SetList refresh={playedTick} onClose={() => setShowSet(false)} />}
        {auto.enabled && !auto.album?.active && choices.length > 0 && onPickChoice && (
          <div className="drop-picker" role="group" aria-label="Choose Next Track">
            <div className="lbl">PICK NEXT DROP</div>
            <div className="drop-cards">
              {choices.map((c) => {
                const picked = auto.next?.track.id === c.track.id;
                return (
                  <button
                    key={c.track.id}
                    type="button"
                    className={`drop-card accent-${c.accent} ${picked ? "picked" : ""}`}
                    onClick={() => onPickChoice(c.track.id)}
                    title={`${c.track.artist} - ${c.track.title}`}
                  >
                    <span className="drop-tag mono">{c.label}{picked ? " · LOCKED" : ""}</span>
                    <b className="ellipsis">{c.track.title}</b>
                    <span className="dim small ellipsis">{c.pitch}</span>
                  </button>
                );
              })}
            </div>
          </div>
        )}
        <div className="booth-react-bar">
          {onHypeTap && (
            <button type="button" className="btn tiny go" onClick={onHypeTap} title="Hype up the room and boost Nqobo's energy">
              🔥 HYPE
            </button>
          )}
          {onReload && (
            <button type="button" className="btn tiny switch" onClick={onReload} title="Wheel up! Spinback + siren + jump back to the drop (R)">
              🔄 RELOAD [R]
            </button>
          )}
          {onRoulette && (
            <button type="button" className={`btn tiny ${rouletteSpinning ? "on" : ""}`} onClick={onRoulette} disabled={rouletteSpinning} title="Spin Vibe Roulette for a surprise crate challenge">
              {rouletteSpinning ? "🎲 SPINNING..." : "🎲 ROULETTE"}
            </button>
          )}
        </div>
        {(onTuner || onPersona) && (
          <div className="ai-tuner-row">
            {onTuner && (
              <div className="seg micro" role="group" aria-label="Queue Tuner">
                <span className="lbl">TUNER</span>
                {TUNERS.map(([id, lbl]) => (
                  <button key={id} className={`seg-btn ${tuner === id ? "on" : ""}`} aria-pressed={tuner === id} onClick={() => onTuner(id)}>{lbl}</button>
                ))}
              </div>
            )}
            {onPersona && (
              <div className="seg micro" role="group" aria-label="MC Persona">
                <span className="lbl">MC</span>
                {PERSONAS.map(([id, lbl]) => (
                  <button key={id} className={`seg-btn ${persona === id ? "on" : ""}`} aria-pressed={persona === id} onClick={() => onPersona(id)}>{lbl}</button>
                ))}
              </div>
            )}
          </div>
        )}
        <AskDJ
          onCommand={onCommand} canTranscribe={canTranscribe} listener={listener} onRename={onRename}
          onListening={onListening} messages={chatMessages} onClearChat={onClearChat}
        />
        <div className="ai-buttons">
          <button className="btn warn" disabled={!canOverride} onClick={onVeto}>VETO</button>
          <button className="btn" disabled={!canOverride} onClick={onPickAnother}>PICK ANOTHER</button>
          <button className="btn go" disabled={!canOverride} onClick={onMixNow}>MIX NOW</button>
          <button className="btn switch" disabled={!canOverride} onClick={onSwitch} title="Take the set in a new direction">
            SWITCH IT UP
          </button>
        </div>
      </div>

      <div className="log">
        {decisions.length === 0 && <div className="empty dim">Every NQ DJ decision shows up here with its confidence.</div>}
        {decisions.map((d) => (
          <div key={d.id} className={`log-row src-${d.source}`} title={d.question ?? ""}>
            <span className="mono dim">{new Date(d.ts * 1000).toLocaleTimeString([], { hour12: false })}</span>
            <span className="kind">{KIND_LABEL[d.kind] ?? d.kind.toUpperCase()}</span>
            <span className={`src src-${d.source}`}>{srcLabel(d.source)}</span>
            <span className="ans ellipsis">{answerText(d.answer)}{d.reason ? <span className="dim"> - {d.reason}</span> : null}</span>
            <Conf value={d.confidence} />
          </div>
        ))}
      </div>
    </section>
  );
}
