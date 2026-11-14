import type { MouseEvent } from "react";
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
export function OrderStrip({ order, tracks, playingIds, onShape, onPinNext, onMixIn, onReoptimize }: Props) {
  const items = order.items;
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
              <button key={s.id} className={`seg-btn ${order.shape === s.id ? "on" : ""}`} title={s.tip} onClick={() => onShape(s.id)}>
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
          </div>
        )}
      </div>
      {items.length === 0 ? (
        <div className="dim order-empty">{order.scope !== "library" ? "Preparing station tracks to arrange..." : "No analysed tracks to arrange yet"}</div>
      ) : (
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
      )}
    </div>
  );
}
