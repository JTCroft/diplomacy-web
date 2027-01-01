// Builds: a row for each free home centre, filling the numbered slots behind them.
import { buttonRow } from "./controls.js";

const NONE = "None";
const SKIP = "WAIVE";

const provinceOf = (order) => order.split(" ")[1].slice(0, 3);

// {province: {name, kinds}}, with `kinds` naming what each order would build there.
function centresIn(options) {
  const centres = {};
  for (const { order, path: [action, place] } of options) {
    if (order === SKIP) continue;
    const [, name, coast] = place.match(/^(.*?)(?: \((.*) coast\))?$/);
    const centre = centres[provinceOf(order)] ??= { name, kinds: {} };
    const kind = action === "Build army" ? "Army" : "Fleet";
    centre.kinds[order] = coast ? `${kind} ${coast.toLowerCase()}` : kind;
  }
  return Object.entries(centres).sort(([, a], [, b]) => a.name.localeCompare(b.name));
}

export function buildChooser(fieldset, slots, onChange) {
  const inputs = [...fieldset.querySelectorAll("input")];
  const tally = fieldset.querySelector(".tally");
  const rows = {};
  const builds = () => inputs.map(({ value }) => value).filter((v) => v && v !== SKIP);

  function show() {
    const chosen = builds();
    // With one build, picking another centre moves it there instead.
    const full = inputs.length > 1 && chosen.length === inputs.length;
    for (const [loc, row] of Object.entries(rows)) {
      const order = chosen.find((o) => provinceOf(o) === loc) ?? "";
      row.mark(order);
      for (const button of row.children) button.disabled = full && !order && button.value !== "";
    }
    tally.textContent = `${chosen.length} of ${inputs.length} chosen`;
  }

  function pick(loc, order) {
    const skipped = inputs.filter(({ value }) => value === SKIP).map(() => SKIP);
    const others = inputs.length > 1 || !order
      ? builds().filter((o) => provinceOf(o) !== loc) : [];
    const values = [...others, ...(order ? [order] : []), ...skipped];
    inputs.forEach((input, i) => { input.value = values[i] ?? ""; });
    show();
    onChange();
  }

  for (const [loc, { name, kinds }] of centresIn(slots[0].options)) {
    const line = document.createElement("div");
    line.className = "centre";
    const label = document.createElement("span");
    label.textContent = name;
    rows[loc] = buttonRow(Object.keys(kinds), "", (order) => pick(loc, order),
      (order) => kinds[order] ?? NONE);
    rows[loc].setAttribute("aria-label", name);
    line.append(label, rows[loc]);
    fieldset.append(line);
  }
  show();
}
