// Suggests orders for a player's other units that go with one just given.
// Works only from the legal orders of each slot, in the engine's notation.

const province = (loc) => loc.slice(0, 3);
const unitId = (kind, loc) => `${kind} ${province(loc)}`;

// What a unit does itself: where it ends up trying to be. Null `to` is staying put.
function action(order) {
  const words = order.split(" ");
  if (!["H", "-", "S", "C"].includes(words[2])) return null;
  return { unit: unitId(words[0], words[1]), to: words[2] === "-" ? province(words[3]) : null };
}

// What an order does for another unit, if anything.
function backing(order) {
  const words = order.split(" ");
  if (words[2] !== "S" && words[2] !== "C") return null;
  return { type: words[2], unit: unitId(words[3], words[4]), to: words[6] ? province(words[6]) : null };
}

const same = (a, b) => a && b && a.unit === b.unit && a.to === b.to;
const place = (slot) => slot.label.replace(/^\w+ /, "");

function describe(path) {
  const [verb, ...rest] = path;
  const text = [verb, ...rest].join(/^Move/.test(verb) ? " to " : " ");
  return text[0].toLowerCase() + text.slice(1);
}

// Your units that could support or convoy `goal`.
function backers(type, goal, own, slots, orders) {
  return slots.filter((slot) => slot !== own).flatMap((slot) => {
    const found = slot.options.find(({ order }) => {
      const given = backing(order);
      return given?.type === type && same(given, goal);
    });
    if (!found) return [];
    const current = orders[slot.key];
    const state = current === found.order ? "on" : current ? "busy" : "free";
    return [{ slot, order: found.order, text: place(slot), state, current }];
  });
}

// The order your supported or convoyed unit needs, if the unit is yours.
function backed(help, slots, orders) {
  const slot = slots.find((s) => action(s.options[0].order)?.unit === help.unit);
  if (!slot) return null;
  const current = orders[slot.key];
  const fits = (order) => (help.type === "C" ? order.endsWith(" VIA") : true);
  if (current) {
    const matches = same(action(current), help) && fits(current);
    return { slot, current, matches, items: [] };
  }
  const items = slot.options
    .filter(({ order }) => fits(order) && same(action(order), help)
      && (help.to || order.endsWith(" H")))
    .map(({ order, path }) => ({ slot, order, text: `${place(slot)}: ${describe(path)}`, state: "free" }));
  return { slot, items };
}

// Returns {groups: [{label, items}], warning} for one slot.
// Each item is {slot, order, text, state: free | on | busy, current}.
export function suggest(own, slots, orders) {
  const order = orders[own.key];
  const doing = order && action(order);
  if (!doing) return { groups: [] };
  const help = backing(order);
  const groups = [];
  let warning = "";
  if (help) {
    const other = backed(help, slots, orders);
    if (other?.current && !other.matches) {
      const { path } = other.slot.options.find((o) => o.order === other.current);
      warning = `Doesn't match ${other.slot.label}, which has the order: ${describe(path)}.`;
    }
    if (other) groups.push({ label: "Give the matching order", items: other.items });
    if (help.type === "C") {
      groups.push({ label: "Also convoy with", items: backers("C", help, own, slots, orders) });
    }
  } else {
    if (order.endsWith(" VIA")) {
      groups.push({ label: "Convoy with", items: backers("C", doing, own, slots, orders) });
    }
    groups.push({ label: "Support from", items: backers("S", doing, own, slots, orders) });
  }
  return { groups: groups.filter((group) => group.items.length), warning };
}
