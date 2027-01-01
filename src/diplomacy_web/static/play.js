// Cascading order choices with matching suggestions, and noticing when the game has moved on.
import { buildChooser } from "./builds.js";
import { NO_ORDER, buttonRow } from "./controls.js";
import { suggest } from "./helpers.js";

const POLL_MS = 3000;
const POLL_TIMEOUT_MS = 10000;
const RESIZE_MS = 220;
const PHONE = window.matchMedia("(max-width: 40rem)"); // As in style.css.
const RESIZES = window.matchMedia("(prefers-reduced-motion: no-preference)");
const LOCATE_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true">'
  + '<circle cx="12" cy="12" r="6"/><path d="M12 2v5m0 10v5M2 12h5m10 0h5"/></svg>';
let edited = false;

// The lobby shares this file but has no board.
const hasBoard = Boolean(document.getElementById("board"));
const { drawOrders } = hasBoard ? await import("./arrows.js") : {};
const { announce, flash, openPanel, settle, showUnit } = hasBoard ? await import("./board.js") : {};
const { enableMoves, showChoices, unitOf } = hasBoard ? await import("./moves.js") : {};

function redraw() {
  const orders = {};
  for (const fieldset of document.querySelectorAll("[data-slot]")) {
    (orders[fieldset.dataset.power] ??= []).push(fieldset.querySelector("input").value);
  }
  drawOrders(orders, {}, true);
  forgetWarning(JSON.stringify(orders));
}

// A warning about the orders is only for those it was given for. Once they change,
// submitting starts again, so that anything still missing is pointed out.
let warnedOf = null;

function forgetWarning(orders) {
  warnedOf ??= orders;
  const button = document.querySelector("[data-afresh]");
  if (!button || orders === warnedOf) return;
  document.getElementById("warning").remove();
  document.querySelectorAll('[name="accepted"]').forEach((input) => input.remove());
  button.textContent = button.dataset.afresh;
  delete button.dataset.afresh;
}

// An order's first choice is a row of buttons and the rest are menus. Both have
// the class "choice" and a `value`.
const choicesIn = (fieldset) => [...fieldset.querySelectorAll(".choice")];
const optionsOf = (control) => control.options ?? control.children;

function focusOn(control, options) {
  (control.querySelector("[aria-pressed=true]") ?? control)
    .focus({ preventScroll: true, ...options });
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

// Disbands are numbered slots sharing one list, and each unit can be used once. Grey out whatever the other slots have taken.
const provinceOf = (order) => order.split(" ")[1].slice(0, 3);

function greyOutTaken(slots) {
  const numbered = slots.filter((slot) => /\d$/.test(slot.key));
  const chosen = numbered.map((slot) =>
    document.querySelector(`[data-slot="${slot.key}"] input`).value);
  numbered.forEach((slot, index) => {
    const taken = new Set(chosen.filter((order, i) => order && i !== index)
      .map(provinceOf));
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
  const given = JSON.parse(data.textContent);
  const slots = given.filter(({ label }) => !label.startsWith("Build"));
  for (const fieldset of document.querySelectorAll(".builds")) {
    const keys = [...fieldset.querySelectorAll("[data-slot]")].map((e) => e.dataset.slot);
    buildChooser(fieldset, given.filter(({ key }) => keys.includes(key)), () => {
      edited = true;
      redraw();
    });
  }
  const fieldsets = Object.fromEntries(slots.map((slot) =>
    [slot.key, document.querySelector(`[data-slot="${slot.key}"]`)]));
  const setters = {};
  const panel = document.getElementById("orders-panel");
  const showAll = document.getElementById("show-all");
  const filter = document.getElementById("without-orders");
  let chosen = null; // The order of the unit picked on the map.
  let working = null; // The one last used, which in the full list may be another.
  // While an order needs a place to move to, show the possible ones on the map. A phone's
  // full list covers it.
  const showPlaces = () => {
    const showing = panel.matches(PHONE.matches ? ".single.open" : ".open");
    const [action, place] = working && showing ? choicesIn(working) : [];
    if (place && !place.value) {
      showChoices(slots.find(({ key }) => key === working.dataset.slot), action.value);
    } else showChoices(null);
  };
  const refresh = () => {
    greyOutTaken(slots);
    const orders = Object.fromEntries(slots.map(({ key }) =>
      [key, fieldsets[key].querySelector("input").value]));
    const done = Object.values(orders).filter(Boolean).length;
    showAll.textContent = `All orders (${done}/${slots.length})`;
    const left = slots.length - done;
    const mark = filter.querySelector(".mark");
    mark.textContent = left || "\u2713";
    mark.className = `mark ${left ? "due" : "done"}`;
    filter.ariaLabel = `Show only units without orders (${left})`;
    filter.disabled = !left && filter.ariaPressed !== "true";
    for (const { key } of slots) if (!orders[key]) fieldsets[key].classList.remove("given");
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
    showPlaces();
  };
  for (const slot of slots) {
    setters[slot.key] = buildSlot(fieldsets[slot.key], slot,
      () => holdStill(fieldsets[slot.key], refresh));
  }
  refresh();

  // Tapping or moving your unit goes to its order.
  // Change what the panel shows. An open box resizes; a closed one is first put where
  // it will slide in from. Returns the new height.
  let resizing = null;
  const resize = (change) => {
    const open = panel.matches(".open");
    const before = panel.offsetHeight;
    resizing?.cancel(); // Or it would hide the new height.
    panel.classList.toggle("placing", !open);
    change();
    const after = panel.offsetHeight;
    panel.classList.remove("placing");
    if (open && before !== after && RESIZES.matches) {
      const at = (height) => ({ height: `${height}px`, maxHeight: `${height}px` });
      resizing = panel.animate([at(before), at(after)], { duration: RESIZE_MS, easing: "ease-out" });
    }
    return after;
  };
  // Switch between one unit and all of them.
  const setSingle = (single) => resize(() => panel.classList.toggle("single", single));
  panel.classList.toggle("only", slots.length === 1);
  // The chosen unit is marked on the map for as long as its order is showing.
  const markUnit = () => {
    document.querySelectorAll(".unit.active").forEach((unit) => unit.classList.remove("active"));
    if (!chosen || !panel.matches(".open")) return;
    unitOf(chosen.dataset.slot)?.classList.add("active");
  };
  const select = (fieldset) => {
    chosen?.classList.remove("chosen");
    chosen = working = fieldset;
    chosen?.classList.add("chosen");
    chosen?.classList.remove("given");
    markUnit();
    showPlaces();
  };
  new MutationObserver(() => {
    showPlaces();
    markUnit();
    if (!panel.matches(PHONE.matches ? ".single.open" : ".open")) settle();
  }).observe(panel, { attributeFilter: ["class"] });
  const goToChosen = (options) => {
    chosen.scrollIntoView({ block: "center" });
    focusOn(choicesIn(chosen)[0], options);
  };
  // Show a unit's order on its card, or in the full list if that is already open.
  const open = ({ key }) => {
    const quietly = { focusVisible: false }; // It came from the map, not the keyboard.
    select(fieldsets[key]);
    if (panel.matches(".open:not(.single)")) {
      goToChosen(quietly);
      return;
    }
    setSingle(true);
    openPanel(panel.id);
    panel.querySelector(".panel-body").scrollTop = 0;
    focusOn(choicesIn(chosen)[0], quietly);
    showPlaces();
  };
  // Show where a unit is. On a phone the full list hides the map, so go to its card.
  const locate = (fieldset, unit) => {
    const height = resize(() => {
      select(fieldset);
      if (PHONE.matches) panel.classList.add("single");
    });
    if (panel.matches(".single")) panel.querySelector(".panel-body").scrollTop = 0;
    const box = panel.getBoundingClientRect();
    const below = window.innerHeight - box.bottom + height;
    showUnit(unit, PHONE.matches ? { bottom: below } : { right: window.innerWidth - box.left });
  };
  for (const { key, label } of slots) {
    const unit = unitOf(key);
    if (!unit) continue;
    const button = document.createElement("button");
    button.type = "button";
    button.className = "locate";
    button.title = "Show on the map";
    button.innerHTML = LOCATE_ICON;
    button.prepend(label);
    button.addEventListener("click", () => {
      locate(fieldsets[key], unit);
      flash(unit);
    });
    fieldsets[key].querySelector("legend").replaceChildren(button);
  }
  // Go through the units one card at a time, and round again.
  const located = slots.filter(({ key }) => unitOf(key)).map(({ key }) => key);
  for (const button of panel.querySelectorAll("[data-step]")) {
    button.hidden = located.length < 2;
    button.addEventListener("click", () => {
      const at = located.indexOf(chosen.dataset.slot) + Number(button.dataset.step);
      const key = located.at(at % located.length);
      locate(fieldsets[key], unitOf(key));
    });
  }
  // Leave out the units that have orders. One given an order meanwhile stays until
  // the list is next opened, and the chosen one always shows.
  const applyFilter = (on = filter.ariaPressed === "true") => {
    const given = (fieldset) => Boolean(fieldset.querySelector("input").value);
    const all = Object.values(fieldsets);
    const wanted = on && !all.every(given);
    filter.ariaPressed = String(wanted);
    for (const fieldset of all) {
      fieldset.classList.toggle("given", wanted && fieldset !== chosen && given(fieldset));
    }
    refresh();
  };
  filter.hidden = slots.length < 2 || !slots.some(({ key }) => unitOf(key));
  filter.addEventListener("click", () => {
    select(null);
    applyFilter(filter.ariaPressed !== "true");
    panel.querySelector(".panel-body").scrollTop = 0;
  });
  const openAll = () => {
    applyFilter();
    setSingle(false);
    goToChosen();
  };
  showAll.addEventListener("click", openAll);
  const close = () => panel.querySelector("[data-close]").click();
  document.getElementById("one-done").addEventListener("click", close);
  // The tab at the map's edge is for every order, even when a card is showing.
  document.querySelector(`[data-toggle="${panel.id}"]`).addEventListener("click", (event) => {
    if (panel.matches(".single.open")) {
      event.stopImmediatePropagation();
      openAll();
    } else {
      select(null);
      applyFilter();
      setSingle(false);
    }
  }, { capture: true });
  enableMoves(slots, {
    open,
    dismiss() {
      if (panel.matches(".single.open")) close();
    },
    choose(slot, order) {
      edited = true;
      if (panel.matches(".open:not(.single)")) {
        holdStill(fieldsets[slot.key], () => {
          setters[slot.key](order);
          refresh();
        });
        return;
      }
      setters[slot.key](order);
      refresh();
      // Only worth opening if another unit could help.
      const helped = fieldsets[slot.key].querySelector(".helpers button:enabled");
      if (helped || panel.matches(".open")) open(slot);
      else {
        const [action, place] = slot.options.find((o) => o.order === order).path;
        announce(`${slot.label}: ${action.toLowerCase()} to ${place}`);
      }
    },
  });
  const form = document.getElementById("orders");
  // Working on another order in the full list leaves the chosen unit behind.
  const leave = ({ target }) => {
    const slot = target.closest("[data-slot]");
    if (!slot || slot === working) return;
    if (slot !== chosen && !panel.matches(".single")) select(null);
    working = slot;
    showPlaces();
  };
  form.addEventListener("focusin", leave);
  form.addEventListener("click", leave, { capture: true });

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
let polling = false;
async function poll() {
  if (polling || document.hidden || document.querySelector(".aiming:not(.from-card)")) return;
  polling = true;
  try {
    const response = await fetch(live.dataset.status,
      { signal: AbortSignal.timeout(POLL_TIMEOUT_MS) });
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
    // Offline or slow; try again next time.
  } finally {
    polling = false;
  }
}
setInterval(poll, POLL_MS);
document.addEventListener("visibilitychange", poll);
