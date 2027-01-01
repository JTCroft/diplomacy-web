// Draws orders on the board. Orders use the engine's notation, e.g.
// "A PAR - BUR", "A MAR S A PAR - BUR", "F ENG C A LON - BRE", "F BRE B".
const SVG = "http://www.w3.org/2000/svg";
const FAILURES = ["bounce", "void", "cut", "no convoy", "disrupted"];
const UNIT_GAP = 25;
const BEND = 0.09; // Keeps opposing arrows apart.

const data = JSON.parse(document.getElementById("board-data").textContent);

function make(tag, attributes) {
  const node = document.createElementNS(SVG, tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  return node;
}

function parse(order) {
  const words = order.split(" ");
  const [kind, from, action] = words;
  const parsed = { kind, from, action, unit: `${kind} ${from}` };
  if (action === "-" || action === "R") parsed.to = words[3];
  if (action === "S" || action === "C") {
    parsed.other = words[4];
    parsed.to = words[6]; // Undefined when supporting a hold.
  }
  return parsed;
}

const lerp = (a, b, t) => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t];
const distance = (a, b) => Math.hypot(b[0] - a[0], b[1] - a[1]);
export const spot = (loc, which = "unit") => data.spots[loc]?.[which];

function control(a, b) {
  const [x, y] = lerp(a, b, 0.5);
  return [x - (b[1] - a[1]) * BEND, y + (b[0] - a[0]) * BEND];
}

// Point at t along the curve that a move from a to b is drawn with.
function along(a, b, t) {
  const c = control(a, b);
  return lerp(lerp(a, c, t), lerp(c, b, t), t);
}

function curve(a, b, endGap) {
  const c = control(a, b);
  const start = lerp(a, c, Math.min(0.45, UNIT_GAP / (distance(a, c) || 1)));
  const end = lerp(b, c, Math.min(0.45, endGap / (distance(b, c) || 1)));
  return { path: `M${start}Q${c} ${end}`, end, from: c };
}

function line(group, className, path) {
  group.append(make("path", { class: `${className} casing`, d: path }));
  group.append(make("path", { class: className, d: path }));
}

function head(group, { end, from }) {
  const angle = (Math.atan2(end[1] - from[1], end[0] - from[0]) * 180) / Math.PI;
  group.append(make("path", {
    class: "head", d: "M11 0-9-10-4 0-9 10z", transform: `translate(${end}) rotate(${angle})`,
  }));
}

function cross(group, [x, y], size = 9) {
  const d = `M${x - size} ${y - size}l${2 * size} ${2 * size}m0 ${-2 * size}l${-2 * size} ${2 * size}`;
  line(group, "cross", d);
}

// Support names a province, but a fleet's arrow goes to one of its coasts.
// Returns {from: coast} for the moves on show, so support can meet the arrow.
function coastsChosen(ordersByPower) {
  const moves = Object.values(ordersByPower).flat().filter(Boolean).map(parse)
    .filter((o) => o.action === "-" && o.to.includes("/"));
  return Object.fromEntries(moves.map((o) => [o.from, o.to]));
}

function drawOrder(order, power, results, coasts) {
  const o = parse(order);
  if (o.action === "S" && coasts[o.other]?.slice(0, 3) === o.to) o.to = coasts[o.other];
  const outcomes = results[o.unit] ?? [];
  const failed = outcomes.some((outcome) => FAILURES.includes(outcome));
  const group = make("g", { class: `order ${data.colours[power]}${failed ? " failed" : ""}` });
  const from = spot(o.from, o.action === "R" ? "dislodged" : "unit");
  if (!from) return null;

  if (o.action === "-" || o.action === "R") {
    const to = spot(o.to);
    if (!to) return null;
    const occupied = document.querySelector(`[data-unit="${o.to.slice(0, 3)}"]`);
    const shape = curve(from, to, occupied ? UNIT_GAP + 10 : 8);
    line(group, order.endsWith("VIA") ? "move convoyed" : "move", shape.path);
    head(group, shape);
    if (failed) cross(group, along(from, to, 0.5));
  } else if (o.action === "S" || o.action === "C") {
    const other = spot(o.other);
    if (!other) return null;
    const target = o.to && spot(o.to) ? along(other, spot(o.to), 0.6) : other;
    const shape = curve(from, target, target === other ? UNIT_GAP : 0);
    line(group, o.action === "S" ? "support" : "convoy", shape.path);
    group.append(make("circle", { class: "joint", cx: shape.end[0], cy: shape.end[1], r: 6 }));
    if (failed) cross(group, along(from, target, 0.5), 7);
  } else if (o.action === "H") {
    group.append(make("circle", { class: "hold", cx: from[0], cy: from[1], r: 26 }));
  } else if (o.action === "B") {
    group.append(make("circle", { class: "build", cx: from[0], cy: from[1], r: 25 }));
    const token = o.kind === "A"
      ? make("rect", { x: from[0] - 17, y: from[1] - 17, width: 34, height: 34, rx: 7 })
      : make("circle", { cx: from[0], cy: from[1], r: 18.5 });
    token.setAttribute("class", "token");
    group.append(token, make("use", {
      href: `#glyph-${o.kind}`, x: from[0] - 13, y: from[1] - 13, width: 26, height: 26,
    }));
  } else if (o.action === "D") {
    const gone = document.querySelector(`.dislodged[data-unit="${o.from.slice(0, 3)}"]`);
    cross(group, gone ? spot(o.from, "dislodged") : from, 16);
  }
  return group;
}

// Let an arrow be tapped in place of its unit. Returns a wider area that also counts.
function makeTappable(group, order) {
  const unit = order.split(" ")[1].slice(0, 3);
  group.classList.add("tappable");
  group.dataset.orderOf = unit;
  const d = group.querySelector("path").getAttribute("d");
  const reach = make("path", { class: "arrow-reach", d });
  reach.dataset.orderOf = unit;
  return reach;
}

// Orders still being prepared are `tappable`.
export function drawOrders(ordersByPower, results = {}, tappable = false) {
  // Rings and lines sit below the units; marks that cover a unit go above.
  const under = document.getElementById("arrows-under");
  const over = document.getElementById("arrows");
  under.replaceChildren();
  over.replaceChildren();
  const coasts = coastsChosen(ordersByPower);
  const reaches = [];
  for (const [power, orders] of Object.entries(ordersByPower)) {
    for (const order of orders) {
      if (!order || order === "WAIVE") continue;
      const group = drawOrder(order, power, results, coasts);
      if (!group) continue;
      (/ [DB]$/.test(order) ? over : under).append(group);
      if (tappable && / [-RSC] /.test(order)) reaches.push(makeTappable(group, order));
    }
  }
  under.prepend(...reaches); // Below every line, so the line itself is what counts.
}

drawOrders(data.orders, data.results);
