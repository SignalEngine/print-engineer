// The page's motion. One offscreen WebGL renderer draws every 3D slot into that slot's 2D canvas.
// Data: site/data/, written by make_site_data.py from the files in examples/.
import * as THREE from "./vendor/three.module.min.js";

const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
const $ = (s, root = document) => root.querySelector(s);
const $$ = (s, root = document) => [...root.querySelectorAll(s)];
const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
const seg = (p, a, b) => clamp((p - a) / (b - a));
const out = (t) => 1 - Math.pow(1 - t, 3);                                   // arrivals
const io = (t) => (t < .5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);  // moves
const V = (x = 0, y = 0, z = 0) => new THREE.Vector3(x, y, z);
const ORANGE = 0xff5419, GREY = 0xb9bec8, RED = 0xd7261e, BAD = 0xff0a00;
// how an example explains itself: the one part that stays solid and how see-through the rest is, or where the camera stands
const LOOK = { "falls-apart": { solid: "pin.stl", ghost: .3 }, "shaped-pocket": { solid: "insert.stl", ghost: .28 },
  "drawer-rattle": { az: Math.PI - .6 } };
const narrow = matchMedia("(max-width: 899px)");                  // the model sits under the text

document.documentElement.classList.add("js");

// ---- install boxes, reveals, gallery buttons: none of this needs WebGL
const PAGE = "https://signalengine.github.io/print-engineer/";
for (const box of $$(".install")) {
  const command = $(".cmd", box), next = $(".next", box), copy = $(".copy", box), live = $(".copied", box);
  const text = () => `${command.textContent}\n${next.textContent}`;      // the full set, not only the line shown
  let timer;
  const say = (word) => { copy.textContent = word || "Copy"; live.textContent = word; };
  copy.addEventListener("click", async () => {
    try { await navigator.clipboard.writeText(text()); }
    catch { getSelection().selectAllChildren(command); return; }
    say("Copied");
    clearTimeout(timer);
    timer = setTimeout(() => say(""), 2000);
  });
  if (!matchMedia("(pointer: coarse), (max-width: 700px)").matches) continue;          // a phone: the command belongs on the laptop
  const send = $(".send", box), share = $(".share", send), mail = $(".mail", send);
  const message = () => `${PAGE}\nOn your laptop, run:\n${text()}`;
  send.hidden = false;
  if (navigator.share) {
    mail.remove();
    share.addEventListener("click", () => navigator.share({ text: message() })
      .then(() => ($(".sent", send).textContent = "Sent"), () => {}));
  } else {
    share.remove();
    mail.href = `mailto:?subject=print-engineer&body=${encodeURIComponent(message())}`;
  }
}

const seen = new IntersectionObserver((entries) => entries.forEach((e) => {
  if (e.isIntersecting) { e.target.classList.add("shown"); seen.unobserve(e.target); }
}), { rootMargin: "0px 0px -10% 0px" });
$$(".reveal").forEach((el) => seen.observe(el));

const strip = $(".strip");
const step = (dir) => strip.scrollBy({ left: dir * ($(".part-card", strip).offsetWidth + 32), behavior: reduce ? "auto" : "smooth" });
$$("[data-dir]").forEach((b) => b.addEventListener("click", () => step(Number(b.dataset.dir))));
strip.addEventListener("keydown", (e) => {
  const dir = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
  if (dir) { e.preventDefault(); step(dir); }
});

// ---- renderer
let renderer = null;
try {
  renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
  renderer.localClippingEnabled = true;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = .8;
  renderer.setScissorTest(true);
} catch {
  document.documentElement.classList.add("flat");             // no 3D: the check scenes do not overlap
  $$(".slot").forEach((s) => s.classList.add("flat"));
}

function stageScene() {
  const scene = new THREE.Scene();
  scene.add(new THREE.HemisphereLight(0xffffff, 0x334455, .35 * Math.PI));
  const key = new THREE.DirectionalLight(0xffffff, 2.4 * Math.PI);        // upper front left
  key.position.set(-120, -160, 220);
  const rim = new THREE.DirectionalLight(0xbcd4ff, 1.6 * Math.PI);        // from behind, right
  rim.position.set(160, 140, 80);
  scene.add(key, rim);
  return scene;
}

const loaded = {};
function load(name) {
  loaded[name] ??= Promise.all([
    fetch(`site/data/${name}.json`).then((r) => (r.ok ? r.json() : Promise.reject(r.status))),
    fetch(`site/data/${name}.bin`).then((r) => (r.ok ? r.arrayBuffer() : Promise.reject(r.status))),
  ]).then(([manifest, bin]) => {
    for (const set of Object.values(manifest.sets))
      for (const part of set.parts) {
        const g = new THREE.BufferGeometry();
        g.setAttribute("position", new THREE.BufferAttribute(new Float32Array(bin, part.p, part.v * 3), 3));
        g.setIndex(new THREE.BufferAttribute(new Uint16Array(bin, part.i, part.t * 3), 1));
        // flat faces stay flat: a printed part has hard corners
        part.geometry = g.toNonIndexed();
        part.geometry.computeVertexNormals();
        part.edges = new THREE.EdgesGeometry(g, 28);
      }
    return manifest.sets;
  });
  return loaded[name];
}

// a part in a group whose own zero is where the file puts it
function body(part, planes = []) {
  const mat = new THREE.MeshStandardMaterial({ color: part.colour === "orange" ? ORANGE : GREY, roughness: .45,
    transparent: true, side: THREE.DoubleSide, clippingPlanes: planes, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1 });
  const line = new THREE.LineBasicMaterial({ color: 0x3a3f49, transparent: true, clippingPlanes: planes });
  const group = new THREE.Group();
  group.add(new THREE.Mesh(part.geometry, mat), new THREE.LineSegments(part.edges, line));
  const box = new THREE.Box3(V(...part.bounds[0]), V(...part.bounds[1]));
  return { group, mat, line, box, centre: box.getCenter(V()), name: part.name, base: 1 };
}

// the example's see-through parts: `base` is the opacity every fade multiplies
function see(bodies, example) {
  const look = LOOK[example];
  for (const b of bodies) {
    b.base = look?.ghost && b.name !== look.solid ? look.ghost : 1;
    b.mat.opacity = b.base;
    b.mat.depthWrite = b.base === 1;
  }
}

// a soft dark disc just under the lowest point of `box`
let soft = null;
function shadow(box) {
  if (!soft) {
    const c = Object.assign(document.createElement("canvas"), { width: 128, height: 128 }), ctx = c.getContext("2d");
    const g = ctx.createRadialGradient(64, 64, 0, 64, 64, 64);
    g.addColorStop(0, "#000");
    g.addColorStop(1, "#0000");
    ctx.fillStyle = g;
    ctx.fillRect(0, 0, 128, 128);
    soft = new THREE.CanvasTexture(c);
  }
  const size = box.getSize(V()), d = Math.max(size.x, size.y);
  const mesh = new THREE.Mesh(new THREE.PlaneGeometry(d, d),
    new THREE.MeshBasicMaterial({ map: soft, transparent: true, opacity: .45, depthWrite: false, toneMapped: false }));
  mesh.position.copy(box.getCenter(V())).setZ(box.min.z - size.length() * .01);
  mesh.renderOrder = -1;
  return mesh;
}

const corners = (box) => [0, 1, 2, 3, 4, 5, 6, 7].map((i) => V(box[i & 1 ? "max" : "min"].x, box[i & 2 ? "max" : "min"].y, box[i & 4 ? "max" : "min"].z));

// where the points land in the slot, as fractions [x0, x1, y0, y1]
function landing(cam, points) {
  cam.updateMatrixWorld();
  const at = points.map((c) => c.clone().project(cam)), xs = at.map((c) => (c.x + 1) / 2), ys = at.map((c) => (1 - c.y) / 2);
  return [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
}

// written to the slot so the gate can check the margins
function framed(slot, cam, points) {
  const frame = landing(cam, points).map((n) => n.toFixed(3)).join(" ");
  if (slot.dataset.frame !== frame) slot.dataset.frame = frame;
}

// every vertex of the visible bodies, where it is now
function drawn(bodies) {
  const points = [];
  for (const { group } of bodies) {
    if (!group.visible) continue;
    group.updateMatrixWorld();
    group.traverse((o) => {
      if (!o.isMesh) return;
      const at = o.geometry.attributes.position;
      for (let i = 0; i < at.count; i++) points.push(V().fromBufferAttribute(at, i).applyMatrix4(o.matrixWorld));
    });
  }
  return points;
}

// the 8 box corners of every visible body, where its group has moved them (cheap stand-in for drawn())
function boxed(bodies) {
  const points = [];
  for (const { group, box } of bodies) {
    if (!group.visible) continue;
    group.updateMatrixWorld(true);
    for (const c of corners(box)) points.push(c.applyMatrix4(group.matrixWorld));
  }
  return points;
}

// where the camera stands so `points` have a .085 margin on every side (largest side .83): radius, target and view offset in px.
// Narrow screens put the top edge .085 down from the slot's top; wide ones centre the points
const MARGIN = .085;
function framing(cam, az, el, points, size) {
  const target = new THREE.Box3().setFromPoints(points).getCenter(V());
  cam.clearViewOffset();
  let radius = Math.max(...points.map((c) => c.distanceTo(target)));
  for (let i = 0; i < 4; i++) {
    aim(cam, az, el, radius, target);
    const [x0, x1, y0, y1] = landing(cam, points);
    radius *= Math.max(x1 - x0, y1 - y0) / (1 - 2 * MARGIN);
  }
  aim(cam, az, el, radius, target);
  const [x0, x1, y0, y1] = landing(cam, points);
  const y = narrow.matches ? y0 - MARGIN : (y0 + y1) / 2 - .5;
  return { radius, target, x: ((x0 + x1) / 2 - .5) * size.w, y: y * size.h };
}

// A check scene's camera. MOVE frames everything on screen while it moves (p 0 to .6, no rattle), END frames the pose at p 1;
// the camera goes from one to the other over p .6-.78. Both are worked out once per slot size, not per frame.
// `pose(p, time)` puts the bodies in place; `now()` gives the corners of what is drawn
function stager(az, el, pose, now) {
  let key = "", move = null, end = null;
  return (cam, slot, p, time, size) => {
    const k = `${size.w} ${size.h} ${narrow.matches}`;
    if (k !== key) {
      key = k;
      const seen = [];
      for (let q = 0; q <= .6001; q += .025) { pose(q, 0); seen.push(...now()); }
      move = framing(cam, az, el, seen, size);
      pose(1, 0);
      end = framing(cam, az, el, now(), size);
    }
    const result = pose(p, time), t = io(seg(p, .6, .78)), m = (n) => move[n] + (end[n] - move[n]) * t;
    aim(cam, az, el, m("radius"), V().lerpVectors(move.target, end.target, t));
    cam.setViewOffset(size.w, size.h, m("x"), m("y"), size.w, size.h);
    framed(slot, cam, now());
    return result;
  };
}

const unionBox = (bodies) => bodies.reduce((box, b) => box.union(b.box), new THREE.Box3());

// how a part lies when `up` points to +z, and where its centre goes when it rests on the bed at (x, y)
function onBed(b, up, x = 0, y = 0) {
  const from = V(...up).normalize();
  const turn = from.z < -.99 ? new THREE.Quaternion().setFromAxisAngle(V(1, 0, 0), Math.PI)
    : new THREE.Quaternion().setFromUnitVectors(from, V(0, 0, 1));
  const half = b.box.getSize(V()).multiplyScalar(.5);
  const height = Math.abs(V(half.x, 0, 0).applyQuaternion(turn).z) + Math.abs(V(0, half.y, 0).applyQuaternion(turn).z)
    + Math.abs(V(0, 0, half.z).applyQuaternion(turn).z);
  return { turn, centre: V(x, y, height), height: 2 * height };
}

// rotate by `turn` about the part's own centre and put that centre at `to`
function place(b, turn, to) {
  b.group.quaternion.copy(turn);
  b.group.position.copy(to).sub(b.centre.clone().applyQuaternion(turn));
}

function bed(size) {
  const plate = new THREE.Mesh(new THREE.PlaneGeometry(size, size),
    new THREE.MeshStandardMaterial({ color: 0x1c1f25, roughness: .9, transparent: true }));
  plate.position.z = -.2;
  const rim = new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.PlaneGeometry(size, size)),
    new THREE.LineBasicMaterial({ color: ORANGE, transparent: true, opacity: .6 }));
  const group = new THREE.Group();
  group.add(plate, rim);
  return { group, plate: plate.material, rim: rim.material };
}

// az 0 looks from -y; el up from the bed; radius is what must fit in the narrower side of the slot
function aim(cam, az, el, radius, target) {
  const v = THREE.MathUtils.degToRad(cam.fov) / 2, h = Math.atan(Math.tan(v) * cam.aspect);
  const d = radius / Math.sin(Math.min(v, h));
  cam.position.set(target.x + d * Math.cos(el) * Math.sin(az), target.y - d * Math.cos(el) * Math.cos(az), target.z + d * Math.sin(el));
  cam.lookAt(target);
}

// ---- scenes: each returns update(p, time, size) for progress p in 0..1
const SCENES = {
  // every example in turn: in from an exploded pose, whole, out again while the next one comes in. Order and titles come from the gallery cards
  hero(sets, scene, cam, slot, view) {
    const cards = $$(".part-card .slot").map((el) => ({ name: el.dataset.example, caught: el.dataset.caught,
      title: $("h3", el.closest(".part-card")).textContent }));
    const items = cards.map(() => null);
    const bench = slot.closest(".bench"), caption = $("figcaption", bench), ticks = $(".ticks", bench);
    ticks.append(...cards.map(() => document.createElement("i")));
    ticks.firstChild.classList.add("on");
    const origin = V(), pv = new THREE.Matrix4(), spot = V();
    // where the part's real vertices land in the slot, as fractions [x0, x1, y0, y1], at this turn, this explode distance and this camera distance
    const reach = (it, turn, e, radius) => {
      aim(cam, 0, .42, radius, origin);
      cam.updateMatrixWorld();
      pv.multiplyMatrices(cam.projectionMatrix, cam.matrixWorldInverse);
      const c = Math.cos(-turn), s = Math.sin(-turn), k = 100 / it.r, n = it.parts.length;
      let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
      for (const b of it.parts) {
        const ox = (n > 1 ? b.out.x * e : 0) - it.mid.x, oy = (n > 1 ? b.out.y * e : 0) - it.mid.y, oz = (n > 1 ? b.out.z * e : 0) - it.mid.z, a = b.verts;
        for (let i = 0; i < a.length; i += 3) {
          const x = (a[i] + ox) * k, y = (a[i + 1] + oy) * k;
          spot.set(x * c - y * s, x * s + y * c, (a[i + 2] + oz) * k).applyMatrix4(pv);
          if (spot.x < x0) x0 = spot.x;
          if (spot.x > x1) x1 = spot.x;
          if (spot.y < y0) y0 = spot.y;
          if (spot.y > y1) y1 = spot.y;
        }
      }
      return [(x0 + 1) / 2, (x1 + 1) / 2, (1 - y1) / 2, (1 - y0) / 2];
    };
    // Each part is framed by its own size, once per slot size: the camera distance at which it fills 86 % of the slot at its
    // largest turn, a view offset that centres it, and the widest explode that keeps every turn inside .03-.97 of the slot
    const frame = (it, size) => {
      const key = `${size.w} ${size.h}`;
      if (it.key === key) return;
      it.key = key;
      cam.aspect = size.w / size.h;
      cam.updateProjectionMatrix();
      const turns = [it.rest - .35, it.rest, it.rest + .35], inside = (b) => b[0] >= .03 && b[1] <= .97 && b[2] >= .03 && b[3] <= .97;
      const set = (fx, fy) => { Object.assign(it, { fx, fy }); cam.setViewOffset(size.w, size.h, fx * size.w, fy * size.h, size.w, size.h); };
      cam.clearViewOffset();
      let radius = 118;
      for (let i = 0; i < 5; i++) {
        const biggest = Math.max(...turns.flatMap((turn) => { const [x0, x1, y0, y1] = reach(it, turn, 0, radius); return [x1 - x0, y1 - y0]; }));
        radius *= biggest / .86;
      }
      it.dist = radius;
      let [x0, x1, y0, y1] = reach(it, it.rest, 0, radius);
      set((x0 + x1) / 2 - .5, (y0 + y1) / 2 - .5);
      if (!turns.every((turn) => inside(reach(it, turn, 0, radius)))) {      // the rest turn's centre pushes another turn out: use the union's
        cam.clearViewOffset();
        const all = turns.map((turn) => reach(it, turn, 0, radius));
        set((Math.min(...all.map((b) => b[0])) + Math.max(...all.map((b) => b[1]))) / 2 - .5,
          (Math.min(...all.map((b) => b[2])) + Math.max(...all.map((b) => b[3]))) / 2 - .5);
      }
      let lo = 0, hi = it.r * .3;
      if (it.parts.length > 1) for (let i = 0; i < 10; i++) {
        const e = (lo + hi) / 2;
        if (turns.every((turn) => inside(reach(it, turn, e, radius)))) lo = e; else hi = e;
      }
      it.e = it.parts.length > 1 ? lo : 0;
    };
    // every part lies at the origin, 100 units in radius, so one camera serves all; the group turns instead of the camera
    const add = (i, sets) => {
      const name = cards[i].name;
      const parts = (sets.design ?? sets.after).parts.map((p) => body(p));
      see(parts, name);
      const all = unionBox(parts), mid = all.getCenter(V()), r = all.getSize(V()).length() / 2;
      const group = new THREE.Group();
      parts.forEach((b) => {
        group.add(b.group);
        b.out = b.centre.clone().sub(mid);
        if (b.out.length() < 1) b.out.set(0, 0, 1);
        b.out.normalize();
        const pts = drawn([b]);                                    // its real vertices, in the file's own frame
        b.verts = new Float32Array(pts.length * 3);
        pts.forEach((v, j) => v.toArray(b.verts, j * 3));
      });
      const floor = shadow(all.clone().translate(mid.clone().negate()));
      group.add(floor);
      let rest = LOOK[name]?.az ?? -.7;
      if (name === "from-a-request") {                             // the camera looks at the hinge pin, 35 degrees off it
        const d = parts.find((b) => b.name === "pin.stl").centre.clone().sub(mid);
        rest = Math.atan2(d.x, -d.y) + .6;
      }
      group.visible = i === 0;
      scene.add(group);
      items[i] = { group, parts, mid, r, rest, floor, sway: 0, key: "", e: r * .3, dist: 118, fx: 0, fy: 0 };
      frame(items[i], { w: view.w, h: view.h });
    };
    add(0, sets);
    if (!reduce) (async () => {
      for (let i = 1; i < cards.length; i++) {
        try { add(i, await load(cards[i].name)); warm(view); } catch (error) { console.warn(cards[i].name, error); }
        await frameGap();
      }
    })();

    // t: ms on this part's clock. It comes in by ENTER (fading in over its first 150 ms), is whole until LEAVE, gone at END.
    // Then the next part's clock starts at zero: two parts are never on screen together.
    // The first part starts whole, at the pose of hero-still.png
    const ENTER = 1000, LEAVE = 3900, END = 4050;
    let cur = 0, coming = null, t = 1100, last = null;
    const next = () => {
      for (let k = 1; k < items.length; k++) if (items[(cur + k) % items.length]) return (cur + k) % items.length;
      return null;
    };
    const show = (i) => {                                          // caption and tick change together
      [...ticks.children].forEach((tick, k) => tick.classList.toggle("on", k === i));
      caption.textContent = `fig. ${i + 1} · ${cards[i].title}`;
      if (cards[i].caught) caption.append(Object.assign(document.createElement("span"), { className: "caught", textContent: cards[i].caught }));
      caption.animate([{ opacity: 0 }, { opacity: 1 }], 200);
    };
    const pose = (it, at, dt) => {
      if (at >= ENTER) it.sway += dt;
      const n = it.parts.length, span = ENTER - Math.min((n - 1) * 45, 250), leave = io(seg(at, LEAVE, END)), k = 100 / it.r;
      let apart = 0, faded = 1;
      it.parts.forEach((b, i) => {
        const late = Math.min(i * 45, 250), q = seg(at - late, 0, span);        // q is 1 once the entrance is over
        const away = at < ENTER ? 1 - out(q) : leave, fade = at < ENTER ? seg(at, 0, 150) : 1 - leave;    // all fade in at once, then close up one by one
        apart = Math.max(apart, away);
        faded = Math.min(faded, fade);
        b.mat.opacity = b.base * fade;
        b.line.opacity = fade;
        b.group.visible = fade > 0;                                // unseen parts must not hide the others
        b.group.position.copy(b.out).multiplyScalar(n > 1 ? it.e * away : 0).sub(it.mid);
      });
      it.floor.material.opacity = .45 * (1 - apart) * faded;
      it.group.scale.setScalar(k * (n > 1 ? 1 : 1 - .15 * apart));    // one part cannot come apart: it grows in
      it.group.rotation.z = -(it.rest + .35 * Math.sin(it.sway / 2600));
      it.group.visible = true;
    };
    return (p, time, size) => {
      let dt = 0;
      if (!reduce && time) {                                       // the clock only runs while the hero is drawn
        dt = last === null ? 0 : Math.min(250, time - last);
        last = time;
        const was = t;
        t += dt;
        if (was < LEAVE && t >= LEAVE) {
          coming = next();
          if (coming === null) t -= 500;                           // nothing else is ready: stay whole, ask again
        }
        if (t >= END && coming !== null) { cur = coming; coming = null; t = 40; items[cur].sway = 0; show(cur); }
      }
      items.forEach((it) => it && (it.group.visible = false));
      const it = items[cur];
      frame(it, size);
      pose(it, t, dt);
      slot.dataset.part = t >= ENTER && coming === null ? cur : "";     // the gate measures the whole part
      aim(cam, 0, .42, it.dist, origin);
      cam.setViewOffset(size.w, size.h, it.fx * size.w, it.fy * size.h, size.w, size.h);
    };
  },

  run(sets, scene, cam, slot) {
    const set = sets.design;
    const sliceZ = new THREE.Plane(V(0, 0, -1), 1e4), cutX = new THREE.Plane(V(-1, 0, 0), 1e4);
    const parts = Object.fromEntries(set.parts.map((p) => [p.name.replace(".stl", ""), body(p, [sliceZ, cutX])]));
    const all = Object.values(parts);
    all.forEach((b) => scene.add(b.group));
    // the glowing line at the cut height: a second copy of each mesh, only a 0.6 mm band of it
    const low = new THREE.Plane(V(0, 0, 1), 0), high = new THREE.Plane(V(0, 0, -1), 0);
    const glow = new THREE.MeshBasicMaterial({ color: ORANGE, side: THREE.DoubleSide, clippingPlanes: [low, high] });
    const caps = set.parts.map((p) => {
      const mesh = new THREE.Mesh(p.geometry, glow);
      parts[p.name.replace(".stl", "")].group.add(mesh);
      return mesh;
    });
    const plate = bed(256);
    scene.add(plate.group);

    const pin = parts.pin.centre, hinge = V(0, pin.y, pin.z), cut = 0;
    // the pin's cross section and the hole around it, as lines on the cut face
    const section = [];
    for (const name of ["box", "lid", "pin"]) {
      const pos = set.parts.find((p) => p.name === `${name}.stl`).geometry.attributes.position;
      const pts = [];
      for (let i = 0; i < pos.count; i += 3) {
        const tri = [0, 1, 2].map((k) => V().fromBufferAttribute(pos, i + k)), hit = [];
        for (let k = 0; k < 3; k++) {
          const a = tri[k], b = tri[(k + 1) % 3];
          if ((a.x - cut - 1e-3) * (b.x - cut - 1e-3) < 0) hit.push(a.clone().lerp(b, (cut + 1e-3 - a.x) / (b.x - a.x)));
        }
        if (hit.length === 2) pts.push(...hit);
      }
      const line = new THREE.LineSegments(new THREE.BufferGeometry().setFromPoints(pts),
        new THREE.LineBasicMaterial({ color: name === "pin" ? ORANGE : 0xffffff, transparent: true, depthTest: false }));
      scene.add(line);
      line.renderOrder = 2;
      section.push(line);
    }
    const radius = set.assembly.stock["pin.stl"].diameter / 2;
    const gap = set.mates.find((m) => m.a === "pin.stl");
    const callout = $(".callout", slot);
    const gapSize = parseFloat(callout.textContent.replace(/[^\d.]/g, ""));
    const face = (geometry, color, order) => {
      const mesh = new THREE.Mesh(geometry, new THREE.MeshBasicMaterial({ color, depthTest: false, transparent: true, toneMapped: false }));
      mesh.rotation.y = Math.PI / 2;
      mesh.position.set(cut, pin.y, pin.z);
      mesh.renderOrder = order;
      scene.add(mesh);
      section.push(mesh);
    };
    face(new THREE.RingGeometry(radius, radius + gapSize, 64), 0x0d0f12, 1);
    face(new THREE.CircleGeometry(radius, 64), ORANGE, 1);
    const gapAt = V(cut, pin.y, pin.z + (gap ? radius + gapSize / 2 : radius));

    // each part's way in, from the check's entry rows: the side it comes from
    const from = Object.fromEntries(set.entry.filter((r) => r.why.startsWith("straight way in along ")).map((r) => {
      const d = r.why.slice(-2);
      return [r.part.replace(".stl", ""), V(d[1] === "x", d[1] === "y", d[1] === "z").multiplyScalar(d[0] === "+" ? 1 : -1)];
    }));
    const far = { lid: 55, pin: 90, plug: 105 };
    const slots = { box: [-46, 0], lid: [46, 0], plug: [0, -48] };
    const flat = Object.fromEntries(Object.entries(slots).map(([n, [x, y]]) =>
      [n, onBed(parts[n], set.print.parts[`${n}.stl`].up, x, y)]));
    const tallest = Math.max(...Object.values(flat).map((f) => f.height));
    // box, lid and plug as they lie on the bed
    const laid = new THREE.Box3();
    for (const [n, f] of Object.entries(flat)) {
      const half = parts[n].box.getSize(V()).multiplyScalar(.5);
      for (const c of corners(new THREE.Box3(half.clone().negate(), half))) laid.expandByPoint(c.applyQuaternion(f.turn).add(f.centre));
    }
    const bedAt = laid.getCenter(V()), bedR = laid.getSize(V()).length() / 2;

    const whole = unionBox(all).getCenter(V());
    const inkLight = new THREE.Color(0xe8eaee), inkDark = new THREE.Color(0x3a3f49);
    // p, az, el, radius, target
    const keys = [[0, -.9, .45, 62, whole], [.12, -.75, .42, 56, whole], [.24, -.55, .4, 54, whole],
      [.30, 1.571, .02, 7, V(cut, pin.y, pin.z)], [.38, 1.571, .02, 6, V(cut, pin.y, pin.z)],
      [.44, -.45, .42, 100, V(48, whole.y, 40)], [.56, -.35, .4, 66, whole], [.62, -1.25, .3, 76, V(0, 8, 46)],
      [.68, -.6, .38, 66, whole], [.82, -.3, .72, bedR * 1.23, bedAt], [1, -.2, .8, bedR * 1.2, bedAt]];
    const target = V(), quat = new THREE.Quaternion(), identity = new THREE.Quaternion(), X = V(1, 0, 0);

    return (p, time, size) => {
      const fill = seg(p, .14, .25), draw = .6 + .4 * seg(p, .03, .12);
      const cutting = Math.min(seg(p, .26, .29), 1 - seg(p, .385, .40));
      const apart = io(seg(p, .40, .44));
      const swing = Math.sin(Math.PI * seg(p, .565, .675)) * 1.9;
      const lay = io(seg(p, .69, .80));
      const slice = seg(p, .85, .98);
      ["box", "lid", "pin", "plug"].forEach((name, i) => {
        const b = parts[name];
        const home = out(seg(p, .445 + i * .025, .475 + i * .025));
        const at = b.centre.clone();
        if (far[name]) at.addScaledVector(from[name], far[name] * apart * (1 - home));
        quat.identity();
        if (name === "lid" && swing > 0) {
          quat.setFromAxisAngle(X, -swing);
          at.sub(hinge).applyQuaternion(quat).add(hinge);
        }
        if (lay > 0 && flat[name]) {
          quat.slerpQuaternions(identity, flat[name].turn, lay);
          at.lerp(flat[name].centre, lay);
        }
        place(b, quat, at);
        const seen_ = name === "pin" ? 1 - lay : 1;   // the pin is cut filament, not printed
        b.mat.opacity = fill * seen_;
        b.line.opacity = (.35 + .65 * (1 - fill)) * draw * seen_;
        b.line.color.lerpColors(inkLight, inkDark, fill);
        b.group.visible = seen_ > .01;
      });
      cutX.constant = cutting > 0 ? cut + (1 - out(cutting)) * 45 : 1e4;
      section.forEach((s) => { s.visible = cutting > .9; });
      plate.group.visible = lay > 0;
      plate.plate.opacity = lay * .9;
      plate.rim.opacity = lay * .6;
      const h = slice * tallest;
      sliceZ.constant = slice > 0 ? h : 1e4;
      low.constant = -(h - .6);
      high.constant = h;
      caps.forEach((c) => (c.visible = slice > 0 && slice < 1));

      let i = 0;
      while (i < keys.length - 2 && p > keys[i + 1][0]) i++;
      const a = keys[i], b = keys[i + 1], t = io(seg(p, a[0], b[0])), m = (j) => a[j] + (b[j] - a[j]) * t;
      aim(cam, m(1), m(2), m(3), target.lerpVectors(a[4], b[4], t));
      if (p >= .8) framed(slot, cam, corners(laid));

      const shown = cutting > .9 && seg(p, .30, .31) > 0;
      callout.hidden = !shown;
      if (shown) {
        cam.updateMatrixWorld();
        const s = gapAt.clone().project(cam);
        const x = (s.x + 1) / 2 * size.w, y = (1 - s.y) / 2 * size.h;
        callout.style.transform = `translate(${x}px, ${y}px) translateY(calc(-100% - 34px))`;
      }
    };
  },

  fit(sets, scene, cam, slot) {
    const make = (set) => set.parts.map((p) => body(p));
    const before = make(sets.before), after = make(sets.after);
    const motion = sets.before.assembly.motion["drawer.stl"], sign = motion.sign ?? 1;
    const axis = V(motion.axis === "x", motion.axis === "y", motion.axis === "z").multiplyScalar(motion.travel * sign);
    [...before, ...after].forEach((b) => scene.add(b.group));
    // how far it really moves, and how far it is allowed to: the check's loose figures, along y
    const loose = (cls) => $(`.check[data-scene=fit] .log .${cls}`)?.title.match(/loose=([\d.]+)/)?.[1];
    const play = Number(loose("fail")), words = [loose("fail"), loose("pass")];
    const callout = $(".callout", slot);
    let wide = 0, said = "";
    const pose = (p, time) => {
      const fixed = p >= .35;
      const inward = fixed ? out(seg(p, .38, .6)) : out(seg(p, .08, .25));
      const rattle = !fixed && p > .25 && !reduce ? Math.sin(time / 28) * play / 2 : 0;
      for (const [list, on] of [[before, !fixed], [after, fixed]])
        for (const b of list) {
          b.group.visible = on;
          if (b.name !== "drawer.stl") continue;
          b.group.position.copy(axis).multiplyScalar(1 - inward);
          b.group.position.y += rattle;
          b.mat.color.setHex(fixed ? ORANGE : RED);
        }
      return fixed;
    };
    const stage = stager(LOOK["drawer-rattle"].az, .5, pose, () => boxed([...before, ...after]));
    // the label sits on the middle of the top edge of the drawer's front face (the side it travels toward)
    return (p, time, size) => {
      const fixed = stage(cam, slot, p, time, size);
      const text = p >= .25 && p < .35 ? words[0] && `${words[0]} mm loose` : p >= .6 ? words[1] && `${words[1]} mm at most` : "";
      callout.hidden = !text;
      if (!text) return;
      if (said !== text) { said = text; callout.textContent = text; wide = callout.offsetWidth; }
      const drawer = (fixed ? after : before).find((b) => b.name === "drawer.stl");
      const box = drawer.box.clone().translate(drawer.group.position), at = box.getCenter(V());
      at[motion.axis] = sign > 0 ? box.max[motion.axis] : box.min[motion.axis];
      at.z = box.max.z;
      cam.updateMatrixWorld();
      const s = at.project(cam), x = (s.x + 1) / 2 * size.w, y = (1 - s.y) / 2 * size.h;
      const left = clamp(x, 8, Math.max(8, size.w - 8 - wide));
      callout.style.setProperty("--dx", `${x - left}px`);
      callout.style.transform = `translate(${left}px, ${y}px) translateY(calc(-100% - 34px))`;
    };
  },

  hold(sets, scene, cam, slot) {
    const before = sets.before.parts.map((p) => body(p)), after = sets.after.parts.map((p) => body(p));
    [before, after].forEach((list) => see(list, "falls-apart"));
    [...before, ...after].forEach((b) => scene.add(b.group));
    const bad = before.find((b) => b.name === "pin.stl"), good = after.find((b) => b.name === "pin.stl");
    for (const b of [bad, good]) b.mat.emissive.setHex(b === bad ? BAD : ORANGE).multiplyScalar(.45);    // seen through the part around it
    for (const m of [bad.mat, good.mat]) Object.assign(m, { transparent: true, opacity: 1, depthTest: false });    // the pin is drawn last, solid, over the clear parts
    for (const b of [bad, good]) b.group.traverse((o) => (o.renderOrder = 10));
    const callout = $(".callout", slot);
    const fixedLine = $$(".log li", slot.closest(".check"))[1];        // the label comes with its line of text, never before it
    const lift = bad.box.getSize(V()).z + 6;
    const drop = after.find((b) => b.name === "part.stl").box.getSize(V()).z;
    const pose = (p) => {
      const fixed = p >= .35;
      for (const [list, on] of [[before, !fixed], [after, fixed]])
        for (const b of list) {
          b.group.visible = on;
          const pin = b.name === "pin.stl";
          if (pin) b.mat.color.setHex(fixed ? ORANGE : BAD);
          b.group.position.z = !fixed && pin ? lift * io(seg(p, .08, .3))
            : fixed && b.name === "part.stl" ? drop * (1 - out(seg(p, .38, .6))) : 0;
        }
      if (reduce) {                                                // still: the fixed model, and where the pin went, as a red outline
        bad.group.visible = true;
        bad.mat.visible = false;
        bad.line.color.setHex(BAD);
        bad.group.position.z = lift;
      }
    };
    // on a phone the long plate is seen from its short end, so it fills the narrow slot
    const stage = stager(narrow.matches ? -.3 : -.75, narrow.matches ? .62 : .38, pose, () => boxed([...before, ...after]));
    return (p, time, size) => {
      stage(cam, slot, p, time, size);
      const text = reduce || (p >= .6 && getComputedStyle(fixedLine).opacity > .9) ? "fixed: held from above" : p >= .2 && p < .35 ? "before: the pin lifts out" : "";
      callout.hidden = !text;
      if (!text) return;
      callout.textContent = text;
      callout.classList.toggle("bad", p < .35 && !reduce);
      const pin = p < .35 && !reduce ? bad : good, at = pin.centre.clone().add(pin.group.position);
      at.z = pin.box.max.z + pin.group.position.z;
      cam.updateMatrixWorld();
      const s = at.project(cam), x = (s.x + 1) / 2 * size.w, y = (1 - s.y) / 2 * size.h, wide = callout.offsetWidth;
      const left = clamp(x, 8, Math.max(8, size.w - 8 - wide));
      callout.style.setProperty("--dx", `${x - left}px`);
      callout.style.transform = `translate(${left}px, ${y}px) translateY(calc(-100% - 34px))`;
    };
  },

  wayin(sets, scene, cam, slot) {
    const set = sets.design;
    const holder = body(set.parts.find((p) => p.name === "holder.stl"));
    const insert = body(set.parts.find((p) => p.name === "insert.stl"));
    see([holder, insert], "shaped-pocket");
    scene.add(holder.group, insert.group);
    // back along its step's `down`, the same rule as wayin() in make_images.py
    const down = set.assembly.steps.find((s) => s.add.includes("insert.stl")).down;
    const start = V(down[1] === "x", down[1] === "y", down[1] === "z").multiplyScalar(down[0] === "+" ? -40 : 40);
    const stage = stager(-.6, .42, (p) => insert.group.position.copy(start).multiplyScalar(1 - io(seg(p, .1, .6))), () => boxed([holder, insert]));
    return (p, time, size) => { stage(cam, slot, p, time, size); };
  },

  up(sets, scene, cam, slot) {
    const lid = body(sets.after.parts.find((p) => p.name === "lid.stl"));
    scene.add(lid.group);
    const bars = $$(".bars li").reverse();                        // worst first, the best way up last
    const poses = bars.map((li) => {
      const u = li.dataset.up, v = [0, 0, 0];
      v["xyz".indexOf(u[1])] = u[0] === "+" ? 1 : -1;
      return { ...onBed(lid, v), li };
    });
    const size_ = lid.box.getSize(V()), reach = Math.max(size_.x, size_.y, size_.z) + 12;
    const plate = corners(new THREE.Box3(V(-reach / 2, -reach / 2, 0), V(reach / 2, reach / 2, 0)));
    scene.add(bed(reach).group);
    const q = new THREE.Quaternion(), at = V();
    const pose = (p) => {
      const t = seg(p, .05, .6) * (poses.length - 1);
      const i = Math.min(Math.floor(t), poses.length - 2), k = io(seg(t - i, .35, 1));
      const a = poses[i], b = poses[i + 1];
      q.slerpQuaternions(a.turn, b.turn, k);
      at.lerpVectors(a.centre, b.centre, k);
      at.z += Math.sin(Math.PI * k) * 20;                         // lift while turning, so it never cuts the bed
      place(lid, q, at);
      const now = k < .5 ? a : b;
      lid.mat.color.setHex(now.li.dataset.result === "PASS" ? ORANGE : RED);
      return now;
    };
    const stage = stager(-.7, .55, pose, () => [...plate, ...boxed([lid])]);
    return (p, time, size) => {
      const now = stage(cam, slot, p, time, size);
      poses.forEach((pose_) => pose_.li.classList.toggle("on", pose_ === now));
    };
  },

  gallery(sets, scene, cam, slot, view) {
    const example = slot.dataset.example, set = sets[slot.dataset.set] ?? sets.design ?? sets.after;
    const parts = set.parts.map((p) => body(p));
    see(parts, example);
    const spin = new THREE.Group();
    const all = unionBox(parts), mid = all.getCenter(V()), r = all.getSize(V()).length() / 2;
    parts.forEach((b) => spin.add(b.group));
    spin.position.copy(mid);
    parts.forEach((b) => b.group.position.sub(mid));
    spin.add(shadow(all.clone().translate(mid.clone().negate())));
    scene.add(spin);
    return () => {
      spin.rotation.z = view.yaw;
      aim(cam, LOOK[example]?.az ?? -.6, .55, r * .95, mid);
    };
  },
};

// ---- the loop
const views = [];
const spare = new THREE.Vector2();
const beats = $$(".beat"), typed = $(".typed"), bar = $(".progress i");
const story = $(".story"), deck = $(".deck"), lib = $(".lib");
const START = [0, 7, 8.3, 9.6, 10.9, 12.2];             // where each section of the deck begins, in deck heights
const STEPS_AT = [0, .25, .45, .65];                     // when each guide step comes in
let storyTop = 0, deckH = 1;
const EDGES = [0, .12, .26, .40, .56, .68, .84, 1.01];
const STILL = [.11, .25, .34, .555, .62, .83, 1];       // reduce motion: each beat's finished pose
let beat = -1, typing = [];

function setBeat(i) {
  if (i === beat) return;
  beat = i;
  beats.forEach((b, k) => b.classList.toggle("on", k === i));
  const lines = beats.slice(0, i + 1).flatMap((b) => $$(".lines li", b)).slice(-3);
  const fresh = new Set($$(".lines li", beats[i]));
  typing = [];
  typed.classList.toggle("first", i === 0);                // the request is shown in full while it is the subject
  typed.replaceChildren(...lines.map((li) => {
    const copy = li.cloneNode(true), code = $(".short", copy) || $("code", copy);
    if (fresh.has(li) && !reduce) {
      typing.push({ code, text: code.textContent, at: 0 });
      code.textContent = "";
    }
    return copy;
  }));
}

function type(dt) {
  for (const line of typing) {                                 // all lines together, each done in .4 s
    line.at = Math.min(line.text.length, line.at + dt * line.text.length / 400);
    line.code.textContent = line.text.slice(0, Math.floor(line.at));
  }
  typing = typing.filter((line) => line.at < line.text.length);
}

const ratio = () => Math.min(devicePixelRatio, innerWidth > 1200 ? 1.5 : 2);

// draws everything a view can ever show, unseen, so no upload or compile is left for the scroll
function warm(view) {
  const was = [];
  view.scene.traverse((o) => { was.push([o, o.visible, o.frustumCulled]); o.visible = true; o.frustumCulled = false; });
  renderer.render(view.scene, view.cam);
  was.forEach(([o, visible, frustumCulled]) => Object.assign(o, { visible, frustumCulled }));
}

// layout is read here only, never in the frame loop
function measure() {
  if (renderer) { storyTop = story.getBoundingClientRect().top + scrollY; deckH = deck.clientHeight || 1; }
  for (const s of sections) {
    const r = s.el.getBoundingClientRect();
    Object.assign(s, { top: r.top + scrollY, height: r.height, vh: $(".stage", s.el).offsetHeight });
  }
  for (const v of views) Object.assign(v, { w: v.el.clientWidth, h: v.el.clientHeight });
  if (!views.length) return;
  // the renderer is as large as the largest view, so drawing never resizes it
  const size = renderer.getSize(spare);
  const W = Math.max(size.x, ...views.map((v) => Math.round(v.w * ratio()))), H = Math.max(size.y, ...views.map((v) => Math.round(v.h * ratio())));
  if (W > size.x || H > size.y) renderer.setSize(W, H, false);
}

function progress(s, top) {
  if (s.name === "run") return clamp(-top / (s.height - 2 * s.vh));   // done before the first check covers it
  return clamp((s.vh * .5 - top) / (s.vh * 1.1));             // no 3D: checks start half-way in, done .6 screens after they pin
}

// text that follows the scroll, with or without WebGL
const sections = $$(".pin").map((el) => ({ el, name: el.dataset.scene, p: null, on: false, off: -1e9 }));
const moving = !reduce && renderer !== null;              // else every result is there at once
function words(s) {
  const p = s.p;
  if (s.name === "run") {
    setBeat(EDGES.findIndex((e, i) => p >= e && p < EDGES[i + 1]));
    bar.style.transform = `scaleX(${p})`;
  } else if (s.name === "fit" || s.name === "hold") {
    $$(".log li", s.el)[1].classList.toggle("wait", moving && p < .6);    // the FAIL line is there from the start
  } else if (s.name === "wayin") {
    $(".log li", s.el).classList.toggle("wait", moving && p < .6);
  } else if (s.name === "guide") {
    $$(".step", s.el).forEach((f, i) => f.classList.toggle("wait", moving && p < STEPS_AT[i]));
  }
}

for (const el of $$(".slot")) {
  if (!renderer) break;
  const name = el.dataset.slot, canvas = $("canvas", el);
  const view = { el, canvas, ctx: canvas.getContext("2d"), name, section: sections.find((s) => s.el === el.closest(".pin")), yaw: 0, held: 0,
    update: null, last: "", turns: !reduce && (name === "hero" || name === "gallery" || name === "fit") };
  views.push(view);
  if (name === "gallery") {
    let x = null;
    canvas.addEventListener("pointerdown", (e) => {
      if (e.pointerType === "touch") return;                    // touch scrolls the strip
      x = e.clientX;
      view.held = Infinity;
      canvas.setPointerCapture(e.pointerId);
    });
    canvas.addEventListener("pointermove", (e) => {
      if (x === null) return;
      view.yaw += (e.clientX - x) * .012;
      x = e.clientX;
      view.last = "";
    });
    for (const type_ of ["pointerup", "pointercancel"])
      canvas.addEventListener(type_, () => { if (x !== null) { x = null; view.held = performance.now() + 2000; } });
  }
}

const sight = new IntersectionObserver((entries) => entries.forEach((e) => {
  views.find((v) => v.el === e.target).seen = e.isIntersecting;
}));
const sizes = new ResizeObserver(measure);
[document.body, ...views.map((v) => v.el)].forEach((el) => sizes.observe(el));
addEventListener("resize", measure);
views.forEach((v) => sight.observe(v.el));
measure();

// every scene is built and its shaders compiled once, at load; scrolling only moves and shows or hides
const frameGap = () => new Promise((done) => requestAnimationFrame(() => setTimeout(done)));
(async () => {
  for (const view of views) {
    try {
      const sets = await load(view.el.dataset.example);
      const scene = stageScene();
      const cam = new THREE.PerspectiveCamera(32, 1, 1, 3000);
      cam.up.set(0, 0, 1);
      const update = SCENES[view.name](sets, scene, cam, view.el, view);
      renderer.compile(scene, cam);
      Object.assign(view, { scene, cam, update });
      warm(view);                                                  // uploads the meshes now, not on first scroll
      draw(view, 0, performance.now());                            // and every view, the cards too, has a picture
    } catch (error) {
      view.el.classList.add("flat");                              // the still stays
      console.warn(view.name, error);
    }
    await frameGap();
  }
})();

function draw(view, p, time, scale = 1) {
  const dpr = ratio() * scale;
  const { w, h } = view;
  const W = Math.round(w * dpr), H = Math.round(h * dpr);
  if (!W || !H) return false;
  const turning = view.turns && time > view.held;
  const stamp = `${p.toFixed(4)} ${W} ${H} ${view.yaw.toFixed(3)}`;
  if (!turning && stamp === view.last) return false;
  view.last = stamp;
  view.cam.aspect = w / h;
  view.cam.updateProjectionMatrix();
  view.update(p, time, { w, h });
  const full = renderer.getSize(spare);
  renderer.setViewport(0, 0, W, H);
  renderer.setScissor(0, 0, W, H);
  renderer.render(view.scene, view.cam);
  if (view.canvas.width !== W || view.canvas.height !== H) Object.assign(view.canvas, { width: W, height: H });
  view.ctx.clearRect(0, 0, W, H);
  view.ctx.drawImage(renderer.domElement, 0, full.y - H, W, H, 0, 0, W, H);
  view.el.classList.add("ready");
  if (view.el.dataset.example === "library")               // the picture goes once all four models are there
    lib.classList.toggle("ready", $$(".slot", lib).every((s) => s.classList.contains("ready")));
  return true;
}

let before = performance.now(), turn = 0;                          // turn: whose go it is among the gallery cards
function frame(time) {
  const dt = Math.min(100, time - before);
  before = time;
  const ease = reduce ? 1 : 1 - Math.pow(1 - .12, dt / 16.67);
  const y = scrollY;
  // the deck: one section is on, the ones before it are at their end, the ones after it at their start
  let now = 0;
  const u = (y - storyTop) / deckH;
  if (renderer) START.forEach((at, i) => { if (u >= at) now = i; });
  sections.forEach((s, i) => {
    let target;
    if (renderer) {
      const on = i === now;
      if (on !== s.on) {
        s.on = on;
        s.el.classList.toggle("on", on);
        s.el.inert = !on;
        if (!on) s.off = time;
      }
      target = on ? clamp(s.name === "run" ? u / 6.6 : (u - START[i]) / .8) : i < now ? 1 : 0;
    } else {
      const top = s.top - y;
      if (top + s.height <= 0 || top >= innerHeight) return;
      target = progress(s, top);
    }
    if (reduce) target = s.name === "run" ? STILL[Math.max(0, EDGES.findIndex((e, k) => target < EDGES[k + 1]))] ?? 1 : 1;
    const was = s.p, eased = was !== null && !reduce && (s.on || !renderer);       // only the section on screen eases
    s.p = eased ? was + (target - was) * ease : target;
    if (Math.abs(target - s.p) < 1e-4) s.p = target;
    s.fast = eased && Math.abs(s.p - was) > .02;          // a fast scroll draws coarser; sharp again once it slows
    if (s.p !== was) words(s);
  });
  type(dt);
  const cards = [];
  for (const view of views) {
    const s = view.section;
    const hidden = renderer && s && !s.on && time - s.off > 200;    // it keeps its last picture
    if (!view.update || !view.seen || hidden) continue;
    if (view.name === "gallery") {
      if (!reduce && time > view.held) view.yaw += dt / 2600;
      cards.push(view);
    } else {
      draw(view, s?.p ?? 0, time, s?.fast ? .75 : 1);
    }
  }
  // at most two gallery cards a frame, taking turns
  for (let n = 0, drawn = 0; n < cards.length && drawn < 2; n++) if (draw(cards[turn++ % cards.length], 0, time)) drawn++;
  requestAnimationFrame(frame);                                 // the browser stops these while the tab is hidden
}
requestAnimationFrame(frame);
