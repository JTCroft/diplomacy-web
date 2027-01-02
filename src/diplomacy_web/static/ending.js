// The ending screen, shown once by itself.
const SEEN = "ended"; // Where the last game whose ending was dismissed is kept.

const screen = document.getElementById("ending");
if (localStorage.getItem(SEEN) !== screen.dataset.game) screen.showPopover();
screen.addEventListener("toggle", ({ newState }) => {
  if (newState === "closed") localStorage.setItem(SEEN, screen.dataset.game);
});

// A game that ended on its first turn has nothing to graph.
if (document.getElementById("graph")) import("./graph.js");
