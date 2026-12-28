"""Saved TikTok username. The listener joins that live as a guest."""

import os

HERE = os.path.dirname(os.path.abspath(__file__))
USER_FILE = os.path.join(HERE, "tiktok_user.txt")


def _lines(path):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return [line.strip() for line in handle]
    except OSError:
        return []


def clean_username(text):
    """TikTok handle with the @ and any profile link removed."""
    text = (text or "").strip()
    if "tiktok.com/" in text.lower():
        path = text.split("?")[0]
        if "@" in path:
            text = path.split("@", 1)[1].split("/")[0]
        else:
            text = path.rstrip("/").split("/")[-1]
    text = text.strip().lstrip("@").strip()
    if text:
        text = text.split()[0].lstrip("@")
    return text


def username(path=USER_FILE):
    for line in _lines(path):
        line = clean_username(line)
        if line and not line.startswith("#"):
            return line
    return ""


def save_username(text, path=USER_FILE):
    """Remember the handle. Returns the cleaned name."""
    name = clean_username(text)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        if name:
            handle.write(name + "\n")
    return name
