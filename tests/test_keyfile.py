import os
import tempfile
import unittest

from websearch_mcp.keyfile import load_keys


def keyfile(text):
    f = tempfile.NamedTemporaryFile("w", suffix=".env", delete=False)
    f.write(text)
    f.close()
    return f.name


class KeyFileTests(unittest.TestCase):
    def tearDown(self):
        for p in getattr(self, "paths", []):
            os.unlink(p)

    def load(self, text, env=None):
        path = keyfile(text)
        self.paths = [path]
        return load_keys({"WEBSEARCH_KEYS_FILE": path, **(env or {})})

    def test_fills_missing_keys(self):
        got = self.load("BRAVE_API_KEY=abc\nTAVILY_API_KEY='t1'\n# c\n\nbad line\n")
        self.assertEqual((got["BRAVE_API_KEY"], got["TAVILY_API_KEY"]), ("abc", "t1"))

    def test_environment_wins_over_file(self):
        self.assertEqual(self.load("BRAVE_API_KEY=file\n", {"BRAVE_API_KEY": "env"})["BRAVE_API_KEY"], "env")

    def test_empty_env_value_is_filled(self):
        self.assertEqual(self.load("BRAVE_API_KEY=file\n", {"BRAVE_API_KEY": ""})["BRAVE_API_KEY"], "file")

    def test_unknown_names_are_ignored(self):
        self.assertNotIn("PATH_EVIL", self.load("PATH_EVIL=1\n"))

    def test_missing_file_is_fine(self):
        self.assertEqual(load_keys({"WEBSEARCH_KEYS_FILE": "/nonexistent/x.env", "A": "1"})["A"], "1")


if __name__ == "__main__":
    unittest.main()
