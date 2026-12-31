import unittest

from check_public import finding


class PublicationGuard(unittest.TestCase):
    def test_artifacts_are_blocked_without_disclosing_values(self):
        for name in (
            "config/.env",
            "bars.csv",
            "temp.sqlite-wal",
            "data.json",
            "old.log.2",
            "my.key",
        ):
            self.assertIsNotNone(finding(name, b""))
        for raw in (
            b"api_token=" + b"z" * 24,
            b"EODHD_API_KEY = " + b"a" * 18,
            b"SQLite format 3\0",
            b"http://127.0.0.1:8000/#session=" + b"0" * 48,
            b"http://127.0.0.1:8000/station#" + b"0" * 48,
            b'"adjusted_close": 9,' * 4,
            b'"sentiment": {"polarity":0.1,"neg":0.0,"neu":0.9,"pos":0.1}' * 2,
            b",".join(
                b'"' + name + b'":{}'
                for name in (b"Highlights", b"SharesStats", b"Technicals")
            ),
        ):
            self.assertIsNotNone(finding("disguised.md", raw))

    def test_example_link_and_reference_are_fine(self):
        self.assertIsNone(finding("README.md", b"https://eodhd.com/pricing?via=slmar"))
        self.assertIsNone(finding("client.rs", b"api_token=demo"))


if __name__ == "__main__":
    unittest.main()
