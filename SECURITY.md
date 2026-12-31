# CWF privacy and publication checks

**Keep credentials, personal trading records and licensed market data out of Git.** A public issue, crash report or screenshot can disclose the same information as a committed file. Use [fictional fixtures](docs/BUILD.md#reproduce-the-six-station-screenshots) to demonstrate a problem.

## Where data goes

| Action | Local state | External connection |
| --- | --- | --- |
| Start the desktop | Rust listens on loopback. Its launch URL contains a session secret. | The market board normally requests public quotes and headlines. Set `CWF_NO_PUBLIC_QUOTES=1` to skip them. |
| Save a provider key | Linux defaults to `~/.config/cwf/eodhd.key` or `~/.config/cwf/openrouter.key`. The files are unencrypted, mode `0600`. A custom `CWF_HOME` also changes key storage. | Saving a key checks the format locally. Access is checked on use. |
| Import or update | Views, research notes, scanner rules, lists and saved series are private local files, including `views.sqlite`. Browser storage may also contain imported data. | EODHD receives the requested symbols and query. Review credits first. An enabled one-click update in the classic workspace can send an immediate request. |
| Use local AI | The selected model, saved facts and prompts are processed locally by Ollama. | Optional hosted View and planning tools send the approved request to OpenRouter and its selected provider. Check the prompt and symbols. Use `CWF_NO_MODEL=1` to disable both paths. |
| Connect IB Live | The desktop reads market data through a localhost socket. Broker quotes, session trades and depth stay in process memory. | Sign in directly in TWS or IB Gateway. CWF does not request positions or submit trades. Set `CWF_NO_QUOTES=1` to disable the broker endpoint and public board. |

The default working directory is `~/.local/share/cwf/`. Keep its contents, exports, backups, logs and phone pairing files outside the checkout. The desktop does not encrypt these files. Never publish the browser address bar, the launch terminal, TWS windows or a copy of the active database. Quit the desktop to end its session.

## Before a public update

1. Check the files with `git status --short` and stage the intended paths individually. Review `git diff --cached --stat`. Check screenshots at full size, including labels, tooltips, names and the edges of the screen.
2. Run the tests and scan the Git index. The CWF check looks for private files, provider tokens, session URLs, account exports, database headers and unexpected PNG metadata. It reports file names and reasons. It cannot read text in pixels.
3. After committing, check the entire outgoing range. Replace `origin/main` with the last published revision if needed. Scan the actual release archive separately when packaging.

```sh
python3 -B desktop/test_check_public.py
python3 -B desktop/check_public.py
gitleaks git --staged --redact=100 .
python3 -B desktop/check_public.py --range origin/main..HEAD
gitleaks git --log-opts="origin/main..HEAD" --redact=100 .
```

These are local checks. A clean result cannot certify that every string or image is safe. [GitHub push protection](https://docs.github.com/en/code-security/concepts/secret-security/push-protection) adds a separate check for supported secret types. Review every alert privately. Do not copy secret values into a ticket or commit message.

## If you suspect exposure

- **Revoke or rotate the credential** at the provider immediately. Forgetting a key in CWF removes the local copy only. Check usage and billing before installing a replacement.
- **End a leaked session** by quitting the affected CWF process and starting a fresh session. Treat any screenshots, terminal logs or chat transcripts that contain the URL as sensitive.
- **Trace private or licensed material** by identifying the affected paths, commits, release assets and copies privately. Removing a file from the current branch can leave earlier copies reachable. Coordinate any cleanup with the repository owner before rewriting history. See [GitHub’s guidance on removing sensitive data](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository).
- **Report privately** to the maintainer. Provide the affected version, a redacted path and a reproduction with fictional inputs. Do not open a public issue containing credentials, private records or raw scanner reports.

[Station guide](docs/STATION-V31.md) · [Key management and hosted prompts](docs/WORKSPACE.md#bring-your-own-keys) · [Build and package checks](docs/BUILD.md)
