import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import type { AlbumGroup, AlbumSessionStatus, OrderShape, OrderStatus, SessionPreset, TrackSummary } from "../types";
import { AlbumsPanel } from "./AlbumsPanel";
import { AudiusPanel, type SourceStatus } from "./AudiusPanel";
import { fmtTime } from "./DeckView";
import { OrderStrip } from "./OrderStrip";
import { StreamPanel } from "./StreamPanel";

export type LibraryTab = "mine" | "albums" | "audius" | "stream";

interface Props {
  tracks: TrackSummary[];
  playingIds: number[];
  refCamelot: string | null;
  refBpm: number | null;
  scan: { running: boolean; done: number; total: number; current: string } | null;
  musicDir: string;
  onScan: (force: boolean) => void;
  onLoad: (trackId: number) => void;
  onMixIn: (trackId: number) => void;
  onSampleSong?: (trackId: number) => void;
  onAddFiles: (files: File[]) => void;
  onOpenFolder: () => void;
  upload: number | null; // 0..1 while uploading
  broken: { title: string; error: string }[];
  sourceStatus: SourceStatus;
  onError: (msg: string) => void;
  onTab: (tab: LibraryTab) => void;
  onStation: (query: string | null, genre: string | null, source?: "audius" | "stream") => void;
  order: OrderStatus | null;
  onOrder: (active: boolean, shape?: OrderShape, pinNextId?: number) => void;
  onReorderQueue?: (ids: number[]) => void;
  album?: AlbumSessionStatus | null;
  onStartLocalAlbum?: (alb: AlbumGroup, mode: "purist" | "party", startIndex?: number, crossfadeS?: number) => void;
  onStartOnlineAlbum?: (url: string, title: string, artist: string, mode: "purist" | "party", crossfadeS?: number) => void;
  onAutoMixCollection?: (url: string, title: string, artist: string, kind: "album" | "playlist", startIndex?: number) => void;
  onStartForYouMix?: () => void;
  onSetAlbumMode?: (mode?: "purist" | "party", crossfadeS?: number) => void;
  onStopAlbum?: () => void;
  onToggleLike?: (trackId: number) => void;
  onPushQueue?: (trackId: number, position: "next" | "end") => void;
  onStartSession?: (presetId: string) => void;
}

type SortKey = "artist" | "title" | "bpm" | "camelot" | "energy" | "duration" | "genre";

function camelotDist(a: string, b: string): number {
  const pa = [parseInt(a), a.slice(-1)] as const;
  const pb = [parseInt(b), b.slice(-1)] as const;
  let d = Math.abs(pa[0] - pb[0]);
  d = Math.min(d, 12 - d);
  return d + (pa[1] === pb[1] ? 0 : 1);
}

function sourceLabel(src: string): string {
  if (src === "youtube" || src === "ytmusic") return "YT";
  if (src === "tiktok") return "TIKTOK";
  if (src === "audius") return "AUDIUS";
  return src.toUpperCase();
}

export function Library(p: Props) {
  const { tracks, playingIds, refCamelot, refBpm, scan, musicDir, onScan, onLoad } = p;
  const [q, setQ] = useState("");
  const [dropping, setDropping] = useState(false);
  const picker = useRef<HTMLInputElement>(null);
  const [sort, setSort] = useState<{ key: SortKey; dir: 1 | -1 }>({ key: "artist", dir: 1 });
  const [matchOnly, setMatchOnly] = useState(false);
  const [tab, setTab] = useState<LibraryTab>("mine");
  const [sourceFilter, setSourceFilter] = useState<"all" | "local" | "streams">("all");
  const [crate, setCrate] = useState<string>("all");
  const [deletedIds, setDeletedIds] = useState<Set<number>>(() => new Set());
  const [deletingId, setDeletingId] = useState<number | null>(null);
  const [presets, setPresets] = useState<SessionPreset[]>([]);
  const ordered = !!p.order?.active;
  const planPos = useMemo(() => new Map((p.order?.active ? p.order.items : []).map((i) => [i.id, i])), [p.order]);

  useEffect(() => {
    void api.sessionPresets().then(setPresets).catch(() => undefined);
  }, [tracks.length]);

  useEffect(() => {
    setDeletedIds((prev) => {
      if (!prev.size) return prev;
      const ids = new Set(tracks.map((t) => t.id));
      const next = new Set([...prev].filter((id) => ids.has(id)));
      return next.size === prev.size ? prev : next;
    });
  }, [tracks]);

  const visibleTracks = useMemo(() => tracks.filter((t) => !deletedIds.has(t.id)), [tracks, deletedIds]);
  const byId = useMemo(() => new Map(visibleTracks.map((t) => [t.id, t])), [visibleTracks]);
  const localCount = useMemo(() => visibleTracks.filter((t) => !t.source).length, [visibleTracks]);
  const streamCount = useMemo(() => visibleTracks.filter((t) => Boolean(t.source)).length, [visibleTracks]);
  const filtered = useMemo(() => {
    if (sourceFilter === "local") return visibleTracks.filter((t) => !t.source);
    if (sourceFilter === "streams") return visibleTracks.filter((t) => Boolean(t.source));
    return visibleTracks;
  }, [visibleTracks, sourceFilter]);

  const smartCrates = useMemo(() => {
    const crates: { id: string; label: string; count: number }[] = [
      { id: "all", label: "ALL CRATE", count: visibleTracks.length },
    ];
    if (refCamelot && refBpm) {
      const harmCount = visibleTracks.filter(
        (t) => camelotDist(refCamelot, t.camelot) <= 1 && Math.abs(t.bpm / refBpm - 1) <= 0.08,
      ).length;
      crates.push({ id: "harmonic", label: "HARMONIC", count: harmCount });
    }
    const warm = visibleTracks.filter((t) => t.energy < 0.45).length;
    const groove = visibleTracks.filter((t) => t.energy >= 0.45 && t.energy < 0.72).length;
    const peak = visibleTracks.filter((t) => t.energy >= 0.72).length;
    if (warm > 0) crates.push({ id: "warmup", label: "WARMUP", count: warm });
    if (groove > 0) crates.push({ id: "groove", label: "GROOVE", count: groove });
    if (peak > 0) crates.push({ id: "peak", label: "PEAK", count: peak });

    const genreCounts = new Map<string, number>();
    for (const t of visibleTracks) {
      const g = (t.genre || "").trim();
      if (g) genreCounts.set(g, (genreCounts.get(g) ?? 0) + 1);
    }
    const topGenres = [...genreCounts.entries()]
      .sort((a, b) => b[1] - a[1])
      .slice(0, 4);
    for (const [g, cnt] of topGenres) {
      crates.push({ id: `genre:${g}`, label: g.toUpperCase(), count: cnt });
    }
    return crates;
  }, [visibleTracks, refCamelot, refBpm]);

  const rows = useMemo(() => {
    const needle = q.trim().toLowerCase();
    let list = filtered.filter((t) =>
      !needle || `${t.artist} ${t.title} ${t.genre} ${t.camelot} ${Math.round(t.bpm)}`.toLowerCase().includes(needle));
    if (crate === "harmonic" && refCamelot && refBpm) {
      list = list.filter((t) => camelotDist(refCamelot, t.camelot) <= 1 && Math.abs(t.bpm / refBpm - 1) <= 0.08);
    } else if (crate === "warmup") {
      list = list.filter((t) => t.energy < 0.45);
    } else if (crate === "groove") {
      list = list.filter((t) => t.energy >= 0.45 && t.energy < 0.72);
    } else if (crate === "peak") {
      list = list.filter((t) => t.energy >= 0.72);
    } else if (crate.startsWith("genre:")) {
      const g = crate.slice(6).toLowerCase();
      list = list.filter((t) => (t.genre || "").trim().toLowerCase() === g);
    }
    if (matchOnly && refCamelot && refBpm) {
      list = list.filter((t) => camelotDist(refCamelot, t.camelot) <= 1 && Math.abs(t.bpm / refBpm - 1) <= 0.08);
    }
    if (ordered) {
      // SMART ORDER: the table is the queue; tracks outside the plan go last.
      const pos = (t: TrackSummary) => planPos.get(t.id)?.pos ?? 1e6;
      return [...list].sort((a, b) => pos(a) - pos(b));
    }
    return [...list].sort((a, b) => {
      const va = a[sort.key] ?? "";
      const vb = b[sort.key] ?? "";
      if (sort.key === "camelot") return (parseInt(va as string) - parseInt(vb as string) || String(va).localeCompare(String(vb))) * sort.dir;
      return (typeof va === "number" ? (va as number) - (vb as number) : String(va).localeCompare(String(vb))) * sort.dir;
    });
  }, [filtered, q, sort, matchOnly, refCamelot, refBpm, ordered, planPos]);

  const th = (key: SortKey, label: string, cls = "") => (
    <th className={cls} onClick={() => setSort((s) => ({ key, dir: s.key === key ? (-s.dir as 1 | -1) : 1 }))}>
      {label}{sort.key === key ? (sort.dir === 1 ? " ▲" : " ▼") : ""}
    </th>
  );

  return (
    <section
      className={`library panel ${dropping ? "file-drop" : ""}`}
      onDragOver={(e) => {
        if (e.dataTransfer.types.includes("Files")) {
          e.preventDefault();
          setDropping(true);
        }
      }}
      onDragLeave={() => setDropping(false)}
      onDrop={(e) => {
        setDropping(false);
        if (e.dataTransfer.files.length) {
          e.preventDefault();
          p.onAddFiles([...e.dataTransfer.files]);
        }
      }}
    >
      <input
        ref={picker} type="file" multiple hidden
        accept="audio/*,.mp3,.wav,.flac,.aiff,.aif,.m4a,.aac,.ogg,.opus,.webm,.mp4"
        onChange={(e) => {
          if (e.target.files?.length) p.onAddFiles([...e.target.files]);
          e.target.value = "";
        }}
      />
      <header className="panel-head">
        <span className="tabs">
          <button className={`tab tab-mine ${tab === "mine" ? "on" : ""}`} onClick={() => { setTab("mine"); p.onTab("mine"); }}
            title="AUTO mixes your saved library crate">LIBRARY</button>
          <button className={`tab tab-albums ${tab === "albums" ? "on" : ""}`} onClick={() => { setTab("albums"); p.onTab("albums"); }}
            title="Listen to full albums front to back (Purist gapless or Listening Party with MC)">ALBUMS</button>
          <button className={`tab tab-audius ${tab === "audius" ? "on" : ""}`} onClick={() => { setTab("audius"); p.onTab("audius"); }}
            title="AUTO mixes Audius tracks from your search (free, legal, artist-uploaded)">AUDIUS</button>
          <button className={`tab tab-stream ${tab === "stream" ? "on" : ""}`} onClick={() => { setTab("stream"); p.onTab("stream"); }}
            title="Search YouTube Music (Amapiano, R&B, Afro House) or paste YouTube / TikTok links">YOUTUBE / TIKTOK</button>
        </span>
        <button
          className={`btn small order-btn ${ordered ? "on" : ""}`}
          onClick={() => p.onOrder(!ordered, ordered ? undefined : (p.order?.shape ?? "auto"))}
          title="Arrange the whole set: energy arc + smooth key/tempo neighbours. AUTO plays it in order"
        >
          {ordered
            ? `● SMART ORDER ${p.order?.shape === "auto" ? `AUTO->${(p.order.resolved_shape ?? "journey").toUpperCase()}` : (p.order?.shape ?? "AUTO").toUpperCase()}`
            : "SMART ORDER"}
        </button>
        {tab === "albums" ? <span className="dim">Full album listening - Purist gapless or Listening Party with NQ DJ</span>
          : tab === "audius" ? <span className="dim">AUTO mixes from Audius - pick a genre or search an artist</span>
          : tab === "stream" ? <span className="dim">Search YouTube Music tracks, albums &amp; playlists - paste any link to auto-mix</span>
          : <>
        <div className="lib-filter-pills" role="group" aria-label="Library source filter">
          <button
            type="button"
            className={`lib-filter-btn ${sourceFilter === "all" ? "active" : ""}`}
            onClick={() => setSourceFilter("all")}
          >
            ALL ({visibleTracks.length})
          </button>
          <button
            type="button"
            className={`lib-filter-btn ${sourceFilter === "local" ? "active" : ""}`}
            onClick={() => setSourceFilter("local")}
          >
            LOCAL ({localCount})
          </button>
          <button
            type="button"
            className={`lib-filter-btn ${sourceFilter === "streams" ? "active" : ""}`}
            onClick={() => setSourceFilter("streams")}
          >
            STREAMS ({streamCount})
          </button>
        </div>
        <span className="mono dim">{rows.length}/{filtered.length}</span>
        <input className="search" placeholder="search artist, title, key, bpm..." value={q} onChange={(e) => setQ(e.target.value)} />
        <label className="chk" title="Only tracks that mix harmonically with the live deck">
          <input type="checkbox" checked={matchOnly} onChange={(e) => setMatchOnly(e.target.checked)} /> MATCH
        </label>
        <button className="btn small go" onClick={() => picker.current?.click()} disabled={p.upload !== null}
          title="Add music files (or drag them onto the library)">
          {p.upload !== null ? `ADDING ${Math.round(p.upload * 100)}%` : "+ ADD MUSIC"}
        </button>
        <button className="btn small" onClick={p.onOpenFolder} title={`Open ${musicDir}`}>FOLDER</button>
        <button className="btn small" disabled={scan?.running} onClick={(e) => onScan(e.shiftKey)}
          title="New files are picked up automatically. Shift-click to re-analyse everything">
          {scan?.running ? `SCANNING ${scan.done}/${scan.total}` : "SCAN"}
        </button>
        {p.broken.length > 0 && (
          <span className="broken" title={p.broken.map((b) => `${b.title}: ${b.error}`).join("\n")}>
            {p.broken.length} UNREADABLE
          </span>
        )}
        </>}
      </header>
      {tab === "mine" && presets.length > 0 && visibleTracks.length > 0 && (
        <div className="daylist-bar" role="group" aria-label="Daylist Live Sessions">
          <span className="lbl">DAYLIST</span>
          {presets.slice(0, 4).map((pr) => (
            <button
              key={pr.id}
              type="button"
              className="daylist-pill"
              title={pr.subtitle}
              onClick={() => p.onStartSession?.(pr.id)}
            >
              <b>{pr.title}</b>
            </button>
          ))}
        </div>
      )}
      {tab === "mine" && visibleTracks.length > 0 && (
        <div className="crate-bar" role="group" aria-label="Smart Crates">
          <span className="lbl">CRATES</span>
          {smartCrates.map((c) => (
            <button
              key={c.id}
              type="button"
              className={`crate-pill ${crate === c.id ? "active" : ""}`}
              onClick={() => setCrate((cur) => (cur === c.id && c.id !== "all" ? "all" : c.id))}
            >
              <span>{c.label}</span>
              <span className="mono dim">{c.count}</span>
            </button>
          ))}
        </div>
      )}
      {ordered && p.order && (
        <OrderStrip
          order={p.order}
          tracks={byId}
          playingIds={playingIds}
          onShape={(s) => p.onOrder(true, s)}
          onPinNext={(tid) => p.onOrder(true, p.order?.shape ?? "auto", tid)}
          onMixIn={p.onMixIn}
          onReoptimize={() => p.onOrder(true, p.order?.shape ?? "auto")}
          onReorderQueue={p.onReorderQueue}
        />
      )}
      {tab === "albums" && (
        <AlbumsPanel
          album={p.album ?? null}
          onStartLocal={(alb, mode, idx, xf) => p.onStartLocalAlbum?.(alb, mode, idx, xf)}
          onStartOnline={(url, title, artist, mode, xf) => p.onStartOnlineAlbum?.(url, title, artist, mode, xf)}
          onAutoMixCollection={(url, title, artist, kind) => p.onAutoMixCollection?.(url, title, artist, kind)}
          onSetMode={(m, xf) => p.onSetAlbumMode?.(m, xf)}
          onStop={() => p.onStopAlbum?.()}
          onError={p.onError}
        />
      )}
      {tab === "audius" && <AudiusPanel status={p.sourceStatus} onLoad={onLoad} onMixIn={p.onMixIn} onError={p.onError} onStation={(q, g) => p.onStation(q, g, "audius")} refCamelot={refCamelot} refBpm={refBpm} />}
      {tab === "stream" && (
        <StreamPanel
          status={p.sourceStatus}
          onLoad={onLoad}
          onMixIn={p.onMixIn}
          onError={p.onError}
          onStation={(q, g, src) => p.onStation(q, g, src)}
          onAutoMixCollection={p.onAutoMixCollection}
          onStartOnlineAlbum={p.onStartOnlineAlbum}
          onStartForYou={p.onStartForYouMix}
          refCamelot={refCamelot}
          refBpm={refBpm}
        />
      )}
      {tab === "mine" && scan?.running && (
        <div className="scanbar"><div style={{ width: `${scan.total ? (scan.done / scan.total) * 100 : 0}%` }} /><span>{scan.current}</span></div>
      )}
      {tab === "mine" && <div className="table-wrap">
        {visibleTracks.length === 0 ? (
          <div className="empty">
            <p>No tracks analysed yet.</p>
            <p className="dim">MUSIC_DIR = <span className="mono">{musicDir || "?"}</span></p>
            <p className="dim">Press + ADD MUSIC, drag files here, copy them into that folder, or add tracks from AUDIUS / YOUTUBE / TIKTOK.</p>
          </div>
        ) : filtered.length === 0 ? (
          <div className="empty">
            <p>{sourceFilter === "local" ? "No local tracks in your crate yet." : "No saved stream tracks in your crate yet."}</p>
            <p className="dim">
              {sourceFilter === "local"
                ? "Press + ADD MUSIC, drag files here, or switch to ALL / STREAMS to mix saved tracks."
                : "Add tracks from the AUDIUS or YOUTUBE / TIKTOK tabs to save them into your crate."}
            </p>
          </div>
        ) : rows.length === 0 ? (
          <div className="empty">
            <p>No matching tracks found.</p>
            <p className="dim">Try clearing your search filter or turning off MATCH.</p>
          </div>
        ) : (
          <table>
            <thead>
              <tr>{ordered && <th className="num">#</th>}{th("artist", "ARTIST")}{th("title", "TITLE")}{th("bpm", "BPM", "num")}{th("camelot", "KEY", "num")}{th("energy", "ENERGY", "num")}{th("duration", "TIME", "num")}{th("genre", "GENRE")}<th /></tr>
            </thead>
            <tbody>
              {rows.map((t) => {
                const kd = refCamelot ? camelotDist(refCamelot, t.camelot) : null;
                const op = planPos.get(t.id);
                return (
                  <tr
                    key={t.id}
                    draggable
                    className={`${playingIds.includes(t.id) ? "playing" : ""} ${op?.played && !playingIds.includes(t.id) ? "done" : ""}`}
                    onDragStart={(e) => {
                      e.dataTransfer.setData("text/nqdj-track", String(t.id));
                      e.dataTransfer.effectAllowed = "copy";
                    }}
                    onDoubleClick={() => p.onMixIn(t.id)}
                    title="Drag to a deck, or double-click to smoothly mix in"
                  >
                    {ordered && (
                      <td className="num mono dim">
                        {op ? <>{op.pos}<span className={`sdot s${op.smooth ?? "x"}`} /></> : "-"}
                      </td>
                    )}
                    <td>{t.artist}</td>
                    <td className="t-title">
                      <span className="t-title-inner">
                        <span className="ellipsis">{t.title}</span>
                        {t.source && (
                          <span className={`source-tag source-${t.source}`} title={`Saved ${t.source} track`}>
                            {sourceLabel(t.source)}
                          </span>
                        )}
                      </span>
                    </td>
                    <td className="num mono">{t.bpm.toFixed(1)}</td>
                    <td className={`num mono key ${kd === null ? "" : kd === 0 ? "k0" : kd === 1 ? "k1" : kd === 2 ? "k2" : ""}`}>{t.camelot}</td>
                    <td className="num"><span className="ebar"><i style={{ width: `${t.energy * 100}%` }} /></span></td>
                    <td className="num mono dim">{fmtTime(t.duration).slice(0, -2)}</td>
                    <td className="dim">{t.genre}</td>
                    <td className="num row-actions">
                      <button
                        type="button"
                        className={`btn-like ${t.liked ? "on" : ""}`}
                        aria-pressed={!!t.liked}
                        aria-label={`${t.liked ? "Unlike" : "Like"} ${t.title}`}
                        onClick={(e) => { e.stopPropagation(); p.onToggleLike?.(t.id); }}
                        title={t.liked ? "Unlike track" : "Heart track (feeds Taste DNA & Familiar mode)"}
                      >
                        {t.liked ? "♥" : "♡"}
                      </button>
                      {p.onPushQueue && (
                        <>
                          <button className="btn tiny" onClick={() => p.onPushQueue?.(t.id, "next")} title="Play Next in queue">+NEXT</button>
                          <button className="btn tiny" onClick={() => p.onPushQueue?.(t.id, "end")} title="Add to end of queue">+Q</button>
                        </>
                      )}
                      {p.onSampleSong && (
                        <button
                          className="btn tiny sb-lib-sample"
                          onClick={() => p.onSampleSong?.(t.id)}
                          title="Play a Smart Song Sample (best hook/vocal chop) of this song"
                        >
                          SAMPLE
                        </button>
                      )}
                      <button className="btn tiny go" onClick={() => p.onMixIn(t.id)} title="Smoothly mix this track in right now using NQ DJ's transition brain">
                        MIX ▶
                      </button>
                      <button className="btn tiny" onClick={() => onLoad(t.id)} title="Load onto the idle deck / queue next">
                        LOAD
                      </button>
                      <button
                        aria-label={`Remove ${t.title}`}
                        type="button"
                        className="btn-del"
                        title="Remove track from crate"
                        disabled={deletingId === t.id}
                        onDoubleClick={(e) => e.stopPropagation()}
                        onClick={async (e) => {
                          e.stopPropagation();
                          if (deletingId === t.id) return;
                          setDeletingId(t.id);
                          try {
                            await api.deleteTrack(t.id);
                            setDeletedIds((prev) => new Set(prev).add(t.id));
                            await Promise.all([api.library().catch(() => undefined), api.order().catch(() => undefined)]);
                          } catch (err) {
                            p.onError((err as Error).message || "Failed to remove track");
                          } finally {
                            setDeletingId((cur) => (cur === t.id ? null : cur));
                          }
                        }}
                      >
                        ×
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </div>}
    </section>
  );
}
