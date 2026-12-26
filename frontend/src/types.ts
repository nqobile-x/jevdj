export type Vibe = "auto" | "warm-up" | "build" | "peak" | "cool-down";
export type Phase = Exclude<Vibe, "auto">;
export type TransitionStyle =
  | "long_blend" | "quick_cut" | "filter_fade" | "echo_out" | "wash_out" | "brake" | "loop_roll"
  | "chop" | "tease" | "rewind" | "log_drum_swap" | "word_play" | "double_drop" | "siren_spin" | "stem_mashup"
  | "smart_fade" | "smart_transition" | "breakdown_bridge" | "loop_out" | "drum_bridge";
export type MixStyle = "auto" | "radio" | "club" | "quick" | "sample";
export type Flair = "auto" | "smooth" | "creative" | "turnt";
export type QueueTuner = "balanced" | "familiar" | "discovery" | "deep_cuts";
export type DJPersona = "auto" | "mc" | "host" | "crate_digger" | "chill";
export type BoothMode = "dj" | "video";
export type VideoFxMode = "auto" | "fade" | "wipe" | "flash" | "zoom" | "split" | "glitch" | "blur" | "push" | "spin" | "strobe" | "blinds";
export type DeckId = "A" | "B";

export type TrackSource = "audius" | "youtube" | "tiktok";

export interface TrackSummary {
  id: number;
  path: string;
  title: string;
  artist: string;
  genre: string;
  duration: number;
  bpm: number;
  beat_period: number;
  first_beat: number;
  first_downbeat: number;
  key_name: string;
  camelot: string;
  key_confidence: number;
  energy: number;
  intro_end: number;
  outro_start: number;
  loudness_db?: number | null;
  source?: TrackSource | null;
  permalink?: string | null;
  artwork?: string | null;
  album?: string | null;
  track_number?: number | null;
  disc_number?: number | null;
  year?: number | null;
  liked?: boolean | number;
}

export interface TrackDetail extends TrackSummary {
  energy_bars: number[];
  vocal_bars: number[];
  downbeats: number[];
  hot_cues?: (number | null)[] | null;
}

/** Eight bars of another song's voice, ready to land on this one (backend mashup.py). */
export interface Mashup {
  status: "preparing" | "ready" | "none";
  reason?: string;
  bar: number;
  bars: number;
  pre: number; // seconds of run-up before the one, at the live song's own tempo
  voice_url: string;
  bed_url: string | null; // the live song without its singer, when it needs to step aside
  guest_id: number;
  title: string;
  artist: string;
  real_voice: boolean;
  real_bed: boolean;
}

/** One sound behind a soundboard pad. */
export interface PadClip {
  name: string;
  url: string;
  seconds: number;
  when: string[] | null; // moments AUTO may use it in (null = any)
  root: number | null; // pitch class it is built on, for sounds that follow the key
}

/** One of a song's own vocal phrases, lifted clean out of it. */
export interface AdlibClip {
  url: string;
  start: number; // where it is in the song, seconds
  seconds: number;
  late: number; // 0..1 of a beat after the beat: the singer's own timing
  real: boolean; // from a real acapella
}

export interface NextResponse {
  track: TrackSummary;
  source: "jev" | "rules" | "order" | "album";
  confidence: number | null;
  reason: string;
  fallback: string | null;
  decision_ids: number[];
  phase: Phase;
  candidates: number;
  album_index?: number;
  album_total?: number;
  album_mode?: "purist" | "party";
}

export interface MixParams {
  bass_swap_ratio: number;
  vocal_carve_db: number;
  echo_feedback: number;
}

export interface TransitionPlan {
  style: TransitionStyle;
  bars: number;
  mix_out_s: number;
  mix_in_s: number;
  rate: number;
  out_bar: number;
  shifted_for_vocals: boolean;
  notes: string[];
  source: "jev" | "rules";
  confidence: number | null;
  fallback: string | null;
  tempo_ramp?: { out_rate: number; bars: number } | null;
  loop?: { start_s: number; end_s: number; bars: number } | null;
  pre?: { type: "run_it_back"; bar: number; jump_to_s: number; bars: number } | null;
  edit?: { at_s: number; to_s: number; from_bar: number; to_bar: number } | null;
  mix_params?: MixParams | null;
}

export interface EvolutionGeneration {
  id: number;
  ts: number;
  n: number;
  success: number;
  verdict: "kept" | "rolled_back";
  note: string | null;
}

export interface EarsStats {
  checks: number;
  avg_score: number | null;
  avg_beat_error_ms: number | null;
  switches: number;
  last_adjustment: string | null;
}

export interface EvolutionStatus {
  generation: number;
  rollbacks: number;
  mode: "steady" | "cautious";
  window: { scored: number; size: number };
  baseline: number | null;
  genres: Record<string, { mixes: number; best_move: string; bonus: number }>;
  params?: Record<string, Record<string, number>>;
  ears?: EarsStats | null;
  history: EvolutionGeneration[];
}

export interface LearnedStyle {
  up: number;
  down: number;
  n: number;
  bonus: number;
}

export type SamplerMode = "auto" | "shot" | "loop" | "stutter" | "chop";

export interface SamplerBankItem {
  track_id: number;
  title: string;
  artist: string;
  genre: string;
  bpm: number;
  camelot: string;
  best_pad: string;
  best_mode: SamplerMode;
  slice_s: number;
  score: number;
}

export interface SongSamplePick {
  track_id: number;
  title: string;
  artist: string;
  bpm: number;
  camelot: string;
  best_pad: string;
  best_mode: SamplerMode;
  slice_s: number;
  hook_in_s: number;
  hook_out_s: number;
  dur_s: number;
  score: number;
}

export interface CrateProfile {
  total_tracks: number;
  local_tracks: number;
  youtube_tracks: number;
  audius_tracks: number;
  bpm_clusters: { band: string; count: number }[];
  top_keys: { camelot: string; count: number }[];
  genres: { genre: string; count: number }[];
  vocal_led_pct: number;
  smooth_pair_pct: number;
  top_pairs: {
    from: string;
    to: string;
    bpm: string;
    camelot: string;
    style: string;
    smoothness: number;
    score: number;
  }[];
  summary: string;
  sampler_bank?: SamplerBankItem[];
  trained_sampler?: Record<string, LearnedStyle>;
}

export interface Decision {
  id: number;
  ts: number;
  kind: string;
  source: "jev" | "rules" | "user" | "groq" | "template" | "order";
  question: string | null;
  options: unknown;
  answer: unknown;
  confidence: number | null;
  probabilities: Record<string, number> | null;
  reason: string | null;
}

export interface Health {
  ok: boolean;
  jev_online: boolean;
  voice: { groq: boolean; kokoro: boolean; stt?: boolean; groq_tts?: boolean; groq_tts_retry_s?: number };
  music_dir: string;
  music_dir_exists: boolean;
  tracks: number;
  set_id: number | null;
  phase: Phase;
  vibe: Vibe;
  mix_style?: MixStyle;
  flair?: Flair;
  tuner?: QueueTuner;
  persona?: DJPersona;
  album?: AlbumSessionStatus;
  momentum?: BoothMomentum;
  app?: string;
  listener?: string;
  needs_name?: boolean;
}

export interface NextChoiceCard {
  tag: "smooth" | "lift" | "wildcard";
  label: string;
  accent: "cyan" | "amber" | "hot";
  pitch: string;
  track: TrackSummary;
}

export interface TransitionGrade {
  label: string;
  score: number;
  style: string;
  detail?: string;
}

export interface BoothStats {
  best_streak: number;
  total_seamless: number;
  total_reloads: number;
  total_bridges: number;
  total_albums: number;
  total_hypes: number;
  total_roulettes: number;
  unlocked: string[];
}

export interface BoothMomentum {
  hype: number;
  streak: number;
  rank: string;
  last_grade: TransitionGrade | null;
  stats: BoothStats;
  newly_unlocked?: { id: string; label: string }[];
}

export interface RouletteResult {
  id: string;
  label: string;
  detail: string;
  vibe: Vibe;
  tuner: QueueTuner;
  mix_style: MixStyle;
  mc_line: string;
  momentum: BoothMomentum;
}

export interface AlbumGroup {
  key: string;
  title: string;
  artist: string;
  year?: number | null;
  artwork?: string | null;
  track_count: number;
  duration_s: number;
  tracks: TrackSummary[];
}

export interface AlbumSessionStatus {
  active: boolean;
  title: string | null;
  artist: string | null;
  mode: "purist" | "party";
  crossfade_s: number;
  track_ids: number[];
  pending_count: number;
  index: number;
  track_count: number;
  artwork: string | null;
  year: number | null;
}

export interface SessionPreset {
  id: string;
  title: string;
  subtitle: string;
  vibe: Vibe;
  tuner: QueueTuner;
  steer_genre?: string | null;
  steer_mood?: "dark" | "bright" | null;
  track_count: number;
}

export interface TasteDNA {
  total_plays: number;
  total_minutes: number;
  bpm_range: { min: number; median: number; max: number } | null;
  top_keys: { camelot: string; count: number }[];
  top_genres: { genre: string; count: number; pct: number }[];
  top_artists: { artist: string; count: number }[];
  loved_tracks: TrackSummary[];
  top_moves: ({ style: string; up: number; down: number; n: number; bonus: number })[];
  liked_count: number;
  album_count: number;
  recent_searches?: string[];
  bpm_zones?: number[];
  suggested_queries?: string[];
}

export interface OnlineCollection {
  id: string;
  browse_id?: string | null;
  title: string;
  artist: string;
  kind: "album" | "playlist";
  year?: number | null;
  subtitle?: string | null;
  artwork?: string | null;
  url: string;
  track_count: number;
  tracks?: import("./api").AudiusTrack[];
}

export interface TasteSuggestions {
  queries: string[];
  recent_searches: string[];
  bpm_zones: number[];
  top_artists: string[];
  top_genres: string[];
}

export interface ChatMessage {
  id: number;
  ts: number;
  set_id?: number | null;
  role: "user" | "dj";
  text: string;
  action?: string | null;
  chips: string[];
}

export interface ProactiveReply {
  should_speak: boolean;
  trigger: string | null;
  text: string;
  chips: string[];
  audio?: VoiceLine | null;
}

/** One played track in the set history (title etc. are null once a track has been removed). */
export interface HistoryRow {
  id: number;
  track_id: number;
  started_at: number;
  transition: string | null;
  source: string | null;
  phase: string | null;
  title: string | null;
  artist: string | null;
  bpm: number | null;
  camelot: string | null;
}

export type ServerEvent =
  | { type: "hello"; jev_online: boolean; phase: Phase; vibe: Vibe }
  | { type: "decision"; decision: Decision }
  | { type: "scan_started"; total: number; cached: number; root: string }
  | { type: "scan_progress"; done: number; total: number; current: string; error: string | null }
  | { type: "scan_finished"; analysed?: number; failed?: number; removed?: number; total_files?: number; error?: string; quiet?: boolean }
  | { type: "phase"; phase: Phase; vibe: Vibe; source: string }
  | { type: "set_started"; set_id: number; vibe: Vibe; phase: Phase }
  | { type: "played"; track_id: number; played: number }
  | { type: "profile"; name: string }
  | { type: "library_change"; added: string[]; removed: number; changed: number }
  | { type: "scan_reason"; reason: string }
  | { type: "mix_style"; mix_style: MixStyle }
  | { type: "flair"; flair: Flair }
  | { type: "source_progress"; source: string; id: string; stage: string; title?: string; track_id?: number; error?: string }
  | ({ type: "radio" } & RadioStatus)
  | ({ type: "mood" } & MoodStatus)
  | ({ type: "order" } & OrderStatus)
  | ({ type: "album" } & AlbumSessionStatus)
  | { type: "tuner"; tuner: QueueTuner }
  | { type: "persona"; persona: DJPersona }
  | { type: "like"; track_id: number; liked: boolean }
  | ({ type: "evolution" } & EvolutionStatus)
  | { type: "chat"; message: ChatMessage }
  | ({ type: "momentum" } & BoothMomentum)
  | { type: "video_ready"; track_id: number; video_url: string }
  | { type: "video_error"; track_id: number; error: string };

export interface VideoStatus {
  track_id: number;
  ready: boolean;
  preparing: boolean;
  has_local_video: boolean;
  video_url: string | null;
  error: string | null;
  upgrading?: boolean; // an HD copy is downloading while the current one plays
  quality?: number | null; // height being served (null = your own video file)
  requested_quality?: number;
  video_id?: string | null;
  sync?: [number, number][]; // [song second, offset]: video time = song time + offset from that second on
}

/** Music video heights the stage can ask for. */
export type VideoQuality = 480 | 720 | 1080 | 1440 | 2160;

export interface GenreMasteryItem {
  score: number;
  signature_pct: number;
  clash_safe: boolean;
  variety: number;
  best_move: string;
}

export interface MixCraftReport {
  score: number; // mean critic score, about -1 (thrown in) to +1 (seamless)
  smooth_pct: number;
  contexts: number; // mixing situations with trained preferences
  before?: { score: number; smooth_pct: number };
  transitions?: number;
}

export interface GenreMasteryReport {
  rounds?: number;
  overall_score: number;
  perfect_genres: number;
  total_genres: number;
  target_score: number;
  cross_genre_score: number;
  lowest_genre: { genre: string; score: number };
  genres: Record<string, GenreMasteryItem>;
}

export type OrderShape = "auto" | "journey" | "build" | "peak" | "wave" | "chill";

export interface OrderItem {
  id: number;
  pos: number;
  energy: number;
  played: boolean;
  smooth: 0 | 1 | 2 | 3 | null; // how smooth the mix INTO this track is
  target_energy?: number;
  phase?: Phase;
  key_dist?: number | null;
  bpm_delta?: number | null;
}

export interface OrderStatus {
  active: boolean;
  shape: OrderShape;
  resolved_shape?: Exclude<OrderShape, "auto">;
  scope: "library" | "audius" | "stream";
  total: number;
  smooth_pct: number | null;
  harmonic_pct?: number | null;
  duration_s?: number;
  items: OrderItem[];
}

export interface RadioStatus {
  active: boolean;
  source?: "audius" | "stream";
  query: string | null;
  genre: string | null;
  ready: number;
  /** The first station tracks that can play right now, in station order. */
  ready_ids?: number[];
  total: number;
  adding: number;
}

export interface VoiceLine {
  text: string;
  source: string;
  audio_url: string | null;
  /** No natural voice available right now: show the line, do not read it in a robot voice. */
  silent?: boolean;
}

export interface MoodOption {
  id: string;
  label: string;
  line: string;
  vibe: Vibe;
  tuner: QueueTuner;
}

/** 24HR mood mode: a station of the best music for how the listener feels, all day. */
export interface MoodStatus {
  active: boolean;
  mood: MoodOption | null;
  source: "stream" | "library" | null;
  genre: string | null;
  started_at: number | null;
}

export interface MoodOptions {
  greeting: string;
  suggested: string;
  moods: MoodOption[];
  current: MoodStatus;
}

export interface MoodStartResult extends MoodStatus {
  confidence: number;
  seeds: string[];
  first_track_id: number | null;
  radio: RadioStatus;
  order: OrderStatus;
  message: string;
}
