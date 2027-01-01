// Order controls shared by units and builds.
export const NO_ORDER = "No order";

// `name` turns a step into its button's text; the empty step is always first.
export function buttonRow(steps, value, onPick, name = (step) => step || NO_ORDER) {
  const row = document.createElement("div");
  row.className = "choice segments";
  row.setAttribute("role", "group");
  const mark = (step) => {
    row.value = step;
    for (const button of row.children) {
      button.setAttribute("aria-pressed", button.value === step);
    }
  };
  for (const step of ["", ...steps]) {
    const button = document.createElement("button");
    button.type = "button";
    button.value = step;
    button.textContent = name(step);
    button.addEventListener("click", () => {
      button.focus({ preventScroll: true }); // Safari doesn't by itself.
      if (step === row.value) return;
      mark(step);
      onPick(step);
    });
    row.append(button);
  }
  row.mark = mark;
  mark(value);
  return row;
}
