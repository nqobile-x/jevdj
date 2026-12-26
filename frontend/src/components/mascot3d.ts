import {
  AmbientLight, BufferGeometry, CapsuleGeometry, CatmullRomCurve3, Color, CylinderGeometry, DataTexture,
  DirectionalLight, DynamicDrawUsage, Float32BufferAttribute, Group, InstancedMesh, Matrix4, Mesh, MeshBasicMaterial,
  MeshToonMaterial, NearestFilter, Object3D, PerspectiveCamera, PointLight, Points, PointsMaterial, Quaternion,
  RedFormat, Scene, SphereGeometry, TorusGeometry, TubeGeometry, Vector3, WebGLRenderer,
} from "three";
import type { MascotMood } from "./Mascot";

/**
 * Nqobo in 3D: the cheetah DJ, his decks and a ring of light that is the live spectrum.
 * Everything is built from simple shapes in code (no model or texture files) and drawn by the
 * laptop's own graphics chip at a low resolution cap, so it costs little memory, disk or battery.
 * The caller decides how often to draw (see frames.ts).
 */

export interface MascotState {
  mood: MascotMood;
  bpm: number;
  /** 0 = deck A is live, 1 = deck B: he leans toward it. */
  crossfader: number;
  onAir: boolean;
  /** Colour of the light behind him, from the genre playing. */
  accent: string;
  calm: boolean; // prefers-reduced-motion
}

const FUR = 0xe8952a;
const CREAM = 0xf8e8c8;
const INK = 0x1a110a;
const JACKET = 0x2b3a4f;
const AMBER = 0xffb000;
const CYAN = 0x00e5ff;
const RED = 0xff3b4d;
const GREEN = 0x39ff88;
const RING = 56;
const PLATE = 7;
const SPARKS = 36;

const lerp = (a: number, b: number, k: number) => a + (b - a) * k;

export class Mascot3D {
  private renderer: WebGLRenderer;
  private scene = new Scene();
  private camera = new PerspectiveCamera(27, 1, 0.1, 40);
  private head = new Group();
  private body = new Group();
  private ears: Object3D[] = [];
  private eyes: Group[] = [];
  private pupils: Object3D[] = [];
  private mouth!: Mesh;
  private jaw!: Mesh;
  private paws: Group[] = [];
  private arms: Mesh[] = [];
  private platters: Group[] = [];
  private tail!: Group;
  private ring!: InstancedMesh;
  private plate!: InstancedMesh;
  private sparks!: Points;
  private sparkLife = new Float32Array(SPARKS);
  private led!: MeshBasicMaterial;
  private glow = new PointLight(AMBER, 0, 9);
  private accent = new Color(AMBER);
  private accentTo = new Color(AMBER);
  private ringLevels = new Float32Array(RING / 2);
  private plateLevels = new Float32Array(PLATE);
  private bass = 0;
  private talk = 0;
  private beat = 0;
  private blinkAt = 2;
  private last = 0;
  private wake = 0; // 0 asleep .. 1 awake
  private readonly m = new Matrix4();
  private readonly q = new Quaternion();
  private readonly v = new Vector3();
  private readonly s = new Vector3();
  private readonly c = new Color();
  private readonly toon: DataTexture;
  private size = "";

  constructor(private canvas: HTMLCanvasElement) {
    this.renderer = new WebGLRenderer({ canvas, alpha: true, antialias: true, powerPreference: "low-power" });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.5));
    this.toon = new DataTexture(new Uint8Array([60, 120, 185, 235]), 4, 1, RedFormat);
    this.toon.minFilter = this.toon.magFilter = NearestFilter;
    this.toon.needsUpdate = true;
    this.camera.position.set(0, 0.7, 6.9);
    this.camera.lookAt(0, -0.02, 0);
    this.build();
  }

  // ------------------------------------------------------------ building him

  private mat(color: number, emissive = 0): MeshToonMaterial {
    return new MeshToonMaterial({ color, gradientMap: this.toon, emissive, emissiveIntensity: emissive ? 0.9 : 0 });
  }

  private add(parent: Object3D, geo: BufferGeometry, mat: MeshToonMaterial | MeshBasicMaterial, pos: [number, number, number],
    scale: [number, number, number] = [1, 1, 1], rot: [number, number, number] = [0, 0, 0]): Mesh {
    const mesh = new Mesh(geo, mat);
    mesh.position.set(...pos);
    mesh.scale.set(...scale);
    mesh.rotation.set(...rot);
    parent.add(mesh);
    return mesh;
  }

  private build(): void {
    const { scene, head, body } = this;
    // A key light from the front, then the two deck colours as rim lights: amber from A, cyan from B.
    scene.add(new AmbientLight(0xffffff, 0.75));
    const key = new DirectionalLight(0xfff2dd, 2.0);
    key.position.set(0.6, 3, 5);
    const rimA = new DirectionalLight(AMBER, 2.4);
    rimA.position.set(-5, 1.5, -2.5);
    const rimB = new DirectionalLight(CYAN, 2.4);
    rimB.position.set(5, 1.5, -2.5);
    this.glow.position.set(0, 0.6, -1.2);
    scene.add(key, rimA, rimB, this.glow, body);

    const ball = new SphereGeometry(1, 28, 20);
    const small = new SphereGeometry(1, 12, 8);
    const fur = this.mat(FUR);
    const cream = this.mat(CREAM);
    const ink = this.mat(INK);
    const jacket = this.mat(JACKET);
    const amber = new MeshBasicMaterial({ color: AMBER });
    const cyan = new MeshBasicMaterial({ color: CYAN });

    // Head
    head.position.set(0, 0.62, 0);
    body.add(head);
    this.add(head, ball, fur, [0, 0, 0], [0.96, 0.9, 0.86]);
    this.add(head, ball, fur, [-0.44, -0.3, 0.3], [0.44, 0.38, 0.42]); // cheeks
    this.add(head, ball, fur, [0.44, -0.3, 0.3], [0.44, 0.38, 0.42]);
    this.add(head, ball, cream, [-0.17, -0.34, 0.74], [0.25, 0.2, 0.2]); // muzzle
    this.add(head, ball, cream, [0.17, -0.34, 0.74], [0.25, 0.2, 0.2]);
    this.jaw = this.add(head, ball, cream, [0, -0.54, 0.6], [0.26, 0.15, 0.22]);
    this.mouth = this.add(head, ball, new MeshBasicMaterial({ color: 0x3a0f12 }), [0, -0.5, 0.76], [0.15, 0.02, 0.09]);
    this.add(head, ball, ink, [0, -0.19, 0.93], [0.12, 0.08, 0.07]);
    for (const side of [-1, 1]) { // the little smile under his nose
      const lip = new CatmullRomCurve3([new Vector3(0, -0.3, 0.95), new Vector3(side * 0.08, -0.42, 0.95), new Vector3(side * 0.24, -0.4, 0.92)]);
      this.add(head, new TubeGeometry(lip, 10, 0.016, 6), ink, [0, 0, 0]);
    }

    for (const side of [-1, 1]) {
      // Ears
      const ear = new Group();
      ear.position.set(side * 0.58, 0.68, -0.05);
      ear.rotation.z = -side * 0.38;
      this.add(ear, ball, fur, [0, 0.06, 0], [0.25, 0.29, 0.13]);
      this.add(ear, ball, ink, [0, 0.06, 0.07], [0.16, 0.19, 0.09]);
      head.add(ear);
      this.ears.push(ear);
      // Eyes: the group squashes to blink
      const eye = new Group();
      eye.position.set(side * 0.35, 0.09, 0.755);
      eye.rotation.set(-0.05, side * 0.3, side * 0.16);
      this.add(eye, ball, ink, [0, 0.01, -0.03], [0.25, 0.235, 0.12]);
      this.add(eye, ball, new MeshBasicMaterial({ color: 0xfff8ea }), [0, 0, 0.02], [0.2, 0.185, 0.105]);
      const pupil = new Group();
      this.add(pupil, ball, new MeshBasicMaterial({ color: 0xc46a00 }), [-side * 0.02, 0, 0.075], [0.125, 0.135, 0.06]);
      this.add(pupil, ball, new MeshBasicMaterial({ color: 0x0b0704 }), [-side * 0.02, 0, 0.105], [0.078, 0.092, 0.05]);
      this.add(pupil, small, new MeshBasicMaterial({ color: 0xffffff }), [0.03, 0.055, 0.15], [0.034, 0.034, 0.02]);
      eye.add(pupil);
      head.add(eye);
      this.eyes.push(eye);
      this.pupils.push(pupil);
      // Brow and the cheetah's tear mark
      this.add(head, small, cream, [side * 0.33, 0.36, 0.74], [0.13, 0.05, 0.05], [0, 0, side * 0.2]);
      const tear = new CatmullRomCurve3([
        new Vector3(side * 0.2, -0.02, 0.87), new Vector3(side * 0.25, -0.18, 0.88), new Vector3(side * 0.36, -0.34, 0.83),
        new Vector3(side * 0.42, -0.5, 0.7),
      ]);
      this.add(head, new TubeGeometry(tear, 14, 0.032, 6), ink, [0, 0, 0]);
      // Headphones: amber on the A side, cyan on the B side, like the decks
      const cup = new CylinderGeometry(0.33, 0.33, 0.2, 28);
      this.add(head, cup, this.mat(0x35445a), [side * 0.98, 0.0, 0.02], [1, 1, 1], [0, 0, Math.PI / 2]);
      this.add(head, new TorusGeometry(0.24, 0.035, 8, 28), side < 0 ? amber : cyan, [side * 1.09, 0, 0.02], [1, 1, 1], [0, Math.PI / 2, 0]);
    }
    this.add(head, new TorusGeometry(1.0, 0.065, 8, 40, Math.PI), this.mat(0x35445a), [0, 0.05, 0.0], [1, 1.04, 1]);
    this.led = new MeshBasicMaterial({ color: GREEN });
    this.add(head, small, this.led, [0.95, 0.27, 0.22], [0.045, 0.045, 0.045]);

    // Spots: pressed onto the skull
    for (const [az, el, r] of [
      [-0.55, 0.95, 0.06], [-0.2, 0.86, 0.05], [0.2, 0.86, 0.05], [0.55, 0.95, 0.06], [0, 1.08, 0.055], [-0.32, 1.18, 0.045],
      [0.32, 1.18, 0.045], [-0.95, 0.62, 0.05], [0.95, 0.62, 0.05], [-1.0, 0.2, 0.05], [1.0, 0.2, 0.05], [0, 0.66, 0.04],
    ] as const) {
      const dir = this.v.set(Math.sin(az) * Math.cos(el), Math.sin(el), Math.cos(az) * Math.cos(el));
      this.add(head, small, ink, [dir.x * 0.95, dir.y * 0.89, dir.z * 0.85], [r, r, r * 0.6]);
    }

    // Jacket, collar and the chest plate that shows the live spectrum
    this.add(body, ball, jacket, [0, -0.98, -0.12], [1.02, 0.8, 0.62]);
    this.add(body, new TorusGeometry(0.42, 0.1, 10, 28), this.mat(0x263041), [0, -0.33, 0.0], [1, 0.9, 1], [Math.PI / 2 - 0.25, 0, 0]);
    for (const side of [-1, 1]) { // a neon stripe down each shoulder, in that side's deck colour
      const seam = new CatmullRomCurve3([new Vector3(side * 0.4, -0.36, 0.22), new Vector3(side * 0.66, -0.62, 0.4), new Vector3(side * 0.68, -1.1, 0.42)]);
      this.add(body, new TubeGeometry(seam, 12, 0.022, 6), side < 0 ? amber : cyan, [0, 0, 0]);
    }
    this.add(body, new CylinderGeometry(0.4, 0.4, 0.05, 6), this.mat(0x07090c), [0, -0.82, 0.53], [1.15, 1, 0.62], [Math.PI / 2, 0, 0]);
    this.plate = this.bars(PLATE, 0.075, 0.03);
    this.plate.position.set(0, -0.93, 0.57);
    body.add(this.plate);

    // Tail, swaying behind him
    this.tail = new Group();
    this.tail.position.set(0.75, -1.2, -0.7);
    const tail = new CatmullRomCurve3([new Vector3(0, 0, 0), new Vector3(0.55, 0.3, 0), new Vector3(0.75, 1.0, 0), new Vector3(0.45, 1.5, 0)]);
    this.add(this.tail, new TubeGeometry(tail, 20, 0.085, 8), fur, [0, 0, 0]);
    this.add(this.tail, small, ink, [0.45, 1.5, 0], [0.12, 0.15, 0.12]);
    this.add(this.tail, small, ink, [0.7, 1.12, 0], [0.1, 0.05, 0.1]);
    this.add(this.tail, small, ink, [0.7, 0.75, 0], [0.1, 0.05, 0.1]);
    body.add(this.tail);

    // Decks: two platters that turn at the speed of the music, and his paws on them
    for (const side of [-1, 1]) {
      const colour = side < 0 ? amber : cyan;
      const platter = new Group();
      platter.position.set(side * 0.98, -1.52, 0.95);
      platter.rotation.x = 0.42;
      const disc = new Group();
      this.add(disc, new CylinderGeometry(0.62, 0.66, 0.1, 40), this.mat(0x0c1016), [0, 0, 0]);
      this.add(disc, new TorusGeometry(0.6, 0.022, 8, 48), colour, [0, 0.055, 0], [1, 1, 1], [Math.PI / 2, 0, 0]);
      this.add(disc, new CylinderGeometry(0.2, 0.2, 0.02, 24), colour, [0, 0.06, 0]);
      this.add(disc, new CylinderGeometry(0.02, 0.02, 0.36, 6), new MeshBasicMaterial({ color: 0xffffff }), [0, 0.06, 0.38], [1, 1, 1], [Math.PI / 2, 0, 0]);
      platter.add(disc);
      scene.add(platter);
      this.platters.push(disc);

      const arm = this.add(body, new CapsuleGeometry(0.17, 0.6, 4, 12), jacket, [0, 0, 0]);
      this.arms.push(arm);
      const paw = new Group();
      this.add(paw, ball, fur, [0, 0, 0], [0.21, 0.16, 0.22]);
      for (const x of [-0.1, 0, 0.1]) this.add(paw, small, cream, [x, -0.02, 0.18], [0.055, 0.055, 0.06]);
      this.add(paw, new TorusGeometry(0.17, 0.035, 6, 20), colour, [0, 0.06, -0.12], [1, 1, 1], [0.5, 0, 0]);
      body.add(paw);
      this.paws.push(paw);
    }
    this.add(scene, new CylinderGeometry(2.6, 2.7, 0.3, 48, 1, false), this.mat(0x10161f), [0, -1.86, 0.4], [1, 1, 0.55]);

    // The ring of light behind him: the live spectrum, mirrored left and right
    this.ring = this.bars(RING, 0.055, 0.03);
    this.ring.position.set(0, 0.42, -1.5);
    scene.add(this.ring);

    const spots = new Float32BufferAttribute(new Float32Array(SPARKS * 3), 3);
    spots.setUsage(DynamicDrawUsage);
    const geo = new BufferGeometry();
    geo.setAttribute("position", spots);
    this.sparks = new Points(geo, new PointsMaterial({ color: AMBER, size: 0.07, transparent: true, opacity: 0.85, depthWrite: false }));
    this.sparks.frustumCulled = false;
    for (let i = 0; i < SPARKS; i++) spots.setXYZ(i, 0, -50, 0);
    scene.add(this.sparks);
  }

  private bars(n: number, w: number, d: number): InstancedMesh {
    const geo = new CylinderGeometry(w / 2, w / 2, 1, 6);
    geo.scale(1, 1, d / w);
    geo.translate(0, 0.5, 0); // grows from its foot
    const mesh = new InstancedMesh(geo, new MeshBasicMaterial({ transparent: true, opacity: 0.95 }), n);
    mesh.instanceMatrix.setUsage(DynamicDrawUsage);
    mesh.frustumCulled = false;
    for (let i = 0; i < n; i++) mesh.setColorAt(i, this.c.set(0xffffff));
    return mesh;
  }

  // ------------------------------------------------------------ one frame

  /** `t` in ms, `spectrum` = byte frequency data of the master output. */
  draw(t: number, spectrum: Uint8Array, st: MascotState): void {
    this.fit();
    const now = t / 1000;
    const dt = Math.min(0.1, this.last ? now - this.last : 0.03);
    this.last = now;
    const asleep = st.mood === "sleep";
    const ease = (speed: number) => 1 - Math.exp(-speed * dt);
    this.wake = lerp(this.wake, asleep ? 0 : 1, ease(4));

    // What the music is doing
    const kick = (spectrum[1] + spectrum[2] + spectrum[3] + spectrum[4]) / 1020;
    const hit = kick > this.bass + 0.12 && kick > 0.45;
    this.bass = kick > this.bass ? kick : lerp(this.bass, kick, ease(9));
    let voice = 0;
    for (let i = 14; i < 90; i++) voice += spectrum[i];
    this.talk = lerp(this.talk, voice / (76 * 255), ease(22));

    const bpm = st.bpm > 0 ? st.bpm : 0;
    if (!asleep && bpm) this.beat += (dt * bpm) / 60;
    // Down on the beat, back up between them; hype and mixing nod harder.
    const swing = st.calm || asleep || !bpm ? 0 : Math.pow(Math.abs(Math.cos(this.beat * Math.PI)), 1.6);
    const force = st.mood === "hype" ? 1.7 : st.mood === "mixing" ? 1.25 : st.mood === "talking" ? 0.55 : st.mood === "listening" ? 0.15 : 0.9;
    const nod = swing * force;
    const lean = (st.crossfader - 0.5) * 2;

    // Head and body
    const look = st.mood === "thinking" ? Math.sin(now * 2.1) : 0;
    const h = this.head;
    h.rotation.x = lerp(h.rotation.x, (asleep ? 0.24 : st.mood === "listening" ? 0.1 : 0) + nod * 0.13, ease(st.calm ? 5 : 18));
    h.rotation.y = lerp(h.rotation.y, asleep ? 0.12 : lean * 0.24 + look * 0.3, ease(4));
    h.rotation.z = lerp(h.rotation.z, asleep ? 0.2 : st.mood === "thinking" ? 0.16 : st.mood === "listening" ? -0.16 : -lean * 0.05, ease(4));
    h.position.y = lerp(h.position.y, 0.62 - nod * 0.07 - (asleep ? 0.12 : 0), ease(18));
    this.body.rotation.y = lerp(this.body.rotation.y, lean * 0.1, ease(3));
    this.body.position.x = lerp(this.body.position.x, lean * 0.1, ease(3));
    this.body.position.y = lerp(this.body.position.y, -nod * 0.045 + Math.sin(now * 1.5) * 0.012, ease(14));
    this.body.position.z = lerp(this.body.position.z, st.mood === "listening" ? 0.35 : 0, ease(4));
    this.tail.rotation.z = Math.sin(this.beat * Math.PI * 0.5 + now * 0.5) * (st.calm ? 0.03 : 0.16) * this.wake;

    // Eyes: blink now and then, drift while thinking, closed for a nap
    if (now > this.blinkAt + 0.14) this.blinkAt = now + 2 + Math.random() * 3.5;
    const open = asleep ? 0.07 : now > this.blinkAt ? 0.08 : st.mood === "hype" || st.mood === "listening" ? 1.12 : 1;
    for (const eye of this.eyes) eye.scale.y = lerp(eye.scale.y, open, ease(30));
    for (const p of this.pupils) {
      p.position.x = lerp(p.position.x, look * 0.06 + lean * 0.03, ease(8));
      p.position.y = lerp(p.position.y, st.mood === "thinking" ? 0.05 : 0, ease(8));
    }
    this.ears.forEach((ear, i) => {
      const side = i ? 1 : -1;
      const perk = st.mood === "listening" ? 0.16 : asleep ? 0.75 : 0.38 + Math.max(0, Math.sin(now * 0.9 + i * 2) - 0.93) * 4;
      ear.rotation.z = lerp(ear.rotation.z, -side * perk, ease(9));
      ear.scale.setScalar(lerp(ear.scale.x, st.mood === "listening" ? 1.18 : 1, ease(9)));
    });

    // Mouth: follows the voice when he talks, a grin when the room is up
    const speak = st.mood === "talking" ? Math.min(1, 0.12 + this.talk * 2.2) : st.mood === "hype" ? 0.8 : 0;
    this.mouth.scale.y = lerp(this.mouth.scale.y, 0.02 + speak * 0.12, ease(30));
    this.mouth.scale.x = lerp(this.mouth.scale.x, st.mood === "hype" ? 0.2 : 0.15 - speak * 0.03, ease(20));
    this.jaw.position.y = lerp(this.jaw.position.y, -0.54 - speak * 0.09, ease(30));

    // Paws: resting on the platters, scratching through a mix, one up when it goes off
    this.paws.forEach((paw, i) => {
      const side = i ? 1 : -1;
      const scratch = st.mood === "mixing" && !st.calm ? Math.sin(this.beat * Math.PI * 2 + i * Math.PI) * 0.17 : 0;
      const up = st.mood === "hype" && side > 0;
      const cup = st.mood === "listening" && side > 0;
      const tx = up ? 1.3 : cup ? 1.12 : side * 0.92 + scratch;
      const ty = (up ? 0.75 + swing * 0.25 : cup ? 0.55 : -1.26) - (asleep ? 0.04 : 0);
      const tz = up ? 0.35 : cup ? 0.3 : 1.0 + Math.abs(scratch) * 0.4;
      this.v.set(tx, ty, tz);
      paw.position.lerp(this.v, ease(11));
      // The arm is one capsule stretched from shoulder to paw.
      const arm = this.arms[i];
      const from = this.s.set(side * 0.78, -0.72, 0.02);
      const to = this.v.copy(paw.position).sub(from);
      const len = to.length();
      arm.position.copy(from).addScaledVector(to, 0.47);
      arm.quaternion.copy(this.q.setFromUnitVectors(UP, to.normalize()));
      arm.scale.set(1, Math.max(0.6, len / 0.98), 1);
      this.platters[i].rotation.y -= dt * (asleep ? 0 : 3.4) * (scratch ? 1 + Math.sin(this.beat * Math.PI * 2 + i * Math.PI) * 2.4 : 1);
    });

    this.light(spectrum, st, dt, hit);
    this.renderer.render(this.scene, this.camera);
  }

  private light(spectrum: Uint8Array, st: MascotState, dt: number, hit: boolean): void {
    this.accent.lerp(this.accentTo.set(st.accent), 1 - Math.exp(-2 * dt));
    const red = st.onAir || st.mood === "listening";
    this.led.color.set(red ? RED : this.wake < 0.5 ? 0x3a424d : GREEN);
    this.glow.color.copy(this.accent);
    this.glow.intensity = (4 + this.bass * 26) * this.wake;

    // Ring: half the bars per side, bass at the bottom, air at the top, spaced the way ears hear
    const half = RING / 2;
    const fall = Math.exp(-7 * dt);
    for (let i = 0; i < half; i++) {
      const lo = Math.floor(2 * Math.pow(170, i / half));
      const hi = Math.max(lo + 1, Math.floor(2 * Math.pow(170, (i + 1) / half)));
      let sum = 0;
      for (let b = lo; b < hi; b++) sum += spectrum[b];
      const level = Math.min(1, (sum / (hi - lo) / 255) * (0.75 + (i / half) * 0.7));
      this.ringLevels[i] = Math.max(level, this.ringLevels[i] * fall);
      const len = 0.06 + this.ringLevels[i] * this.ringLevels[i] * 1.0;
      const radius = 1.62 + this.bass * 0.1;
      for (const side of [-1, 1]) {
        const k = side < 0 ? i : RING - 1 - i;
        const a = -Math.PI / 2 + side * ((i + 0.5) / half) * Math.PI;
        this.v.set(Math.cos(a) * radius, Math.sin(a) * radius, 0);
        this.q.setFromAxisAngle(Z, a - Math.PI / 2);
        this.m.compose(this.v, this.q, this.s.set(1, len, 1));
        this.ring.setMatrixAt(k, this.m);
        this.c.copy(this.accent).lerp(WHITE, this.ringLevels[i] * 0.45).multiplyScalar(0.25 + 0.75 * Math.max(this.wake * 0.35, this.ringLevels[i]));
        this.ring.setColorAt(k, this.c);
      }
    }
    this.ring.instanceMatrix.needsUpdate = true;
    if (this.ring.instanceColor) this.ring.instanceColor.needsUpdate = true;

    for (let i = 0; i < PLATE; i++) {
      const level = this.ringLevels[Math.floor((i / PLATE) * half * 0.8)];
      this.plateLevels[i] = Math.max(level, this.plateLevels[i] * fall);
      this.m.compose(this.v.set((i - (PLATE - 1) / 2) * 0.095, 0, 0), this.q.identity(), this.s.set(1, 0.03 + this.plateLevels[i] * 0.24, 1));
      this.plate.setMatrixAt(i, this.m);
      this.plate.setColorAt(i, this.c.set(i < 3 ? AMBER : i < 5 ? GREEN : CYAN));
    }
    this.plate.instanceMatrix.needsUpdate = true;
    if (this.plate.instanceColor) this.plate.instanceColor.needsUpdate = true;

    // Sparks jump off the platters on a hard kick
    const pos = this.sparks.geometry.getAttribute("position") as Float32BufferAttribute;
    let toLaunch = hit && !st.calm && st.mood !== "sleep" ? (st.mood === "hype" ? 10 : 4) : 0;
    for (let i = 0; i < SPARKS; i++) {
      if (this.sparkLife[i] > 0) {
        this.sparkLife[i] -= dt;
        if (this.sparkLife[i] <= 0) pos.setY(i, -50);
        else pos.setXYZ(i, pos.getX(i) * (1 + dt * 0.35), pos.getY(i) + dt * (0.6 + this.sparkLife[i] * 1.5), pos.getZ(i));
      } else if (toLaunch > 0) {
        toLaunch--;
        this.sparkLife[i] = 0.7 + Math.random() * 0.8;
        const side = Math.random() < 0.5 ? -1 : 1;
        pos.setXYZ(i, side * (0.6 + Math.random() * 0.9), -1.3, 0.6 + Math.random() * 0.8);
      }
    }
    pos.needsUpdate = true;
    (this.sparks.material as PointsMaterial).color.copy(this.accent);
  }

  private fit(): void {
    const w = this.canvas.clientWidth;
    const h = this.canvas.clientHeight;
    const size = `${w}x${h}`;
    if (!w || !h || size === this.size) return;
    this.size = size;
    this.renderer.setSize(w, h, false);
    this.camera.aspect = w / h;
    // Narrow booth: step back so his decks stay in the picture.
    this.camera.position.z = 6.9 * Math.max(1, 0.98 / this.camera.aspect);
    this.camera.updateProjectionMatrix();
  }

  dispose(): void {
    this.scene.traverse((o) => {
      const mesh = o as Mesh;
      mesh.geometry?.dispose();
      const mat = mesh.material;
      if (mat) (Array.isArray(mat) ? mat : [mat]).forEach((x) => x.dispose());
      if (o instanceof InstancedMesh) o.dispose();
    });
    this.toon.dispose();
    this.renderer.dispose();
  }
}

const UP = new Vector3(0, 1, 0);
const Z = new Vector3(0, 0, 1);
const WHITE = new Color(0xffffff);
