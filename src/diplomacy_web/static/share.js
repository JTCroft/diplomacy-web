// Shares the invite link with the phone's own menu, or copies it on a computer.
const COPIED_MS = 2000;

const button = document.getElementById("share");
const words = button.querySelector("span");
const { href } = document.querySelector(".invite a");
const touch = matchMedia("(pointer: coarse)").matches;
const share = touch && navigator.share;

async function send() {
  if (share) {
    // Closing the menu without choosing anything counts as an error.
    await navigator.share({ title: "Diplomacy", text: button.dataset.text, url: href }).catch(() => {});
    return;
  }
  await navigator.clipboard.writeText(href);
  words.textContent = "Link copied";
  setTimeout(() => { words.textContent = "Copy link"; }, COPIED_MS);
}

// Browsers only allow either over https, or on the computer running the site.
if (share || navigator.clipboard) {
  words.textContent = share ? "Share link" : "Copy link";
  button.hidden = false;
  button.addEventListener("click", send);
}
