// A graph of each player's supply centres, units or territory through the game.
const SVG = "http://www.w3.org/2000/svg";
const HEIGHT = 230;
const PAD = { top: 12, bottom: 24, left: 26, right: 74 };
const TIED_GAP = 2.5; // Keeps lines with the same value side by side.
const LABEL_GAP = 15;
const NAME_LENGTH = 8; // As many letters as fit beside the graph.
const YEAR_WIDTH = 38;
const GRID_LINES = 5;
const STEPS = [1, 2, 5, 10, 20];

const graph = document.getElementById("graph");
const { when, series, target } = JSON.parse(document.getElementById("history").textContent);
const tip = graph.querySelector(".tip");
const choices = [...document.querySelectorAll("#measures button")];
let measure = choices[0].value;
let at = null; // The point being read.

function make(tag, attributes, text) {
  const node = document.createElementNS(SVG, tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  if (text !== undefined) node.textContent = text;
  return node;
}

// Where each line runs: lines sharing a value are spread out, and one ends when its player does.
function layout(width) {
  const values = series.map((line) => line[measure]);
  const most = Math.max(...values.flat());
  const goal = measure === "centres" && most >= target * 0.6 ? target : null;
  const top = Math.max(most, goal ?? 0, 1);
  const x = (i) => PAD.left + (i * (width - PAD.left - PAD.right)) / (when.length - 1);
  const y = (value) => HEIGHT - PAD.bottom - (value * (HEIGHT - PAD.top - PAD.bottom)) / top;
  const lines = series.map((line, s) => {
    const gone = line.gone ?? when.length - 1;
    return values[s].slice(0, gone + 1).map((value, i) => {
      const tied = series.flatMap((_, o) => (values[o][i] === value
        && i <= (series[o].gone ?? when.length) ? [o] : []));
      return [x(i), y(value) - (tied.indexOf(s) - (tied.length - 1) / 2) * TIED_GAP];
    });
  });
  return { x, y, top, goal, lines };
}

function drawAxes(svg, { x, y, top, goal }, width) {
  const right = width - PAD.right;
  const step = STEPS.find((size) => top / size <= GRID_LINES) ?? STEPS.at(-1);
  for (let value = 0; value <= top; value += step) {
    svg.append(make("line", { class: "grid", x1: PAD.left, x2: right, y1: y(value), y2: y(value) }),
      make("text", { x: PAD.left - 7, y: y(value) + 4, "text-anchor": "end" }, value));
  }
  if (goal) {
    svg.append(make("line", { class: "goal", x1: PAD.left, x2: right, y1: y(goal), y2: y(goal) }),
      make("text", { x: PAD.left + 4, y: y(goal) + 14 }, `${goal} to win`));
  }
  const years = when.flatMap((label, i) => (label.startsWith("Spring") ? [[i, label.slice(-4)]] : []));
  const every = Math.ceil((years.length * YEAR_WIDTH) / (right - PAD.left));
  years.filter((_, i) => i % every === 0).forEach(([i, year]) =>
    svg.append(make("text", { x: x(i), y: HEIGHT - 6, "text-anchor": "middle" }, year)));
}

const shorten = (name) =>
  (name.length > NAME_LENGTH ? `${name.slice(0, NAME_LENGTH - 1)}\u2026` : name);

// Names beside where the lines end, moved apart where they'd overlap.
function drawNames(svg, { lines }) {
  const ends = lines.flatMap((points, s) =>
    (series[s].gone ? [] : [{ s, end: points.at(-1), y: points.at(-1)[1] }]))
    .sort((a, b) => a.y - b.y);
  ends.forEach((name, i) => { if (i) name.y = Math.max(name.y, ends[i - 1].y + LABEL_GAP); });
  const last = ends.at(-1);
  if (last) last.y = Math.min(last.y, HEIGHT - PAD.bottom);
  for (let i = ends.length - 2; i >= 0; i--) {
    ends[i].y = Math.min(ends[i].y, ends[i + 1].y - LABEL_GAP);
  }
  for (const { s, end: [x, y], y: beside } of ends) {
    svg.append(make("path", { class: `lead ${series[s].colour}`, d: `M${x + 4} ${y}L${x + 11} ${beside}` }),
      make("text", { class: "name", x: x + 15, y: beside + 4 }, shorten(series[s].short)));
  }
}

function draw() {
  const width = graph.clientWidth;
  if (!width) return;
  const plan = layout(width);
  const svg = make("svg", { width, height: HEIGHT, "aria-hidden": true });
  drawAxes(svg, plan, width);
  if (at !== null) {
    svg.append(make("line", { class: "cursor", x1: plan.x(at), x2: plan.x(at), y1: PAD.top, y2: HEIGHT - PAD.bottom }));
  }
  plan.lines.forEach((points, s) => {
    svg.append(make("polyline", { class: `line ${series[s].colour}`, points: points.join(" ") }));
    const marked = points[at ?? points.length - 1];
    if (marked) {
      svg.append(make("circle", { class: `dot ${series[s].colour}`, cx: marked[0], cy: marked[1], r: 4 }));
    }
  });
  drawNames(svg, plan);
  graph.querySelector("svg")?.remove();
  graph.prepend(svg);
  describe(plan, width);
}

// Everyone's numbers at the point being read, most first.
function describe({ x }, width) {
  tip.hidden = at === null;
  if (tip.hidden) return;
  const title = document.createElement("strong");
  title.textContent = when[at];
  const rows = series.filter(({ gone }) => at <= (gone ?? at))
    .sort((a, b) => b[measure][at] - a[measure][at])
    .map((line) => {
      const row = document.createElement("span");
      row.className = `power ${line.colour}`;
      const value = document.createElement("b");
      value.textContent = line[measure][at];
      row.append(line.short, value);
      return row;
    });
  tip.replaceChildren(title, ...rows);
  const after = x(at) + 12;
  tip.style.left = `${after + tip.offsetWidth > width ? x(at) - 12 - tip.offsetWidth : after}px`;
}

function read(index) {
  at = index === null ? null : Math.max(0, Math.min(when.length - 1, index));
  draw();
}

function readAt({ clientX }) {
  const { left, width } = graph.getBoundingClientRect();
  read(Math.round(((clientX - left - PAD.left) / (width - PAD.left - PAD.right)) * (when.length - 1)));
}

graph.addEventListener("pointermove", readAt);
graph.addEventListener("pointerdown", readAt);
graph.addEventListener("pointerleave", ({ pointerType }) => {
  if (pointerType === "mouse") read(null); // A finger's stays to be read.
});
graph.addEventListener("keydown", (event) => {
  const way = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
  if (!way) return;
  event.preventDefault();
  read((at ?? (way > 0 ? -1 : when.length)) + way);
});
graph.addEventListener("blur", () => read(null));
for (const button of choices) {
  button.addEventListener("click", () => {
    measure = button.value;
    choices.forEach((b) => b.setAttribute("aria-pressed", b === button));
    draw();
  });
}
new ResizeObserver(draw).observe(graph);
