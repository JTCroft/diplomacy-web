// Map zoom and pan, sliding panels, and the province read-out.
import "./arrows.js";

const [WIDTH, HEIGHT] = [1835, 1360];
const MAX_ZOOM = 6;
const WHEEL_SPEED = 0.0016;
const TAP_SLOP = 6;
const WIDE = window.matchMedia("(min-width: 900px)");
const PORTRAIT_FILL = 0.8; // Share of a tall screen's height the map starts at.

const stage = document.getElementById("stage");
const svg = document.getElementById("board");
const camera = document.getElementById("camera");
const readout = document.getElementById("readout");
const view = { zoom: 1, x: 0, y: 0 }; // In map units.

const fitScale = () => Math.min(stage.clientWidth / WIDTH, stage.clientHeight / HEIGHT);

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

document.querySelectorAll("[data-toggle]").forEach((button) =>
  button.addEventListener("click", () => {
    const panel = document.getElementById(button.dataset.toggle);
    setPanel(panel, !isOpen(panel));
  }));
panels.forEach((panel) => {
  panel.querySelector("[data-close]").addEventListener("click", () => closePanel(panel));
  const { open } = panel.dataset;
  if (open !== undefined && (open !== "wide" || WIDE.matches)) setPanel(panel, true);
});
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

// Visible area in unzoomed map units; wider than the map on wide screens.
function visible() {
  const scale = fitScale();
  return [stage.clientWidth / scale, stage.clientHeight / scale];
}

function clampAxis(offset, size, seen) {
  const margin = (seen - size) / 2;
  const scaled = size * view.zoom;
  if (scaled <= seen) return (size - scaled) / 2;
  return Math.min(-margin, Math.max(size + margin - scaled, offset));
}

function apply() {
  const [seenX, seenY] = visible();
  view.x = clampAxis(view.x, WIDTH, seenX);
  view.y = clampAxis(view.y, HEIGHT, seenY);
  camera.setAttribute("transform", `translate(${view.x} ${view.y}) scale(${view.zoom})`);
}

function zoomAt([x, y], factor) {
  const zoom = Math.min(MAX_ZOOM, Math.max(1, view.zoom * factor));
  view.x = x - ((x - view.x) * zoom) / view.zoom;
  view.y = y - ((y - view.y) * zoom) / view.zoom;
  view.zoom = zoom;
  apply();
}

// On a tall screen the whole map is tiny, so start closer in on your own units.
function startView() {
  const tall = stage.clientHeight * PORTRAIT_FILL / (HEIGHT * fitScale());
  if (stage.clientWidth >= stage.clientHeight || tall <= 1) return;
  const mine = [...document.querySelectorAll("#units .mine")];
  const places = mine.map((unit) => unit.transform.baseVal[0].matrix);
  const mean = (axis, middle) =>
    places.length ? places.reduce((sum, m) => sum + m[axis], 0) / places.length : middle;
  view.zoom = tall;
  view.x = WIDTH / 2 - mean("e", WIDTH / 2) * tall;
  view.y = HEIGHT / 2 - mean("f", HEIGHT / 2) * tall;
}

const pointers = new Map();
let travelled = 0;

svg.addEventListener("pointerdown", (event) => {
  if (event.button) return;
  if (!pointers.size) travelled = 0;
  pointers.set(event.pointerId, [event.clientX, event.clientY]);
});
svg.addEventListener("pointermove", (event) => {
  const last = pointers.get(event.pointerId);
  if (!last) return;
  const next = [event.clientX, event.clientY];
  travelled += Math.hypot(next[0] - last[0], next[1] - last[1]);
  if (travelled < TAP_SLOP) return;
  svg.setPointerCapture(event.pointerId);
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
  window.addEventListener(type, (event) => pointers.delete(event.pointerId));
}
svg.addEventListener("wheel", (event) => {
  event.preventDefault();
  zoomAt(toMap(event.clientX, event.clientY), Math.exp(-event.deltaY * WHEEL_SPEED));
}, { passive: false });
window.addEventListener("resize", apply);

// What's under the pointer

function show(target) {
  const unit = target.closest("[data-unit]");
  const loc = unit?.dataset.unit ?? target.closest("[data-loc]")?.dataset.loc;
  readout.hidden = !loc;
  if (!loc) return;
  const province = document.querySelector(`[data-loc="${loc}"]`);
  const { name, owner } = province.dataset;
  const units = [...document.querySelectorAll(`[data-unit="${loc}"]`)].map((u) => u.dataset.label);
  readout.textContent = [`${name} (${loc})`, owner && `held by ${owner}`, ...units]
    .filter(Boolean).join(" · ");
}
svg.addEventListener("pointerover", (event) => show(event.target));
svg.addEventListener("pointerleave", () => { readout.hidden = true; });
svg.addEventListener("click", (event) => {
  if (travelled >= TAP_SLOP) return;
  show(event.target);
  const unit = event.target.closest("[data-unit]");
  if (unit) document.dispatchEvent(new CustomEvent("unit-tap", { detail: unit.dataset.unit }));
});

startView();
apply();
// Only animate changes made after the page has settled.
requestAnimationFrame(() => requestAnimationFrame(() => document.body.classList.add("ready")));
