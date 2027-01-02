// Map zoom and pan, sliding panels, and the province read-out.
import "./arrows.js";
import { keepMenus, restoreScrolls, wasOpen } from "./menus.js";
import { forgetOnSignOut } from "./unsent.js";

const [WIDTH, HEIGHT] = [1835, 1360];
const MAX_ZOOM = 6;
const WHEEL_SPEED = 0.0016;
const TAP_SLOP = 6;
const ANNOUNCE_MS = 3000;
const SWAP_MS = 200; // To fade in at the map's other end.
const LINGER_MS = 2000; // How long a territory's name stays once the pointer is still.
const GLIDE_MS = 450;
const CLOSE_UP = 1.8; // How much nearer than the furthest view to show a unit from.
// How far inside the map's left and right sides the blur starts. On the right it covers
// the end of the Caspian, as past it Moscow and Syria would seem to be neighbours.
const HAZE_INSETS = [0, 130];
const WIDE = window.matchMedia("(min-width: 900px)");
const STILL = window.matchMedia("(prefers-reduced-motion: reduce)");

const stage = document.getElementById("stage");
const svg = document.getElementById("board");
const camera = document.getElementById("camera");
const readout = document.getElementById("readout");
const toasts = stage.querySelector(".toasts");
const hazes = [...document.querySelectorAll(".haze")];
const view = { zoom: 1, x: 0, y: 0 }; // In map units.
let spare = [0, 0]; // How far the map's right and bottom edges may come in, to clear a box.

const fitScale = () => Math.min(stage.clientWidth / WIDTH, stage.clientHeight / HEIGHT);
// Zoomed right out, the map fills the height, even if that means panning across it.
const minZoom = () => stage.clientHeight / HEIGHT / fitScale();

// Panels

const panels = [...document.querySelectorAll(".panel")];
const isOpen = (panel) => panel.classList.contains("open");

function setPanel(panel, open) {
  panel.classList.toggle("open", open);
  panel.inert = !open;
  document.querySelector(`[data-toggle="${panel.id}"]`).setAttribute("aria-expanded", open);
  if (open && !WIDE.matches) {
    panels.filter((p) => p !== panel && isOpen(p)).forEach((p) => setPanel(p, false));
  }
}

function closePanel(panel) {
  setPanel(panel, false);
  document.querySelector(`[data-toggle="${panel.id}"]`).focus();
}

export function openPanel(id) {
  setPanel(document.getElementById(id), true);
}

// Returns the ids of those that were open.
export function closePanels() {
  const open = panels.filter(isOpen);
  open.forEach((panel) => setPanel(panel, false));
  return open.map((panel) => panel.id);
}

document.querySelectorAll("[data-toggle]").forEach((button) =>
  button.addEventListener("click", () => {
    const panel = document.getElementById(button.dataset.toggle);
    setPanel(panel, !isOpen(panel));
  }));
panels.forEach((panel) => {
  panel.querySelector("[data-close]").addEventListener("click", () => closePanel(panel));
  const { open } = panel.dataset;
  const asked = open !== undefined && (open !== "wide" || WIDE.matches);
  if (asked || (WIDE.matches && wasOpen(panel))) setPanel(panel, true);
});
if (WIDE.matches) restoreScrolls();
keepMenus(panels, isOpen, WIDE);
forgetOnSignOut();
document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape" || document.querySelector(":popover-open")) return;
  const panel = panels.find((p) => p.contains(document.activeElement)) ?? panels.find(isOpen);
  if (panel && isOpen(panel)) closePanel(panel);
});

// Zoom and pan

function toMap(clientX, clientY) {
  const point = new DOMPoint(clientX, clientY).matrixTransform(svg.getScreenCTM().inverse());
  return [point.x, point.y];
}

// The same, in the coordinates that units are placed with.
export function toBoard(clientX, clientY) {
  const [x, y] = toMap(clientX, clientY);
  return [(x - view.x) / view.zoom, (y - view.y) / view.zoom];
}

// Visible area in unzoomed map units; wider than the map on wide screens.
function visible() {
  const scale = fitScale();
  return [stage.clientWidth / scale, stage.clientHeight / scale];
}

function clampAxis(offset, size, seen, extra = 0) {
  const margin = (seen - size) / 2;
  const scaled = size * view.zoom;
  if (scaled + extra <= seen) return (size - scaled) / 2;
  return Math.min(-margin, Math.max(size + margin - scaled - extra, offset));
}

function apply() {
  const [seenX, seenY] = visible();
  view.x = clampAxis(view.x, WIDTH, seenX, spare[0]);
  view.y = clampAxis(view.y, HEIGHT, seenY, spare[1]);
  camera.setAttribute("transform", `translate(${view.x} ${view.y}) scale(${view.zoom})`);
  const margin = (seenX - WIDTH) / 2;
  const gaps = [margin + view.x, margin + WIDTH - view.x - WIDTH * view.zoom];
  hazes.forEach((haze, i) => {
    const gap = Math.max(0, gaps[i]);
    // With no gap there's nothing to hide, so the map stays sharp to its edge.
    const width = gap + Math.min(HAZE_INSETS[i] * view.zoom, gap * 3);
    haze.style.width = `${width * fitScale()}px`;
  });
}

function zoomAt([x, y], factor) {
  const zoom = Math.max(minZoom(), Math.min(MAX_ZOOM, view.zoom * factor));
  view.x = x - ((x - view.x) * zoom) / view.zoom;
  view.y = y - ((y - view.y) * zoom) / view.zoom;
  view.zoom = zoom;
  apply();
}

let gliding = 0;
let landing = [0, 0]; // What `spare` is to be after the glide.

function stopGliding() {
  untouched = false;
  cancelAnimationFrame(gliding);
  spare = landing;
}

function glide(target) {
  untouched = false;
  cancelAnimationFrame(gliding);
  const from = { ...view };
  const start = performance.now();
  const step = (now) => {
    const t = STILL.matches ? 1 : Math.min(1, Math.max(0, now - start) / GLIDE_MS);
    const eased = 1 - (1 - t) ** 3;
    for (const key of Object.keys(from)) view[key] = from[key] + (target[key] - from[key]) * eased;
    if (t === 1) spare = landing;
    apply();
    if (t < 1) gliding = requestAnimationFrame(step);
  };
  step(start);
}

// Bring a unit to the middle of the map that isn't covered, in pixels.
export function showUnit(unit, { right = 0, bottom = 0 }) {
  const { e: x, f: y } = unit.transform.baseVal[0].matrix;
  const area = stage.getBoundingClientRect();
  const middle = toMap((area.left + area.right - right) / 2, (area.top + area.bottom - bottom) / 2);
  const zoom = Math.min(MAX_ZOOM, Math.max(view.zoom, minZoom() * CLOSE_UP));
  spare = landing = [right / fitScale(), bottom / fitScale()];
  glide({ zoom, x: middle[0] - x * zoom, y: middle[1] - y * zoom });
}

export function flash(unit) {
  unit.querySelector(".ping")?.remove();
  const ping = document.createElementNS(svg.namespaceURI, "circle");
  ping.setAttribute("class", "ping");
  ping.setAttribute("r", 22);
  ping.addEventListener("animationend", () => ping.remove());
  unit.prepend(ping);
}

// Put the map's edges back once nothing covers them.
export function settle() {
  if (!landing.some(Boolean)) return;
  landing = [0, 0];
  const [seenX, seenY] = visible();
  glide({ ...view, x: clampAxis(view.x, WIDTH, seenX), y: clampAxis(view.y, HEIGHT, seenY) });
}

let untouched = true; // Whether the map is still where the page put it.
let furthest = 1; // The smallest zoom at the last size, to stay zoomed out when resized.

// The box can still be settling as the page loads, so start again until the map is moved.
function resize() {
  if (!stage.clientWidth || !stage.clientHeight) return;
  if (untouched) {
    startView();
    apply();
    return;
  }
  const zoom = view.zoom > furthest * 1.001 ? view.zoom : minZoom();
  furthest = minZoom();
  zoomAt([WIDTH / 2, HEIGHT / 2], zoom / view.zoom);
}

// Start zoomed out, and across from the middle of your own units if it doesn't all fit.
function startView() {
  const mine = [...document.querySelectorAll("#units .mine")];
  const across = mine.map((unit) => unit.transform.baseVal[0].matrix.e);
  const middle = across.length ? across.reduce((a, b) => a + b) / across.length : WIDTH / 2;
  furthest = view.zoom = minZoom();
  view.x = WIDTH / 2 - middle * view.zoom;
}

// Filled in by moves.js when there are orders to give: tap, grab, drop and cancel.
export const gestures = {};
const pointers = new Map();
let travelled = 0;
let pressed = null; // The unit a drag would start from.
let carrying = false; // Whether a unit is being dragged, rather than the map.

svg.addEventListener("pointerdown", (event) => {
  if (event.button) return;
  stopGliding();
  if (!pointers.size) {
    travelled = 0;
    pressed = event.target.closest("[data-unit]");
  } else {
    pressed = null;
    if (carrying) gestures.cancel();
    carrying = false;
  }
  pointers.set(event.pointerId, [event.clientX, event.clientY]);
});
svg.addEventListener("pointermove", (event) => {
  const last = pointers.get(event.pointerId);
  if (!last) return;
  const next = [event.clientX, event.clientY];
  travelled += Math.hypot(next[0] - last[0], next[1] - last[1]);
  if (travelled < TAP_SLOP) return;
  svg.setPointerCapture(event.pointerId);
  if (pressed) {
    carrying = Boolean(gestures.grab?.(pressed));
    pressed = null;
  }
  if (carrying) return;
  const other = [...pointers].find(([id]) => id !== event.pointerId)?.[1];
  const middle = (point) => other
    ? [(point[0] + other[0]) / 2, (point[1] + other[1]) / 2] : point;
  const [before, after] = [toMap(...middle(last)), toMap(...middle(next))];
  view.x += after[0] - before[0];
  view.y += after[1] - before[1];
  pointers.set(event.pointerId, next);
  if (other) {
    const spread = (point) => Math.hypot(point[0] - other[0], point[1] - other[1]) || 1;
    zoomAt(after, spread(next) / spread(last));
  } else apply();
});
for (const type of ["pointerup", "pointercancel"]) {
  window.addEventListener(type, (event) => {
    if (!pointers.delete(event.pointerId) || !carrying) return;
    carrying = false;
    if (type === "pointerup") gestures.drop(event);
    else gestures.cancel();
  });
}
svg.addEventListener("wheel", (event) => {
  event.preventDefault();
  stopGliding();
  zoomAt(toMap(event.clientX, event.clientY), Math.exp(-event.deltaY * WHEEL_SPEED));
}, { passive: false });
new ResizeObserver(resize).observe(stage); // Also runs once before the map is first drawn.

// What's under the pointer

const aiming = () => stage.classList.contains("aiming"); // Then moves.js writes the read-out.

let announced = null; // Timer while an announcement is up, which pointing mustn't replace.

function endAnnouncement() {
  clearTimeout(announced);
  announced = null;
  readout.classList.remove("announcing");
}

export function announce(text) {
  endAnnouncement();
  readout.textContent = text;
  readout.hidden = false;
  readout.classList.add("announcing");
  announced = setTimeout(() => {
    endAnnouncement();
    readout.hidden = !aiming();
  }, ANNOUNCE_MS);
}

// A finger covers what's under it, so for touch the read-out goes at the other end.
let touched = false;
function keepClear({ clientY }) {
  const { top, height } = stage.getBoundingClientRect();
  const above = touched && clientY > top + height / 2;
  readout.style.setProperty("--clear", `${toasts.offsetHeight}px`);
  if (above === readout.classList.contains("above")) return;
  readout.classList.toggle("above", above);
  if (!readout.hidden && !STILL.matches) readout.animate({ opacity: [0, 1] }, SWAP_MS);
}

// Name the territory for a while, or until the pointer moves on.
let lingering = null;
function show(event) {
  if (aiming() || announced) return;
  clearTimeout(lingering);
  const { target } = event;
  const unit = target.closest("[data-unit]");
  const loc = unit?.dataset.unit ?? target.closest("[data-order-of]")?.dataset.orderOf
    ?? target.closest("[data-loc]")?.dataset.loc;
  if (!loc) {
    readout.hidden = true;
    return;
  }
  const { name, owner } = document.querySelector(`[data-loc="${loc}"]`).dataset;
  const units = [...document.querySelectorAll(`[data-unit="${loc}"]`)].map((u) => u.dataset.label);
  const text = [`${name} (${loc})`, owner && `held by ${owner}`, ...units]
    .filter(Boolean).join(" · ");
  if (readout.textContent !== text) readout.textContent = text;
  keepClear(event);
  readout.hidden = false;
  lingering = setTimeout(() => { readout.hidden = !aiming() && !announced; }, LINGER_MS);
}
svg.addEventListener("pointerdown", ({ pointerType }) => { touched = pointerType === "touch"; });
// A finger names a territory by tapping it, not by panning across it or lifting off.
svg.addEventListener("pointermove", (event) => {
  if (aiming()) keepClear(event);
  else if (event.pointerType !== "touch") show(event);
});
svg.addEventListener("pointerleave", ({ pointerType }) => {
  if (pointerType !== "touch") readout.hidden = !aiming() && !announced;
});
svg.addEventListener("click", (event) => {
  if (travelled >= TAP_SLOP) return;
  endAnnouncement();
  show(event);
  gestures.tap?.(event);
});

// Only animate changes made after the page has settled.
requestAnimationFrame(() => requestAnimationFrame(() => document.body.classList.add("ready")));
