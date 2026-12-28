"""Gift catalog. The code is what travels to the game; each mode script decides the effect.

Codes must match the gift table in lua/tiktok.lua (1..35).
"""

from collections import namedtuple

Gift = namedtuple("Gift", "code key label tiktok_names")

GIFTS = (
    Gift(1, "rose", "Rose", ("rose",)),
    Gift(2, "gg", "GG", ("gg",)),
    Gift(3, "heart", "Heart Me", ("heart me", "heartme")),
    Gift(4, "doughnut", "Doughnut", ("doughnut", "donut")),
    Gift(5, "finger", "Finger Heart", ("finger heart", "fingerheart")),
    Gift(6, "galaxy", "Galaxy", ("galaxy",)),
    Gift(7, "perk", "Heart Puff", ("heart puff",)),
    Gift(8, "bonus", "You're awesome", ("you're awesome", "you\u2019re awesome")),
    Gift(9, "revive", "Rosa", ("rosa",)),
    Gift(10, "ammo", "Ice Cream Cone", ("ice cream cone",)),
    Gift(11, "killall", "GOAT", ("goat",)),
    Gift(12, "thief", "Wink wink", ("wink wink",)),
    Gift(13, "teleport", "TikTok", ("tiktok",)),
    Gift(14, "tax", "Cake Slice", ("cake slice",)),
    Gift(15, "emptymag", "Pop", ("pop",)),
    Gift(16, "flash", "Lightning Bolt", ("lightning bolt",)),
    Gift(17, "blackout", "Chili", ("chili",)),
    Gift(18, "drunk", "Freestyle", ("freestyle",)),
    Gift(19, "twister", "Bubble Gum", ("bubble gum", "bubblegum")),
    Gift(20, "fakeout", "Mantap", ("mantap",)),
    Gift(21, "swap", "Mate Melody", ("mate melody",)),
    Gift(22, "butter", "Dolphin", ("dolphin",)),
    Gift(23, "gunswap", "Press Start", ("press start",)),
    Gift(24, "crawlers", "Mirwas Beat", ("mirwas beat",)),
    Gift(25, "skin", "Welcome Dallah", ("welcome dallah",)),
    Gift(26, "jumpscare", "Perfume", ("perfume",)),
    Gift(27, "raygun", "Confetti", ("confetti",)),
    Gift(28, "yeet", "Cap", ("cap",)),
    Gift(29, "glass", "Paper Crane", ("paper crane",)),
    Gift(30, "comegetme", "Hand Heart", ("hand heart",)),
    Gift(31, "down", "Boxing Gloves", ("boxing gloves",)),
    Gift(32, "ghost", "Masquerade", ("masquerade",)),
    Gift(33, "hordeplus", "Caterpillar Chaos", ("caterpillar chaos",)),
    Gift(34, "roundjump", "Little Crown", ("little crown",)),
    Gift(35, "kamikaze", "Sunglasses", ("sunglasses",)),
)

BY_KEY = {gift.key: gift for gift in GIFTS}
BY_CODE = {gift.code: gift for gift in GIFTS}
_BY_NAME = {name: gift for gift in GIFTS for name in gift.tiktok_names}


def from_tiktok(name):
    """Map a TikTok gift name to a Gift, or None if it is not one we use."""
    return _BY_NAME.get((name or "").strip().lower())
