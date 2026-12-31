// Cascading order choices with matching suggestions, and noticing when the game has moved on.
import { suggest } from "./helpers.js";

const POLL_MS = 20000;
const NO_ORDER = "No order";
let edited = false;

// The lobby shares this file but has no board.
const hasBoard = Boolean(document.getElementById("board"));
const { drawOrders } = hasBoard ? await import("./arrows.js") : {};
const { openPanel } = hasBoard ? await import("./board.js") : {};

function redraw() {
  const orders = {};
  for (const fieldset of document.querySelectorAll("[data-slot]")) {
    (orders[fieldset.dataset.power] ??= []).push(fieldset.querySelector("input").value);
  }
  drawOrders(orders);
}

// An order's first choice is a row of buttons and the rest are menus. Both have
// the class "choice" and a `value`.
const choicesIn = (fieldset) => [...fieldset.querySelectorAll(".choice")];
const optionsOf = (control) => control.options ?? control.children;

function focusOn(control) {
  (control.querySelector("[aria-pressed=true]") ?? control).focus({ preventScroll: true });
}

function buttonRow(steps, value, onPick) {
  const row = document.createElement("div");
  row.className = "choice segments";
  row.setAttribute("role", "group");
  const mark = (step) => {
    row.value = step;
    for (const button of row.children) {
      button.setAttribute("aria-pressed", button.value === step);
    }
  };
  for (const step of ["", ...steps]) {
    const button = document.createElement("button");
    button.type = "button";
    button.value = step;
    button.textContent = step || NO_ORDER;
    button.addEventListener("click", () => {
      button.focus({ preventScroll: true }); // Safari doesn't by itself.
      if (step === row.value) return;
      mark(step);
      onPick(step);
    });
    row.append(button);
  }
  mark(value);
  return row;
}

function menu(steps, value, blank, onPick) {
  const select = document.createElement("select");
  select.className = "choice";
  select.add(new Option(blank, ""));
  steps.forEach((step) => select.add(new Option(step, step)));
  select.value = value;
  select.addEventListener("change", () => onPick(select.value));
  return select;
}

// Builds and disbands are numbered slots sharing one list, and each place can
// be used once. Grey out whatever the other slots have taken.
const provinceOf = (order) => (order === "WAIVE" ? "" : order.split(" ")[1].slice(0, 3));

function greyOutTaken(slots) {
  const numbered = slots.filter((slot) => /\d$/.test(slot.key));
  const chosen = numbered.map((slot) =>
    document.querySelector(`[data-slot="${slot.key}"] input`).value);
  numbered.forEach((slot, index) => {
    const taken = new Set(chosen.filter((order, i) => order && i !== index)
      .map(provinceOf).filter(Boolean));
    const path = [];
    choicesIn(document.querySelector(`[data-slot="${slot.key}"]`)).forEach((control, depth) => {
      for (const choice of optionsOf(control)) {
        if (!choice.value) continue;
        const steps = [...path, choice.value];
        choice.disabled = slot.options
          .filter((o) => steps.every((step, i) => o.path[i] === step))
          .every((o) => taken.has(provinceOf(o.order)));
      }
      path[depth] = control.value;
    });
  });
}

function buildSlot(fieldset, slot, onChange) {
  const input = fieldset.querySelector("input");
  // Units to disband are a list of any length, so they stay in a menu.
  const listed = slot.label.startsWith("Disband");
  const matching = (path) =>
    slot.options.filter((o) => path.every((step, i) => o.path[i] === step));

  // Draws the choices from `start` on. The one just used is left alone, as
  // replacing it and focusing the copy makes phones open its menu again.
  function draw(path, start = 0) {
    choicesIn(fieldset).slice(start).forEach((control) => control.remove());
    input.value = "";
    for (let depth = start; ; depth++) {
      if (depth && !path[depth - 1]) return;
      const options = matching(path.slice(0, depth));
      const steps = [...new Set(options.map((o) => o.path[depth]).filter(Boolean))];
      if (!steps.length) {
        input.value = options[0].order;
        return;
      }
      if (depth > 0 && steps.length === 1) path[depth] = steps[0];
      const value = path[depth] ?? "";
      const pick = (step) => {
        edited = true;
        draw([...path.slice(0, depth), step], depth + 1);
        onChange();
      };
      const control = depth || listed
        ? menu(steps, value, depth ? "Choose…" : NO_ORDER, pick) : buttonRow(steps, value, pick);
      control.setAttribute("aria-label", `${slot.label}, choice ${depth + 1}`);
      fieldset.append(control);
    }
  }

  const set = (order) =>
    draw([...(slot.options.find((o) => o.order === order)?.path ?? [])]);
  set(input.value);
  return set;
}

// Run a change without the slot being worked on moving, whatever grows above it.
function holdStill(fieldset, change) {
  const before = fieldset.getBoundingClientRect().top;
  change();
  fieldset.closest(".panel-body").scrollTop += fieldset.getBoundingClientRect().top - before;
}

// Buttons under a slot's choices that give your other units orders to go with it.
function drawHelpers(fieldset, { groups, warning }, give) {
  fieldset.querySelector(".helpers")?.remove();
  if (!groups.length && !warning) return;
  const box = document.createElement("div");
  box.className = "helpers";
  if (warning) {
    const note = document.createElement("p");
    note.className = "mismatch";
    note.textContent = warning;
    box.append(note);
  }
  for (const { label, items } of groups) {
    const group = document.createElement("div");
    group.setAttribute("role", "group");
    group.setAttribute("aria-label", label);
    const heading = document.createElement("span");
    heading.textContent = label;
    group.append(heading);
    for (const item of items) {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = item.text;
      button.dataset.gives = item.order;
      button.disabled = item.state === "busy";
      button.setAttribute("aria-pressed", item.state === "on");
      if (item.state === "busy") button.title = `${item.slot.label} already has an order`;
      button.addEventListener("click", () => give(item));
      group.append(button);
    }
    box.append(group);
  }
  fieldset.append(box);
}

const data = document.getElementById("slots");
if (data) {
  const slots = JSON.parse(data.textContent);
  const fieldsets = Object.fromEntries(slots.map((slot) =>
    [slot.key, document.querySelector(`[data-slot="${slot.key}"]`)]));
  const setters = {};
  const refresh = () => {
    greyOutTaken(slots);
    const orders = Object.fromEntries(slots.map(({ key }) =>
      [key, fieldsets[key].querySelector("input").value]));
    for (const slot of slots) {
      drawHelpers(fieldsets[slot.key], suggest(slot, slots, orders), (item) => {
        edited = true;
        const home = fieldsets[slot.key];
        holdStill(home, () => {
          setters[item.slot.key](item.state === "on" ? "" : item.order);
          refresh();
        });
        // The buttons were redrawn; stay on the same one, or its choices if it has gone.
        focusOn(home.querySelector(`[data-gives="${item.order}"]`) ?? choicesIn(home)[0]);
      });
    }
    redraw();
  };
  for (const slot of slots) {
    setters[slot.key] = buildSlot(fieldsets[slot.key], slot,
      () => holdStill(fieldsets[slot.key], refresh));
  }
  refresh();

  // Tapping your unit goes to its order; working on an order marks its unit.
  document.addEventListener("unit-tap", ({ detail }) => {
    const slot = document.querySelector(`[data-slot="${detail}"]`);
    if (!slot) return;
    openPanel("orders-panel");
    slot.scrollIntoView({ block: "center" });
    focusOn(choicesIn(slot)[0]);
  });
  const form = document.getElementById("orders");
  const mark = (event) => {
    const key = event.type === "focusin" && event.target.closest("[data-slot]")?.dataset.slot;
    document.querySelectorAll("[data-unit]").forEach((unit) =>
      unit.classList.toggle("active", unit.dataset.unit === key));
  };
  form.addEventListener("focusin", mark);
  form.addEventListener("focusout", mark);

  // A half-made choice would otherwise be dropped silently.
  form.addEventListener("submit", (event) => {
    const unfinished = [...document.querySelectorAll("[data-slot] select")].find(
      (s) => !s.value && s.previousElementSibling?.matches(".choice"));
    if (unfinished) {
      event.preventDefault();
      unfinished.setCustomValidity("Finish this order, or set it back to “No order”.");
      unfinished.reportValidity();
      unfinished.setCustomValidity("");
    }
  });
}

const live = document.getElementById("live");
async function poll() {
  if (document.hidden) return;
  try {
    const response = await fetch(live.dataset.status);
    // Signed out here, or the game was cancelled.
    if (response.redirected && !hasBoard) location.replace(live.dataset.home);
    if (!response.ok || response.redirected) return;
    const { version } = await response.json();
    if (version === live.dataset.version) return;
    // Wait for someone reading the rules, who may have opened them just now.
    const rules = document.querySelector(":popover-open");
    if (rules) {
      rules.addEventListener("toggle", poll, { once: true });
      return;
    }
    const confirming = document.querySelector('[name="accepted"]');
    if (edited || confirming) document.getElementById("stale").hidden = false;
    else location.replace(live.dataset.home);
  } catch {
    // Offline; try again next time.
  }
}
setInterval(poll, POLL_MS);
document.addEventListener("visibilitychange", poll);
