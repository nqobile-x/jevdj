import { useEffect, useRef } from "react";

export interface NowPlaying {
  title: string;
  artist?: string | null;
  album?: string | null;
  artwork?: string | null;
}

export interface NowPlayingControls {
  play: () => void;
  pause: () => void;
  next: () => void;
}

/**
 * Lock screen, headphone buttons and keyboard media keys: show the live track and route
 * play/pause and next to the booth (next = mix the next track in, like M).
 */
export function useMediaSession(track: NowPlaying | null, playing: boolean, controls: NowPlayingControls): void {
  const ctl = useRef(controls);
  ctl.current = controls;

  useEffect(() => {
    if (!("mediaSession" in navigator)) return;
    const ms = navigator.mediaSession;
    const handlers: [MediaSessionAction, MediaSessionActionHandler][] = [
      ["play", () => ctl.current.play()],
      ["pause", () => ctl.current.pause()],
      ["nexttrack", () => ctl.current.next()],
    ];
    for (const [action, fn] of handlers) {
      try {
        ms.setActionHandler(action, fn);
      } catch {
        // Older browsers reject actions they do not know; the rest still work.
      }
    }
    return () => {
      for (const [action] of handlers) {
        try {
          ms.setActionHandler(action, null);
        } catch {
          /* ignore */
        }
      }
    };
  }, []);

  useEffect(() => {
    if (!("mediaSession" in navigator)) return;
    const ms = navigator.mediaSession;
    if (!track) {
      ms.metadata = null;
      ms.playbackState = "none";
      return;
    }
    ms.metadata = new MediaMetadata({
      title: track.title,
      artist: track.artist ?? "",
      album: track.album ?? "NQ DJ",
      artwork: track.artwork ? [{ src: track.artwork, sizes: "512x512" }] : [{ src: "/favicon.svg", type: "image/svg+xml" }],
    });
    ms.playbackState = playing ? "playing" : "paused";
  }, [track?.title, track?.artist, track?.album, track?.artwork, playing]);
}

/**
 * Keep the screen (and so the laptop) awake while AUTO is mixing, so a long set does not stop
 * when the machine goes to sleep. The browser drops the lock when the tab is hidden; take it again
 * when the tab comes back.
 */
export function useWakeLock(active: boolean): void {
  useEffect(() => {
    if (!active || !("wakeLock" in navigator)) return;
    let lock: WakeLockSentinel | null = null;
    let pending = false; // one request at a time, so no lock is ever orphaned
    let cancelled = false;
    const take = () => {
      if (cancelled || pending || document.visibilityState !== "visible") return;
      if (lock && !lock.released) return;
      pending = true;
      navigator.wakeLock.request("screen").then((l) => {
        if (cancelled) void l.release();
        else lock = l;
      }).catch(() => undefined) // denied or unsupported: the set still plays, the screen may sleep
        .finally(() => {
          pending = false;
        });
    };
    take();
    document.addEventListener("visibilitychange", take);
    return () => {
      cancelled = true;
      document.removeEventListener("visibilitychange", take);
      void lock?.release();
    };
  }, [active]);
}
