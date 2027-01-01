// Moving a unit on the map itself: drag it, or double-tap it and then tap where it should go.
import { spot } from "./arrows.js";
import { closePanels, gestures, openPanel, toBoard } from "./board.js";

const DOUBLE_TAP_MS = 300;
const FADE_MS = 200; // Keep --fade in style.css the same.
const BY_CONVOY = "Move by convoy";
const MOVES = ["Move", "Retreat", BY_CONVOY]; // A plain move is preferred to a convoy.

const stage = document.getElementById("stage");
const board = document.getElementById("board");
const readout = document.getElementById("readout");
const layer = document.getElementById("targets");

let slots = {};
let handlers = {};
// The unit being moved: {unit, slot, targets, closed, ghost}, or with an `action` if its
// card is open and only needs a place choosing.
let aim = null;
let firstTap = null;

const provinceAt = (loc) => document.querySelector(`[data-loc="${loc}"]`);

// {province: {name, action, ways}}, with a way for each coast a fleet could choose.
function targetsOf(slot, actions = MOVES) {
  const targets = {};
  for (const action of actions) {
    for (const { order, path } of slot.options) {
      if (path[0] !== action) continue;
      const loc = order.split(" ")[3];
      const target = targets[loc.slice(0, 3)] ??=
        { name: provinceAt(loc.slice(0, 3)).dataset.name, action, ways: [] };
      if (target.action === action) target.ways.push({ loc, order });
    }
  }
  return targets;
}

// Your unit in a province. A dislodged one shares it with the unit that dislodged it.
export function unitOf(loc) {
  const mine = `#units .mine[data-unit="${loc}"]`;
  return document.querySelector(`${mine}.dislodged`) ?? document.querySelector(mine);
}

// The unit at an event, or the one whose order's arrow is there.
function unitAt({ target }) {
  const loc = target.closest("[data-order-of]")?.dataset.orderOf;
  return loc ? unitOf(loc) : target.closest("[data-unit]");
}

// The slot for a unit that can be moved, if it is one.
function movable(unit) {
  const slot = unit?.matches(".mine") && slots[unit.dataset.unit];
  if (!slot) return null;
  const retreating = slot.options.some(({ path }) => path[0] === "Retreat");
  if (retreating && !unit.matches(".dislodged")) return null;
  return slot.options.some(({ path }) => MOVES.includes(path[0])) ? slot : null;
}

function forgetTap() {
  clearTimeout(firstTap?.timer);
  firstTap = null;
}

function begin(unit, dragged) {
  forgetTap();
  readout.classList.remove("announcing");
  if (aim) stop();
  const slot = movable(unit);
  aim = { unit, slot, targets: targetsOf(slot), closed: closePanels() };
  highlight();
  if (dragged) {
    aim.ghost = unit.cloneNode(true);
    aim.ghost.classList.add("ghost");
    delete aim.ghost.dataset.unit;
    document.getElementById("arrows").after(aim.ghost);
  }
  describe();
}

// Show where a unit can go by the kind of move chosen on its card. No slot clears it.
export function showChoices(slot, action) {
  if (aim && !aim.action) return; // The unit is being moved on the map instead.
  if (aim?.slot === slot && aim?.action === action) return;
  if (aim) stop();
  const unit = slot && MOVES.includes(action)
    && [...document.querySelectorAll("#units .mine")].find((u) => movable(u) === slot);
  if (!unit) return;
  aim = { unit, slot, action, targets: targetsOf(slot, [action]) };
  stage.classList.add("from-card");
  highlight();
  describe();
}

function highlight() {
  stage.classList.add("aiming");
  aim.unit.classList.add("moving");
  for (const [loc, { action }] of Object.entries(aim.targets)) {
    const province = provinceAt(loc);
    province.classList.add("reachable");
    const outline = province.cloneNode();
    outline.setAttribute("class", action === BY_CONVOY ? "target by-convoy" : "target");
    delete outline.dataset.loc;
    outline.dataset.target = loc;
    layer.append(outline);
  }
}

function stop() {
  stage.classList.remove("aiming", "from-card");
  aim.unit.classList.remove("moving");
  aim.ghost?.remove();
  document.querySelectorAll(".reachable").forEach((p) => p.classList.remove("reachable"));
  for (const outline of layer.children) {
    delete outline.dataset.target;
    outline.classList.remove("pointed");
    outline.classList.add("leaving");
    setTimeout(() => outline.remove(), FADE_MS);
  }
  readout.hidden = true;
  aim = null;
}

function cancel() {
  if (!aim || aim.action) return; // A card's choices last until it closes.
  const { closed } = aim;
  stop();
  closed.forEach(openPanel);
}

function locAt({ clientX, clientY }) {
  return document.elementsFromPoint(clientX, clientY).find((e) => e.dataset.loc)?.dataset.loc;
}

function describe(loc) {
  const target = aim.targets[loc];
  for (const outline of layer.children) {
    outline.classList.toggle("pointed", Boolean(loc) && outline.dataset.target === loc);
  }
  const [verb] = Object.values(aim.targets)[0].action.toLowerCase().split(" ");
  const how = aim.action === BY_CONVOY ? " by convoy" : "";
  readout.hidden = false;
  readout.textContent = target
    ? `${aim.slot.label}: ${verb} to ${target.name}${target.action === BY_CONVOY ? " by convoy" : ""}`
    : `${aim.slot.label}: choose where to ${verb}${how}`;
}

// Give the order for the place under the pointer. Returns whether there was one.
function choose(event) {
  const target = aim.targets[locAt(event)];
  if (!target) return false;
  const [x, y] = toBoard(event.clientX, event.clientY);
  const gap = ({ loc }) => Math.hypot(spot(loc)[0] - x, spot(loc)[1] - y);
  const { order } = target.ways.reduce((best, way) => (gap(way) < gap(best) ? way : best));
  const { slot } = aim;
  stop();
  handlers.choose(slot, order);
  return true;
}

function tap(event) {
  const unit = unitAt(event);
  if (aim) {
    const { unit: moving, action } = aim;
    if (choose(event)) return;
    cancel();
    if (!action && (!unit || unit === moving)) return;
  }
  const before = firstTap?.unit;
  forgetTap();
  if (!unit) {
    handlers.dismiss();
    return;
  }
  const slot = slots[unit.dataset.unit];
  if (!slot) return;
  if (!movable(unit)) handlers.open(slot);
  else if (before === unit) begin(unit);
  else {
    // Opening the panel can cover the map, so wait in case of a second tap.
    firstTap = { unit, timer: setTimeout(() => {
      firstTap = null;
      handlers.open(slot);
    }, DOUBLE_TAP_MS) };
  }
}

board.addEventListener("pointermove", (event) => {
  if (!aim) return;
  describe(locAt(event));
  aim.ghost?.setAttribute("transform", `translate(${toBoard(event.clientX, event.clientY)})`);
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") cancel();
});

// `open(slot)` shows a unit's order, `choose(slot, order)` gives it one, and `dismiss()`
// puts away a card.
export function enableMoves(list, { open, choose: give, dismiss }) {
  slots = Object.fromEntries(list.map((slot) => [slot.key, slot]));
  handlers = { open, choose: give, dismiss };
  document.querySelectorAll("#units .mine").forEach((unit) =>
    unit.classList.toggle("movable", Boolean(movable(unit))));
  Object.assign(gestures, {
    tap,
    cancel,
    grab(unit) {
      if (!movable(unit)) return false;
      begin(unit, true);
      return true;
    },
    drop(event) {
      if (aim && !choose(event)) cancel();
    },
  });
}
