"""Check tracked files, Git trees and CWF packages for private financial records.

No API calls, key file access or secret values in reports. This complements
Gitleaks, fictional fixture checks and visual inspection of each screenshot.
"""

import argparse
import io
from pathlib import Path
import re
import subprocess
import tarfile

ROOT = Path(__file__).resolve().parents[1]
DISALLOWED = re.compile(
    r"(?i)(?:^|/)(?:\.env(?:\..*)?|markets\.json|research\.json|phone\.json|"
    r"[^/]*\.(?:db(?:-.*)?|sqlite3?(?:-.*)?|key|pem|token|enc|parquet|arrow|"
    r"jsonl|ndjson|json\.gz|csv|tsv|xlsx?|log(?:\.\d+)?|pkl|zip|gz|bz2|7z|xz|"
    r"ofx|qfx|qif|p12|pfx|keychain)|\.netrc|\.git-credentials|user_workdir/.*)$"
)
CREDENTIAL = re.compile(
    rb"""(?ix)(?:api[_-]?token|eodhd[_-]?(?:api[_-]?)?key|app_api_key)"""
    rb"""[\s"']{0,6}[:=][\s"']{0,6}(?!your|replace|example|redacted|insert|test|dummy|fake|settings\.)"""
    rb"""[a-z0-9._-]{14,}"""
)
SESSION = re.compile(
    rb"(?i)(?:127\.0\.0\.1|localhost|\[::1\]):\d+/(?:station/?)?#(?:session=)?[a-z0-9._-]{24,}"
)
PROVIDER = re.compile(
    rb"""(?ix)\bsk-or-[a-z0-9_-]{18,}|\b(?:api_token|eodhd[_-]?(?:api[_-]?)?(?:key|token)|"""
    rb"""openrouter[_-]?(?:api[_-]?)?key|x-api-key|authorization)\b"""
    rb"""["'\s]{0,5}[:=]["'\s]{0,6}(?:Bearer[ ]+)?"""
    rb"""(?!example|placeholder|replace|redacted|dummy|your|test-|fixture-)[a-z0-9_-]{8,}"""
    rb"""(?=$|[\s&"'#,;}])"""
)
BROKER = re.compile(
    rb"""(?i)<(?:FlexQueryResponse|FlexStatements?|OFX)\b|"""
    rb"""["']?\baccount(?:id|_id|number|_number)["']?\s*[:=]\s*["']?(?:DU|U|F|DF|I)\d{6,10}\b"""
)
ACCOUNT = re.compile(
    rb'"(?:Highlights|SplitsDividends|SharesStats|Valuation|Technicals|Financials|AnalystRatings)"\s*:\s*{'
)
BAR = re.compile(rb'"(?:adjusted_close|gmtoffset)"\s*:\s*["\d-]')
NEWS = re.compile(rb'"(?:polarity|neg|neu|pos)"\s*:\s*[-0-9.]')
JSON_ALLOW = {
    "desk/ui/demo-digest.json",
    "desk/ui/fr-demo.json",
    "desk/ui/quantcity-demo.json",
    "desk/ui/shipping-demo.json",
    "legacy/v2/frontend/.eslintrc.json",
    "legacy/v2/frontend/package-lock.json",
    "legacy/v2/frontend/package.json",
    "legacy/v2/frontend/tsconfig.json",
}


def screenshot_issue(data):
    """Inspect PNG chunks without decompressing or logging any screenshot content."""
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "unexpected screenshot format"
    pos = 8
    while pos + 12 <= len(data):
        size = int.from_bytes(data[pos : pos + 4], "big")
        kind = data[pos + 4 : pos + 8]
        pos += size + 12
        if kind in (b"tEXt", b"zTXt", b"iTXt", b"eXIf"):
            return "screenshot has unreviewed text or EXIF metadata"
        if kind == b"IEND" and not size and pos == len(data):
            return None
    return "incomplete PNG or trailing data"


def finding(name, data):
    if DISALLOWED.search(name) or name.endswith(".json") and name not in JSON_ALLOW:
        return "private file type or unreviewed dataset"
    if data.startswith((b"SQLite format 3\0", b"PAR1", b"PK\x03\x04", b"\x1f\x8b")):
        return "database or archive header"
    if CREDENTIAL.search(data) or SESSION.search(data) or PROVIDER.search(data):
        return "possible credential or session URL"
    if BROKER.search(data):
        return "possible broker account or statement"
    if name.startswith("docs/") and name.lower().endswith(".png"):
        return screenshot_issue(data)
    if len(ACCOUNT.findall(data)) >= 3 or len(BAR.findall(data)) >= 3:
        return "possible provider account or price export"
    if len(NEWS.findall(data)) >= 8 and b'"sentiment"' in data:
        return "possible provider news export"
    return None


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def entries(tree):
    for line in git("ls-tree", "-r", "-z", tree).split(b"\0"):
        if line:
            meta, name = line.split(b"\t", 1)
            mode, kind, oid = meta.split()
            if kind != b"blob" or mode not in {b"100644", b"100755"}:
                raise SystemExit("Review symlinks and submodules before publication")
            yield name.decode(), oid.decode()


def tracked(trees):
    seen = set()
    for tree in trees:
        for name, oid in entries(tree):
            if (name, oid) not in seen:
                seen.add((name, oid))
                yield name, git("cat-file", "blob", oid)


def package_files(package):
    with tarfile.open(fileobj=io.BytesIO(package), mode="r:gz") as archive:
        for member in archive:
            if (
                not member.isfile()
                or ".." in Path(member.name).parts
                or member.name.startswith("/")
            ):
                raise SystemExit("Unexpected package entry")
            yield member.name, archive.extractfile(member).read()


def check(files):
    count = 0
    failed = False
    for name, raw in files:
        count += 1
        reason = finding(name, raw)
        if reason:
            print(f"Review {name!r} ({reason})")
            failed = True
    if failed or not count:
        raise SystemExit("Publication check failed")
    print(f"Checked {count} files for credentials, sessions and financial exports")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--range", metavar="BASE..HEAD", help="Also scan every intermediate commit"
    )
    parser.add_argument("--package", type=Path)
    args = parser.parse_args()
    roots = [git("write-tree").decode().strip()]
    if args.range:
        if not re.fullmatch(
            r"[A-Za-z0-9_/-]+\.\.[A-Za-z0-9_/-]+", args.range
        ) or args.range.startswith("-"):
            parser.error("Use a base and head revision")
        roots.extend(git("rev-list", args.range, "--").decode().splitlines())
    check(tracked(roots))
    if args.package:
        check(package_files(args.package.read_bytes()))


if __name__ == "__main__":
    main()
