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
            "backup/.git-credentials",
            "client/statement.ofx",
            "backend/user_workdir/notes.md",
        ):
            self.assertIsNotNone(finding(name, b""))
        for raw in (
            b"api_token=" + b"z" * 24,
            b"EODHD_API_KEY = " + b"a" * 18,
            b"SQLite format 3\0",
            b"http://127.0.0.1:8000/#session=" + b"0" * 48,
            b"http://127.0.0.1:8000/station#" + b"0" * 48,
            b"http://localhost:9000/station#" + b"1" * 64,
            b"api_token=" + b"j" * 9 + b"&fmt=json",
            b"sk-" + b"or-" + b"w" * 24,
            b"Authorization: Bearer " + b"a" * 21,
            b"X-API-Key: " + b"j" * 14,
            b"<Flex" + b"QueryResponse>",
            b'accountId="' + b"DU" + b"4" * 7 + b'"',
            b'"adjusted_close": 9,' * 4,
            b'"sentiment": {"polarity":0.1,"neg":0.0,"neu":0.9,"pos":0.1}' * 2,
            b",".join(
                b'"' + name + b'":{}'
                for name in (b"Highlights", b"SharesStats", b"Technicals")
            ),
        ):
            self.assertIsNotNone(finding("disguised.md", raw))

    def test_screenshot_metadata_and_trailing_bytes(self):
        header = b"\x89PNG\r\n\x1a\n"
        end = b"\0" * 4 + b"IEND" + b"\0" * 4
        for kind in (b"tEXt", b"iTXt", b"zTXt", b"eXIf"):
            chunk = b"\0" * 4 + kind + b"\0" * 4
            self.assertIsNotNone(finding("docs/test.png", header + chunk + end))
        self.assertIsNotNone(finding("docs/test.png", header + end + b"extra"))

    def test_example_link_and_reference_are_fine(self):
        self.assertIsNone(finding("README.md", b"https://eodhd.com/pricing?via=slmar"))
        self.assertIsNone(finding("client.rs", b"api_token=demo"))
        self.assertIsNone(finding("client.rs", b"api_token=settings.eodhd_key"))
        self.assertIsNone(finding("manual.md", b"OPENROUTER_API_KEY=your-key-here"))


if __name__ == "__main__":
    unittest.main()
