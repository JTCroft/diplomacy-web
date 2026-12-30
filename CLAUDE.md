# Development Guidelines

- Only use uv: `uv run ...`, `uv add ...`. Do not invoke python directly.
- Constants go near the top of a file in UPPER_SNAKE_CASE.
- Split separate concerns into separate files; keep code and comments brief.
- Commits use a GitHub noreply email. Do not name contributors.
- Only `engine.py` touches the `diplomacy` package (`board.py` reads its map file).
- The server draws the map and units (`board.py`, `_board.html`); `arrows.js` draws orders.
- Pending orders are secret, including from the host: no page, log line or
  command may show another player's orders before the phase resolves.
