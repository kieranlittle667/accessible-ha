import unittest
from unittest.mock import Mock

from accessible_ha.homeassistant.live_controller import LiveEntityController
from accessible_ha.models import Entity

SHUFFLE, SOUND_MODE, REPEAT = 32768, 65536, 262144


def _player(**attributes) -> Entity:
    base = {"supported_features": SHUFFLE | SOUND_MODE | REPEAT, "sound_mode_list": ["movie", "music"],
            "sound_mode": "movie", "repeat": "all", "shuffle": False}
    base.update(attributes)
    return Entity("media_player.lounge", "Lounge", "playing", attributes=base)


def _sent(entity, action, value=None):
    client = Mock()
    LiveEntityController(client).perform_action(entity, action, value)
    return client.call_service.call_args.args


class MediaExtrasTests(unittest.TestCase):
    def test_shuffle_toggles_by_current_state(self) -> None:
        self.assertIn("Turn shuffle on", _player().available_actions())
        self.assertIn("Turn shuffle off", _player(shuffle=True).available_actions())
        self.assertEqual(_sent(_player(), "Turn shuffle on")[3], {"shuffle": True})
        self.assertEqual(_sent(_player(shuffle=True), "Turn shuffle off")[3], {"shuffle": False})

    def test_repeat_and_sound_mode_are_choices(self) -> None:
        player = _player()
        self.assertEqual(player.control_for_action("Set repeat").value, "all")
        self.assertEqual(player.control_for_action("Set sound mode").choices, ("movie", "music"))
        self.assertEqual(_sent(player, "Set repeat", "one")[:4], ("media_player", "repeat_set", "media_player.lounge", {"repeat": "one"}))
        self.assertEqual(_sent(player, "Set sound mode", "music")[3], {"sound_mode": "music"})

    def test_nothing_offered_without_the_features(self) -> None:
        plain = Entity("media_player.x", "X", "playing", attributes={"supported_features": 1})
        actions = plain.available_actions()
        self.assertFalse(any(a.startswith("Turn shuffle") or a in {"Set repeat", "Set sound mode"} for a in actions))

    def test_local_state_updates_for_demo(self) -> None:
        player = _player()
        player.set_adjustable_value("Set repeat", "off")
        player.set_adjustable_value("Set sound mode", "music")
        self.assertEqual((player.attributes["repeat"], player.attributes["sound_mode"]), ("off", "music"))


if __name__ == "__main__":
    unittest.main()
