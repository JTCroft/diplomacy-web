// Cascading order choices with matching suggestions, and noticing when the game has moved on.
import { buildChooser } from "./builds.js";
import { NO_ORDER, buttonRow } from "./controls.js";
import { suggest } from "./helpers.js";
import { keepUnsent, offerUnsent, restoreUnsent } from "./unsent.js";

const POLL_MS = 3000;
const POLL_TIMEOUT_MS = 10000;
const RESIZE_MS = 220;
const SLIDE_MS = 260;
const WELCOMED = "welcomed"; // Where the game last welcomed to is kept.
const PHONE = window.matchMedia("(max-width: 40rem)"); // As in style.css.
const RESIZES = window.matchMedia("(prefers-reduced-motion: no-preference)");
const LOCATE_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true">'
  + '<circle cx="12" cy="12" r="6"/><path d="M12 2v5m0 10v5M2 12h5m10 0h5"/></svg>';
const unitIcon = (kind) => '<svg class="kind" viewBox="0 0 24 24" aria-hidden="true">'
  + `<use href="#glyph-${kind}"/></svg>`;
let edited = false;

// The lobby shares this file but only has a picture of the board.
const hasBoard = Boolean(document.getElementById("stage"));
const { drawOrders } = hasBoard ? await import("./arrows.js") : {};
const { announce, flash, openPanel, settle, showUnit } = hasBoard ? await import("./board.js") : {};
const { enableMoves, showChoices, unitOf } = hasBoard ? await import("./moves.js") : {};

function redraw() {
  const orders = {};
  for (const fieldset of document.querySelectorAll("[data-slot]")) {
    (orders[fieldset.dataset.power] ??= []).push(fieldset.querySelector("input").value);
  }
  drawOrders(orders, {}, true);
  keepUnsent();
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
    const add = (control, depth, options) => {
      // One of two menus, which a unit's card has side by side.
      if (depth && options.some((o) => o.path.length > 2)) control.classList.add("half");
      control.setAttribute("aria-label", `${slot.label}, choice ${depth + 1}`);
      fieldset.append(control);
    };
    for (let depth = start; ; depth++) {
      if (depth && !path[depth - 1]) {
        // A menu that depends on an empty one shows from the start, but waits for it.
        const later = matching(path.slice(0, depth - 1)).filter((o) => o.path.length > depth);
        if (depth > 1 && later.length) {
          const waiting = menu([], "", "Choose…");
          waiting.disabled = true;
          add(waiting, depth, later);
        }
        return;
      }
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
      add(control, depth, options);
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

// Buttons under a slot's choices that finish it, or give your other units orders to go with it.
function drawHelpers(fieldset, { groups, warning }, give) {
  // On a phone each group scrolls sideways, and should stay where it was.
  const scrolled = Object.fromEntries([...fieldset.querySelectorAll(".helpers .line")]
    .map((line) => [line.parentElement.ariaLabel, line.scrollLeft]));
  fieldset.querySelector(".helpers")?.remove();
  if (!groups.length && !warning) return;
  const box = document.createElement("div");
  box.className = "helpers";
  if (warning) {
    const note = document.createElement("div");
    note.className = "mismatch";
    const text = document.createElement("div");
    text.textContent = warning;
    note.append(document.getElementById("warning-icon").content.cloneNode(true), text);
    box.append(note);
  }
  for (const { label, items } of groups) {
    const group = document.createElement("div");
    group.setAttribute("role", "group");
    group.setAttribute("aria-label", label);
    const heading = document.createElement("span");
    heading.textContent = label;
    const line = document.createElement("div");
    line.className = "line";
    group.append(heading, line);
    for (const item of items) {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = item.text;
      button.dataset.gives = item.order;
      button.disabled = item.state === "busy";
      button.setAttribute("aria-pressed", item.state === "on");
      if (item.state === "busy") button.title = `${item.slot.label} already has an order`;
      button.addEventListener("click", () => give(item));
      line.append(button);
    }
    box.append(group);
  }
  fieldset.append(box);
  for (const line of box.querySelectorAll(".line")) {
    line.scrollLeft = scrolled[line.parentElement.ariaLabel] ?? 0;
  }
}

const data = document.getElementById("slots");
if (data) {
  edited = restoreUnsent();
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
  // With the filter on, leave out the units that have orders, apart from the one in use.
  const hasOrder = (fieldset) => Boolean(fieldset.querySelector("input").value);
  const leaveOut = () => {
    const on = filter.ariaPressed === "true";
    for (const fieldset of Object.values(fieldsets)) {
      const used = fieldset === chosen || fieldset === working;
      fieldset.classList.toggle("given", on && !used && hasOrder(fieldset));
    }
  };
  const refresh = () => {
    greyOutTaken(slots);
    const orders = Object.fromEntries(slots.map(({ key }) =>
      [key, fieldsets[key].querySelector("input").value]));
    const done = Object.values(orders).filter(Boolean).length;
    const left = slots.length - done;
    const mark = filter.querySelector(".mark");
    mark.textContent = left || "\u2713";
    mark.className = `mark ${left ? "due" : "done"}`;
    filter.ariaLabel = `Show only units without orders (${left})`;
    filter.disabled = !left && filter.ariaPressed !== "true";
    leaveOut();
    for (const slot of slots) {
      const home = fieldsets[slot.key];
      const verb = choicesIn(home)[0].value;
      drawHelpers(home, suggest(slot, slots, orders, verb), (item) => {
        edited = true;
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
    const box = () => { // To a fraction of a pixel, or it would shift as it finished.
      const { top, marginTop, height } = getComputedStyle(panel);
      return { top: parseFloat(top) + parseFloat(marginTop), height: parseFloat(height) };
    };
    const before = box();
    resizing?.cancel(); // Or it would hide the new height.
    panel.classList.toggle("placing", !open);
    change();
    const after = box();
    panel.classList.remove("placing");
    if (open && before.height !== after.height && RESIZES.matches) {
      const at = ({ top, height }) =>
        ({ ...!PHONE.matches && { top: `${top}px` }, // A phone's boxes hang from the bottom.
          marginBlock: 0, height: `${height}px`, maxHeight: `${height}px` });
      resizing = panel.animate([at(before), at(after)], { duration: RESIZE_MS, easing: "ease-out" });
    }
    return after.height;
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
    leaveOut();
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
    const name = document.createElement("span");
    name.textContent = label;
    button.innerHTML = '<span class="names"><span class="title">'
      + `${unitIcon(label.startsWith("Fleet") ? "F" : "A")}</span></span>${LOCATE_ICON}`;
    button.querySelector(".title").append(name);
    button.addEventListener("click", () => {
      locate(fieldsets[key], unit);
      flash(unit);
    });
    fieldsets[key].querySelector("legend").replaceChildren(button);
  }
  // Go through the units one card at a time, and round again.
  // Stepping to another unit slides its name in from that side, pushing the last one out.
  let endSlide = () => {};
  const slideName = (from, to, way) => {
    endSlide();
    if (!RESIZES.matches || from === to) return;
    const names = to.querySelector(".names");
    const title = names.firstChild;
    const leaving = from.querySelector(".title").cloneNode(true);
    leaving.ariaHidden = "true";
    names.append(leaving);
    names.classList.add("sliding");
    const slide = (element, start, end) => element.animate(
      { translate: [`${start * 100}%`, `${end * 100}%`] },
      { duration: SLIDE_MS, easing: "ease-out" });
    const slides = [slide(title, way, 0), slide(leaving, 0, -way)];
    endSlide = () => {
      slides.forEach((animation) => animation.cancel());
      leaving.remove();
      names.classList.remove("sliding");
      endSlide = () => {};
    };
    slides[0].onfinish = endSlide;
  };
  const located = slots.filter(({ key }) => unitOf(key)).map(({ key }) => key);
  for (const button of panel.querySelectorAll("[data-step]")) {
    button.hidden = located.length < 2;
    button.addEventListener("click", () => {
      const way = Number(button.dataset.step);
      const key = located.at((located.indexOf(chosen.dataset.slot) + way) % located.length);
      const last = chosen;
      locate(fieldsets[key], unitOf(key));
      slideName(last, fieldsets[key], way);
    });
  }
  // Turns itself off once every unit has an order.
  const applyFilter = (on = filter.ariaPressed === "true") => {
    filter.ariaPressed = String(on && !Object.values(fieldsets).every(hasOrder));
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
    // Scroll by the list's full height, before it starts growing from the card's.
    resize(() => {
      panel.classList.remove("single");
      goToChosen();
    });
  };
  showAll.addEventListener("click", openAll);
  const close = () => panel.querySelector("[data-close]").click();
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
  offerUnsent({
    resume() {
      if (!panel.matches(".open")) {
        document.querySelector(`[data-toggle="${panel.id}"]`).click();
      }
    },
    discard: () => location.replace(document.getElementById("live").dataset.home),
  });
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
      // Only worth opening if another unit could help, or is in the way.
      const helped = fieldsets[slot.key].querySelector(".helpers :is(button:enabled, .mismatch)");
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
  form.addEventListener("click", (event) => {
    leave(event);
    // Not as focus moves, or what's being pressed could slide from under the pointer.
    if (event.target.closest("[data-slot]")) holdStill(working, leaveOut);
  }, { capture: true });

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

// Once dismissed, it stays away for the rest of that game.
const welcome = document.getElementById("welcome");
if (welcome && localStorage.getItem(WELCOMED) === welcome.dataset.game) welcome.remove();
welcome?.querySelector(".close").addEventListener("click", () => {
  localStorage.setItem(WELCOMED, welcome.dataset.game);
  welcome.remove();
});

const who = document.getElementById("who");
who?.addEventListener("click", () => {
  const list = document.getElementById("waiting");
  list.hidden = !list.hidden;
  who.ariaExpanded = String(!list.hidden);
});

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
