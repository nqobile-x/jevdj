/**
 * One place for every animation loop, so the booth is easy on a laptop battery:
 * - each loop draws at the rate it needs instead of the screen's full 60 fps, less again on battery;
 * - nothing is drawn while the window is minimised or hidden. The desktop app keeps the page "visible"
 *   when minimised so the mix never stutters, so it sets data-minimised on <html> for us instead.
 * Audio never depends on these loops.
 */

const ON_BATTERY_FPS = 24;
let onBattery = false;

type Battery = EventTarget & { charging: boolean };
void (navigator as Navigator & { getBattery?: () => Promise<Battery> }).getBattery?.().then((b) => {
  const read = () => { onBattery = !b.charging; };
  read();
  b.addEventListener("chargingchange", read);
}).catch(() => undefined);

const asleep = () => document.hidden || document.documentElement.dataset.minimised === "1";

/** Call `draw` up to `fps` times a second while the window can be seen. Returns the stop function. */
export function onFrame(draw: (t: number) => void, fps = 30): () => void {
  let raf = 0;
  let timer = 0;
  let last = 0;
  const loop = (t: number) => {
    if (asleep()) {
      timer = window.setTimeout(() => { raf = requestAnimationFrame(loop); }, 500);
      return;
    }
    const rate = onBattery ? Math.min(fps, ON_BATTERY_FPS) : fps;
    if (t - last >= 1000 / rate - 4) {
      last = t;
      draw(t);
    }
    raf = requestAnimationFrame(loop);
  };
  raf = requestAnimationFrame(loop);
  return () => {
    cancelAnimationFrame(raf);
    clearTimeout(timer);
  };
}
