// Opens and closes the "Who plays what" list by growing and shrinking it, at the
// number of players picked.
const GROW_MS = 250;
const details = document.querySelector(".setups");
const list = details.querySelector("dl");
const picker = document.querySelector('[name="setup"]');
const still = matchMedia("(prefers-reduced-motion: reduce)");
let running = null;
let opening = details.open;

function showPicked(behavior) {
  const heading = list.querySelector(`[data-setup="${picker.value}"]`);
  const top = heading.offsetTop - list.firstElementChild.offsetTop;
  list.scrollTo({ top, behavior: still.matches ? "instant" : behavior });
}

details.querySelector("summary").addEventListener("click", (event) => {
  event.preventDefault();
  opening = running ? !opening : !details.open;
  details.open = true;
  if (running) return running.reverse();
  if (opening) showPicked("instant");
  if (still.matches) return void (details.open = opening);
  const full = getComputedStyle(list);
  const sizes = [{ height: "0", paddingTop: "0" }, { height: full.height, paddingTop: full.paddingTop }];
  running = list.animate(opening ? sizes : sizes.reverse(), { duration: GROW_MS, easing: "ease-in-out", fill: "both" });
  details.classList.add("moving");
  running.finished.then(() => {
    details.open = opening;
    details.classList.remove("moving");
    running.cancel();
    running = null;
  });
});

picker.addEventListener("change", () => details.open && showPicked("smooth"));
