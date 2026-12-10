"""Script tokenization and text normalization."""

import re
from unicodedata import category, normalize


def normalized_words(text: str) -> list[str]:
    text = normalize("NFKD", text).translate(str.maketrans({"ى": "ي", "ـ": "", "ء": ""}))
    return "".join(
        char if char.isalnum() else "" if category(char).startswith("M") else " "
        for char in text.casefold()
    ).split()


def spoken_text(text: str) -> str:
    """Remove inline stage directions, including directions on their own lines."""
    return re.sub(r"\[[^\]]*\]", " ", text)


def script_words(text: str) -> list[str]:
    return [word for word in spoken_text(text).split() if any(char.isalnum() for char in word)]


def plain_text(text: str) -> str:
    return "".join(char for char in normalize("NFC", text) if category(char) != "Mn")
