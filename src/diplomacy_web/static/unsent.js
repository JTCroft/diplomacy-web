// Keeps orders that aren't saved yet in this browser, to put back on the next visit.
const KEYS = { game: "unsent", practice: "unsent-practice" };
const NONE = "[]";
const OLD_MS = 60 * 60 * 1000; // After this long away, ask before carrying on.

const key = () => KEYS[location.pathname.startsWith("/practice") ? "practice" : "game"];
const form = () => document.getElementById("orders");
const inputs = () => [...form().querySelectorAll('[name^="order-"]')];
const tidy = (entries) => JSON.stringify(entries.filter(([, order]) => order).sort());
const given = () => tidy(inputs().map(({ name, value }) => [name.slice(6), value]));
const saved = () => tidy(Object.entries(JSON.parse(form().dataset.saved)));

function forget() {
  localStorage.removeItem(key());
}

// The copy kept, if it was made from the same turn and the same saved orders.
function recall() {
  const copy = JSON.parse(localStorage.getItem(key()));
  const fits = copy?.turn === form().dataset.turn && copy.saved === saved();
  if (copy && !fits) forget();
  return fits ? copy : null;
}

function keep(orders) {
  localStorage.setItem(key(), JSON.stringify(
    { turn: form().dataset.turn, saved: saved(), orders, at: Date.now() }));
  sessionStorage.setItem(key(), "here");
}

// Put back any orders kept, before they are drawn. Returns whether there were some.
export function restoreUnsent() {
  const copy = recall();
  if (!copy) return false;
  const orders = Object.fromEntries(JSON.parse(copy.orders));
  inputs().forEach((input) => { input.value = orders[input.name.slice(6)] ?? ""; });
  const old = !sessionStorage.getItem(key()) || Date.now() - copy.at > OLD_MS;
  document.getElementById("resume").hidden = !old;
  if (old) document.getElementById("welcome")?.remove();
  return true;
}

// Keep the orders as they are now, unless they are the ones already saved.
export function keepUnsent() {
  const orders = given();
  const same = orders === saved();
  const button = document.getElementById("save-draft"); // Not there once submitted.
  if (button) {
    button.disabled = same;
    button.textContent = same && orders !== NONE ? "Draft saved" : "Save draft";
  }
  if (same) forget();
  if (!same && recall()?.orders === orders) return;
  if (!same) keep(orders);
  document.getElementById("resume").hidden = true;
}

// `resume()` shows the orders, and `discard()` reloads the saved ones.
export function offerUnsent({ resume, discard }) {
  const note = document.getElementById("resume");
  note.querySelector("[data-resume]").addEventListener("click", () => {
    keep(given());
    note.hidden = true;
    resume();
  });
  note.querySelector("[data-discard]").addEventListener("click", () => {
    forget();
    discard();
  });
}

export function forgetOnSignOut() {
  document.querySelector("[data-sign-out]")?.addEventListener("submit", forget);
}
