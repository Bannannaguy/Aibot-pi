import unittest

from Code.knox import mood


class MoodSentimentTests(unittest.TestCase):
    def test_positive_messages_raise_mood(self):
        cases = {
            "I am happy": 1,
            "That was wonderful": 2,
            "I really like you": 1,
            "You did a fantastic job": 2,
            "Thank you": 1,
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertGreaterEqual(
                    mood.heuristic_mood_delta(text),
                    expected,
                )

    def test_negative_messages_lower_mood(self):
        cases = {
            "Shut up": -2,
            "You are stupid": -2,
            "That was awful": -1,
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertLessEqual(
                    mood.heuristic_mood_delta(text),
                    expected,
                )

    def test_negated_praise_is_not_positive(self):
        for text in ("That is not good", "This isn't great", "I don't like that"):
            with self.subTest(text=text):
                self.assertEqual(mood.heuristic_mood_delta(text), 0)


if __name__ == "__main__":
    unittest.main()
