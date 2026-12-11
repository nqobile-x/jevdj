import { useState, type MouseEvent } from "react";
import type { OrderShape, OrderStatus, TrackSummary } from "../types";

const MAX_BARS = 48;

interface Props {
  order: OrderStatus;
  tracks: Map<number, TrackSummary>;
  playingIds: number[];
  onShape: (shape: OrderShape) => void;
  onPinNext?: (trackId: number) => void;
  onMixIn?: (trackId: number) => void;
  onReoptimize?: () => void;
  onReorderQueue?: (ids: number[]) => void;
}

const SHAPES: { id: OrderShape; label: string; tip: string }[] = [
  { id: "auto", label: "AUTO", tip: "Auto-selects the best energy arc from your crate, live track, and room vibe" },
  { id: "journey", label: "JOURNEY", tip: "Warm up, build to a peak, bring it home" },
  { id: "build", label: "BUILD", tip: "Start easy, climb all the way" },
  { id: "peak", label: "PEAK TIME", tip: "The hottest tracks first, all together" },
  { id: "wave", label: "WAVE", tip: "Multi-peak festival wave: peak, breather valley, main climax, cool-down" },
  { id: "chill", label: "CHILL", tip: "Deep afterhours cruise: smooth mid-to-low energy and harmonic locks" },
];
const SMOOTH = ["rough", "okay", "smooth", "seamless"];

function fmtSetDuration(sec: number | undefined): string | null {
  if (!sec || sec <= 0) return null;
  const mins = Math.max(1, Math.round(sec / 60));
  return mins >= 60 ? `${Math.floor(mins / 60)}h ${mins % 60}m` : `${mins}m`;
}

/** The planned set as an energy arc: one bar per track, target energy tick, and interactive pin/mix actions. */
export function OrderStrip({ order, tracks, playingIds, onShape, onPinNext, onMixIn, onReoptimize, onReorderQueue }: Props) {
  const [queueOpen, setQueueOpen] = useState(true);
  const [dragId, setDragId] = useState<number | null>(null);
  const items = order.items;
  const upcoming = items.filter((i) => !i.played && !playingIds.includes(i.id));
  const rawNextIdx = items.findIndex((i) => !i.played && !playingIds.includes(i.id));
  const nextItem = rawNextIdx >= 0 ? items[rawNextIdx] : undefined;
  const nextId = nextItem?.id;
  const nextIdx = Math.max(0, rawNextIdx);
  const winStart = items.length <= MAX_BARS
    ? 0
    : Math.min(Math.max(0, nextIdx - 6), items.length - MAX_BARS);
  const visibleItems = items.slice(winStart, winStart + MAX_BARS);
  const nextTrack = nextId !== undefined ? tracks.get(nextId) : undefined;
  const durLabel = fmtSetDuration(order.duration_s);

  const moveQueueItem = (trackId: number, dir: -1 | 1) => {
    if (!onReorderQueue) return;
    const allIds = items.map((i) => i.id);
    const upIds = upcoming.map((i) => i.id);
    const ui = upIds.indexOf(trackId);
    const targetUi = ui + dir;
    if (ui < 0 || targetUi < 0 || targetUi >= upIds.length) return;
    const targetTrackId = upIds[targetUi];
    const ai = allIds.indexOf(trackId);
    const bi = allIds.indexOf(targetTrackId);
    if (ai < 0 || bi < 0) return;
    const copy = [...allIds];
    copy[ai] = targetTrackId;
    copy[bi] = trackId;
    onReorderQueue(copy);
  };

  const dropOnQueueItem = (targetId: number) => {
    if (!onReorderQueue || dragId === null || dragId === targetId) return;
    const allIds = items.map((i) => i.id);
    const fromIdx = allIds.indexOf(dragId);
    const toIdx = allIds.indexOf(targetId);
    if (fromIdx < 0 || toIdx < 0) return;
    const copy = [...allIds];
    const [moved] = copy.splice(fromIdx, 1);
    copy.splice(toIdx, 0, moved);
    setDragId(null);
    onReorderQueue(copy);
  };

  const removeQueueItem = (trackId: number) => {
    if (!onReorderQueue) return;
    onReorderQueue(items.filter((i) => i.id !== trackId).map((i) => i.id));
  };

  const pickBar = (e: MouseEvent<HTMLDivElement>) => {
    const el = (e.target as HTMLElement).closest<HTMLElement>("[data-track-id]");
    if (!el || el.dataset.actionable !== "1") return null;
    const tid = Number(el.dataset.trackId);
    return Number.isFinite(tid) && tid > 0 ? tid : null;
  };

  return (
    <div className="order-strip">
      <div className="order-head">
        <span className="order-title">SMART ORDER</span>
        <span className="seg">
          {SHAPES.map((s) => {
            const label = s.id === "auto" && order.shape === "auto" && order.resolved_shape
              ? `AUTO · ${order.resolved_shape.toUpperCase()}`
              : s.label;
            return (
              <button key={s.id} className={`seg-btn ${order.shape === s.id ? "on" : ""}`} aria-pressed={order.shape === s.id} title={s.tip} onClick={() => onShape(s.id)}>
                {label}
              </button>
            );
          })}
        </span>
        <span className="mono dim order-stats">
          {items.length} tracks · {order.scope === "stream" ? "YouTube/TikTok station" : order.scope === "audius" ? "Audius station" : "your library"}
          {items.length > visibleItems.length && <> · <span>bars {winStart + 1}-{winStart + visibleItems.length}</span></>}
          {order.smooth_pct !== null && <> · <b className="ok">{order.smooth_pct}%</b> smooth</>}
          {order.harmonic_pct != null && <> · <b className="harm">{order.harmonic_pct}%</b> harmonic</>}
          {durLabel && <> · <span>{durLabel}</span></>}
        </span>
        {(nextTrack || onReoptimize) && (
          <div className="order-actions">
            {nextTrack && (
              <span
                className="order-next-pill ellipsis"
                title={`${nextTrack.artist ? `${nextTrack.artist} - ` : ""}${nextTrack.title}`}
              >
                <b className="lbl">NEXT</b>{" "}
                <span>{nextTrack.artist ? `${nextTrack.artist} - ` : ""}{nextTrack.title}</span>
                <span className="mono dim"> · {nextTrack.camelot} · {Math.round(nextTrack.bpm)} BPM</span>
              </span>
            )}
            {nextTrack && onMixIn && (
              <button
                type="button"
                className="btn tiny go"
                onClick={() => onMixIn(nextTrack.id)}
                title="Smoothly mix into this next track right now"
              >
                MIX NEXT ▶
              </button>
            )}
            {onReoptimize && (
              <button
                type="button"
                className="btn tiny"
                onClick={onReoptimize}
                title="Re-optimize the remaining track order"
              >
                RE-ORDER
              </button>
            )}
            {upcoming.length > 0 && (
              <button
                type="button"
                className={`btn tiny ${queueOpen ? "on" : ""}`}
                onClick={() => setQueueOpen((v) => !v)}
                title="Show or hide the editable Up Next queue"
              >
                QUEUE ({upcoming.length})
              </button>
            )}
          </div>
        )}
      </div>
      {items.length === 0 ? (
        <div className="dim order-empty">{order.scope !== "library" ? "Preparing station tracks to arrange..." : "No analysed tracks to arrange yet"}</div>
      ) : (
        <>
          <div
            className="order-bars"
            onClick={(e) => {
              const tid = pickBar(e);
              if (tid !== null) onPinNext?.(tid);
            }}
            onDoubleClick={(e) => {
              const tid = pickBar(e);
              if (tid !== null) onMixIn?.(tid);
            }}
          >
            {visibleItems.map((i) => {
              const t = tracks.get(i.id);
              const live = playingIds.includes(i.id);
              const actionable = !i.played && !live;
              const cls = `obar phase-${i.phase ?? "build"} ${i.played && !live ? "played" : ""} ${live ? "live" : ""} ${i.id === nextId ? "next" : ""} ${actionable ? "can-act" : ""}`;
              const details: string[] = [];
              if (i.smooth !== null) details.push(`mix in: ${SMOOTH[i.smooth]}`);
              if (i.key_dist != null) details.push(`key dist: ${i.key_dist}`);
              if (i.bpm_delta != null) details.push(`BPM delta: ${i.bpm_delta}%`);
              const tip = `${i.pos}. ${t ? `${t.artist} - ${t.title}` : `track ${i.id}`}\n` +
                `${t ? `${Math.round(t.bpm)} BPM · ${t.camelot} · ` : ""}energy ${Math.round(i.energy * 100)}` +
                (i.target_energy != null ? ` (target ${Math.round(i.target_energy * 100)})` : "") +
                (i.phase ? ` · ${i.phase}` : "") +
                (details.length ? `\n${details.join(" · ")}` : "") +
                (actionable ? "\nclick to set next, double-click to mix in" : "");
              return (
                <div
                  key={i.id}
                  className={cls}
                  title={tip}
                  data-track-id={i.id}
                  data-actionable={actionable ? "1" : "0"}
                  data-pos={i.pos}
                >
                  <div className="obar-track">
                    <i style={{ height: `${Math.max(8, i.energy * 100)}%` }} />
                    {i.target_energy != null && (
                      <span className="otarget" style={{ bottom: `${Math.max(4, Math.min(98, i.target_energy * 100))}%` }} />
                    )}
                  </div>
                  <span className={`sdot s${i.smooth ?? "x"}`} />
                </div>
              );
            })}
          </div>
          {queueOpen && upcoming.length > 0 && (
            <div className="upnext-queue" aria-label="Up Next Queue">
              <span className="lbl">UP NEXT</span>
              <div className="upnext-list">
                {upcoming.slice(0, 6).map((i, idx) => {
                  const t = tracks.get(i.id);
                  if (!t) return null;
                  return (
                    <div
                      key={i.id}
                      className={`upnext-item ${idx === 0 ? "first" : ""} ${dragId === i.id ? "dragging" : ""}`}
                      draggable={!!onReorderQueue}
                      onDragStart={() => setDragId(i.id)}
                      onDragOver={(e) => {
                        if (dragId !== null) e.preventDefault();
                      }}
                      onDrop={() => dropOnQueueItem(i.id)}
                      onDragEnd={() => setDragId(null)}
                      title={`${t.artist ? `${t.artist} - ` : ""}${t.title} (${Math.round(t.bpm)} BPM · ${t.camelot}) - drag to reorder`}
                    >
                      <span className="upnext-num mono">{idx + 1}</span>
                      <span className="upnext-name ellipsis">{t.artist ? `${t.artist} - ` : ""}{t.title}</span>
                      <span className="upnext-meta mono dim">{Math.round(t.bpm)}·{t.camelot}</span>
                      {onReorderQueue && idx > 0 && (
                        <button type="button" className="upnext-btn" onClick={() => moveQueueItem(i.id, -1)} title="Move up">▲</button>
                      )}
                      {onReorderQueue && idx < upcoming.length - 1 && (
                        <button type="button" className="upnext-btn" onClick={() => moveQueueItem(i.id, 1)} title="Move down">▼</button>
                      )}
                      {onPinNext && idx > 0 && (
                        <button type="button" className="upnext-btn" onClick={() => onPinNext(i.id)} title="Lock as next track">PIN</button>
                      )}
                      {onMixIn && (
                        <button type="button" className="upnext-btn go" onClick={() => onMixIn(i.id)} title="Mix in right now" aria-label="Mix in right now">▶</button>
                      )}
                      {onReorderQueue && (
                        <button type="button" className="upnext-btn del" onClick={() => removeQueueItem(i.id)} title="Remove from queue" aria-label="Remove from queue">×</button>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}
