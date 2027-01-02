// Recolours the map behind the page to match the number of players picked.
const colours = JSON.parse(document.getElementById("setup-colours").textContent);
const picker = document.querySelector('[name="setup"]');
const pieces = [...document.querySelectorAll(".backdrop :is([data-power], [data-owner])")]
  .map((piece) => [piece, (piece.dataset.power ?? piece.dataset.owner).toUpperCase()]);
let shown = picker.dataset.shown;

function recolour() {
  for (const [piece, power] of pieces) {
    piece.classList.remove(...colours[shown][power].split(" "));
    piece.classList.add(...colours[picker.value][power].split(" "));
  }
  shown = picker.value;
}

picker.addEventListener("change", recolour);
recolour(); // The browser may have put back an earlier choice.
