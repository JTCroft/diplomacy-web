// Keeps the menus as they were left from page to page, in this browser tab.
const KEY = "menus";
const SCROLLERS = ["#menu .panel-body", "#menu .turns"];
const scrollers = SCROLLERS.map((selector) => document.querySelector(selector));

// {open: {panel id: whether it was}, scrolls}, or undefined where nothing is kept.
const recall = () => JSON.parse(sessionStorage.getItem(KEY)) ?? undefined;

export const wasOpen = (panel) => recall()?.open[panel.id] ?? false;

export function restoreScrolls() {
  recall()?.scrolls.forEach((top, i) => { scrollers[i].scrollTop = top; });
}

// Results that opened by themselves only count when going on to another past turn.
// One unit's card never does.
export function keepMenus(panels, isOpen, wide) {
  let toTurn = false;
  document.addEventListener("click", ({ target }) => {
    toTurn = target.closest("a")?.pathname.includes("/turns/") ?? false;
  });
  window.addEventListener("pagehide", () => {
    if (!wide.matches) return;
    const open = { ...recall()?.open };
    for (const panel of panels) {
      if (panel.dataset.open === "wide" && !toTurn) continue;
      open[panel.id] = isOpen(panel) && !panel.matches(".single");
    }
    const scrolls = scrollers.map(({ scrollTop }) => scrollTop);
    sessionStorage.setItem(KEY, JSON.stringify({ open, scrolls }));
  });
}
