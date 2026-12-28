import os
import sys
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

import app
import dispatcher as dispatch
import gifts
import modes
import tg_channel
import tg_loader


class ChannelTests(unittest.TestCase):
    def test_encode_round_trip(self):
        value = tg_channel.encode(3, 12)
        self.assertEqual(tg_channel.decode(value), (3, 12))
        self.assertGreaterEqual(value, tg_channel.MARKER)

    def test_parse_ack(self):
        ack = tg_channel.parse_ack("TG1 gta 4 1073741836 9")
        self.assertEqual(ack.mode, "gta")
        self.assertEqual(ack.count, 4)
        self.assertEqual(ack.beat, 9)
        self.assertIsNone(tg_channel.parse_ack("TZ1 gta 4 1 9"))
        self.assertIsNone(tg_channel.parse_ack(""))


class LoaderTests(unittest.TestCase):
    def test_load_keeps_only_velora_for_gta(self):
        current = (
            "[CUSA00419]\n"
            "/data/GoldHEN/plugins/Velora.sprx\n"
            "/data/GoldHEN/plugins/Seren.prx\n"
            "[CUSA57548]\n"
            "/data/GoldHEN/plugins/JIGGY_4_5.sprx\n"
        )
        text = tg_loader.rewrite_ini(current, "CUSA00419", [tg_loader.VELORA_REMOTE])
        self.assertEqual(tg_loader._section_plugins(text, "CUSA00419"), [tg_loader.VELORA_REMOTE])
        self.assertEqual(tg_loader._section_plugins(text, "CUSA57548"),
                         ["/data/GoldHEN/plugins/JIGGY_4_5.sprx"])
        self.assertNotIn("Seren.prx", text)

    def test_patch_adds_one_hook(self):
        source = "function onFrame()\nend\nfunction onShutdown() end\n"
        once = tg_loader.patch_stats(source)
        twice = tg_loader.patch_stats(once)
        self.assertEqual(once.count(tg_loader.HOOK_MARK), 1)
        self.assertEqual(twice.count(tg_loader.HOOK_MARK), 1)
        self.assertIn("function TikTokGift", twice)
        self.assertIn("dofile", twice)
        self.assertTrue(twice.startswith("function onFrame()"))

    def test_patch_keeps_spunky_poll(self):
        path = os.path.join(tg_loader.PORTKIRA, "plugins", "gtav", "Velora", "lua", "stats.lua")
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            source = handle.read()
        patched = tg_loader.patch_stats(source)
        self.assertIn("spunky.cmd", patched)
        self.assertIn(tg_loader.HOOK_MARK, patched)
        self.assertEqual(patched.count(tg_loader.HOOK_MARK), 1)
        self.assertIn("function TikTokGift", patched)

    def test_seasonal_gifts_match_the_other_tool(self):
        self.assertEqual(gifts.from_tiktok("Rosa").key, "revive")
        self.assertEqual(gifts.from_tiktok("Perfume").key, "jumpscare")
        self.assertEqual(gifts.from_tiktok("Confetti").key, "raygun")
        self.assertIsNone(gifts.from_tiktok("Snowy Heart"))
        self.assertIsNone(gifts.from_tiktok("Candy Cane"))
        self.assertIsNone(gifts.from_tiktok("Snowman"))

    def test_enemy_and_spawn_gifts(self):
        mode = modes.los_santos()
        expected = {
            "bonus": "Military vehicle beside you",
            "perk": "Juggernaut boss",
            "revive": "Zombie horde",
            "drunk": "Mountain lion pack",
            "fakeout": "Alien invasion",
            "thief": "Impotent Rage boss",
        }
        for key, text in expected.items():
            self.assertEqual(mode.effect_for(key).effect, text)
            self.assertEqual(mode.seconds_for(key), 0)
        with open(tg_loader.SCRIPT, "r", encoding="utf-8") as handle:
            script = handle.read()
        for gone in ("GiveMoney", "godUntil", "fakeUntil", "NETWORK_RESURRECT_LOCAL_PLAYER", "NETWORK_SPENT_CASH_DROP"):
            self.assertNotIn(gone, script)

    def test_every_gift_has_an_effect(self):
        mode = modes.los_santos()
        self.assertEqual(mode.mode_id, "gta")
        self.assertEqual(len(mode.effects), len(gifts.GIFTS))
        for gift in gifts.GIFTS:
            self.assertIsNotNone(mode.effect_for(gift.key))
            self.assertTrue(mode.effect_for(gift.key).effect)


class AppTests(unittest.TestCase):
    def test_no_tiktok_login(self):
        import tiktok_login
        self.assertFalse(hasattr(app.App, "find_login"))
        self.assertFalse(hasattr(tiktok_login, "refresh_from_studio"))
        self.assertFalse(hasattr(tiktok_login, "session"))

    def test_load_is_allowed_while_live(self):
        self.assertIsNone(app.load_guard(dispatch.READY))
        self.assertIsNone(app.load_guard(dispatch.NO_GAME))

    def test_match_sentences(self):
        known = {"gta": modes.los_santos()}
        snap = {"state": dispatch.NO_GAME, "attach_error": "", "seen_mode": None, "mode_name": None}
        self.assertIn("Velora", app.match_text(snap, known)[0])
        snap["state"] = dispatch.LOBBY
        snap["mode_name"] = "Los Santos"
        self.assertIn("Close GTA", app.match_text(snap, known)[0])
        snap["state"] = dispatch.READY
        snap["mode_name"] = "Los Santos"
        self.assertEqual(app.match_text(snap, known), ("Los Santos is live - gifts land.", "good"))


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


class FakeGame:
    def __init__(self, clock):
        self.clock = clock
        self.running = True
        self.value = 0
        self.count = 0
        self.beat = 1
        self.live = False

    def find_pid(self):
        return 7 if self.running else None

    def factory(self, pid):
        return self

    def close(self):
        pass

    def alive(self):
        return self.running

    def current(self):
        return self.value

    def send_value(self, value):
        self.value = value
        self.count += 1
        self.beat += 1
        return True

    def ack(self):
        if not self.live:
            return None
        self.beat += 1
        return tg_channel.Ack("gta", self.count, self.value, self.beat)

    def reset(self):
        self.value = 0
        return True


class DispatcherTests(unittest.TestCase):
    def test_gift_lands_when_gta_acks(self):
        clock = FakeClock()
        game = FakeGame(clock)
        dispatcher = dispatch.Dispatcher(game.factory, game.find_pid, clock)
        dispatcher.set_mode(modes.los_santos())
        game.live = True
        for _ in range(8):
            dispatcher.tick()
            clock.advance(dispatch.TICK_SECONDS)
        self.assertEqual(dispatcher.state, dispatch.READY)
        dispatcher.enqueue("rose")
        for _ in range(8):
            dispatcher.tick()
            clock.advance(dispatch.TICK_SECONDS)
        self.assertEqual(dispatcher.snapshot()["delivered"], 1)
        self.assertEqual(tg_channel.decode(game.value)[1], gifts.BY_KEY["rose"].code)

    def _live(self):
        clock = FakeClock()
        game = FakeGame(clock)
        dispatcher = dispatch.Dispatcher(game.factory, game.find_pid, clock)
        dispatcher.set_mode(modes.los_santos())
        game.live = True
        for _ in range(8):
            dispatcher.tick()
            clock.advance(dispatch.TICK_SECONDS)
        self.assertEqual(dispatcher.state, dispatch.READY)
        return clock, game, dispatcher

    def test_waiting_gifts_never_expire(self):
        clock = FakeClock()
        game = FakeGame(clock)
        game.running = False
        dispatcher = dispatch.Dispatcher(game.factory, game.find_pid, clock)
        dispatcher.enqueue("rose")
        dispatcher.tick()
        clock.advance(3600)
        dispatcher.tick()
        self.assertEqual(dispatcher.snapshot()["queued"], 1)

    def test_live_gifts_never_expire(self):
        clock, game, dispatcher = self._live()
        dispatcher.enqueue("rose")
        dispatcher.tick()
        game.value = 0
        dispatcher.enqueue("gg")
        clock.advance(3600)
        dispatcher.tick()
        snap = dispatcher.snapshot()
        self.assertEqual(snap["queued"], 1)
        self.assertIsNotNone(snap["pending"])

