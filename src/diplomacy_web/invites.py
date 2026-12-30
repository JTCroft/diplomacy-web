"""The short code in the joining link, and a limit on guessing it."""

import secrets
import time
from collections import deque

# Consonants only: no accidental words, and no I or O to misread.
LETTERS = "BCDFGHJKLMNPQRSTVWXYZ"
CODE_LENGTH = 4
MAX_WRONG_CODES = 10
WINDOW_SECONDS = 10 * 60


def new_code():
    return "".join(secrets.choice(LETTERS) for _ in range(CODE_LENGTH))


class Guesses:
    """Counts recent wrong codes from everyone together.

    Kept in memory, which is enough as the site runs in one process.
    """

    def __init__(self):
        self._wrong = deque()

    def blocked(self):
        while self._wrong and self._wrong[0] <= time.monotonic() - WINDOW_SECONDS:
            self._wrong.popleft()
        return len(self._wrong) >= MAX_WRONG_CODES

    def add_wrong(self):
        self._wrong.append(time.monotonic())
