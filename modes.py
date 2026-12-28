"""One Los Santos gift set. The Lua script decides the effect; this is the label."""

from dataclasses import dataclass

import gifts

MAX_SECONDS = 120

EFFECTS = {
    "rose": ("Random car beside you", 0),
    "gg": ("Two wanted stars", 0),
    "heart": ("Heal and full armor", 0),
    "doughnut": ("Take every weapon", 0),
    "finger": ("Minigun", 0),
    "galaxy": ("Warp to a landmark", 0),
    "perk": ("Juggernaut boss", 0),
    "bonus": ("Military vehicle beside you", 0),
    "revive": ("Zombie horde", 0),
    "ammo": ("Refill the current gun", 0),
    "killall": ("Cop cruiser and a chase", 0),
    "thief": ("Impotent Rage boss", 0),
    "teleport": ("Drop somewhere random", 0),
    "tax": ("Blow up the ride", 0),
    "emptymag": ("Empty the current gun", 0),
    "flash": ("Thunderstorm", 0),
    "blackout": ("Night blackout", 12),
    "drunk": ("Mountain lion pack", 0),
    "twister": ("Launch upward", 0),
    "fakeout": ("Alien invasion", 0),
    "swap": ("Swap into a random car", 0),
    "butter": ("Drop at the beach", 0),
    "gunswap": ("Random heavy gun", 0),
    "crawlers": ("Attack dogs", 0),
    "skin": ("Invisible", 8),
    "jumpscare": ("Clown in front of you", 0),
    "raygun": ("RPG", 0),
    "yeet": ("Yeet the ride", 0),
    "glass": ("Clear wanted level", 0),
    "comegetme": ("Bodyguard", 0),
    "down": ("Knockdown", 0),
    "ghost": ("Ghost", 8),
    "hordeplus": ("Lost MC ambush", 0),
    "roundjump": ("Five wanted stars", 0),
    "kamikaze": ("Flashbang down the street", 0),
}


@dataclass(frozen=True)
class GiftEffect:
    key: str
    label: str
    effect: str
    seconds: int


@dataclass(frozen=True)
class Mode:
    name: str
    map: str
    mode_id: str
    folder: str
    source: str
    effects: tuple
    max_seconds: int

    def effect_for(self, key):
        for effect in self.effects:
            if effect.key == key:
                return effect
        return None

    def seconds_for(self, key):
        effect = self.effect_for(key)
        return effect.seconds if effect else 0


def los_santos():
    effects = []
    for gift in gifts.GIFTS:
        text, seconds = EFFECTS[gift.key]
        effects.append(GiftEffect(gift.key, gift.label, text, seconds))
    return Mode("Los Santos", "Los Santos", "gta", "", "lua/tiktok.lua", tuple(effects), MAX_SECONDS)


def discover():
    return [los_santos()], []
