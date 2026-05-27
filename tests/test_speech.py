import unittest
from unittest.mock import patch

from accessible_ha.accessibility.speech import ScreenReaderOutput


class SpeechTests(unittest.TestCase):
    @patch("accessible_ha.accessibility.speech.platform.system", return_value="Darwin")
    def test_non_windows_output_falls_back_without_failure(self, _system) -> None:
        speech = ScreenReaderOutput()
        self.assertFalse(speech.speak("Done"))


if __name__ == "__main__":
    unittest.main()
