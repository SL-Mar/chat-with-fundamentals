# Build and verify CWF v3.1

The [installation guide](../README.md#build-from-source) covers the experimental source build. The current [Cargo manifest](../Cargo.toml) reports `3.1.0-dev.1`. The [published Linux archive](https://github.com/SL-Mar/chat-with-fundamentals/releases/tag/v3.0.1) is the stable classic workspace.

Run these commands from the repository root. Start a desktop session with `--station` or `--desktop`. For a private test, set `CWF_HOME` to a new directory outside the checkout and disable network features you do not need.

```sh
profile=$(mktemp -d)
CWF_HOME="$profile" SLMAR_QUANT_HOME="$profile" CWF_NO_QUOTES=1 CWF_NO_MODEL=1 \
  ./target/release/chat-with-fundamentals --station --port 0
```

This opens an empty profile. CWF prints a private URL. Keep the terminal and browser address bar out of screenshots. Stop the session with **Quit CWF**.

## Reproduce the six station screenshots

Install Python 3.11 or later with Playwright and its Chromium browser. Run the following after building the release executable.

```sh
python3 -m pip install playwright
python3 -m playwright install chromium
output=$(mktemp -d)
python3 -B examples/station_screenshots.py target/release/chat-with-fundamentals "$output/screens"
```

The [generator](../examples/station_screenshots.py) creates a disposable SQLite profile with 16 invented stocks, generated prices, headlines, accounts and Treasury observations. The active stock has a deliberately constructed price gap. The real station computes the scanner, charts, paper results and simulated paths. Browser fixtures supply the public board and IBKR responses. The underlying server has quotes and models disabled. No key, TWS login or outside request is needed for capture.

The screenshots in [the guide](STATION-V31.md) show one run. The server chooses its last completed session by date. Browser fonts, session dates and simulated statistics can differ on a later run. Check the visible figures before revising the examples. The output directory must be new. Review each PNG and its metadata before copying individual files into `docs/station/`.

## Package the Linux app

On x86-64 Linux, use Python 3.11 or later and the Rust build prerequisites. The packager reads the pinned dependencies and includes the executable, a start guide and the bundled license notices. Use `--offline` when the dependencies are already cached.

```sh
python3 -B desktop/package_linux.py
cd dist
sha256sum --check CWF-3.1.0-dev.1-linux-x86_64.tar.gz.sha256
tar -xzf CWF-3.1.0-dev.1-linux-x86_64.tar.gz
./CWF-3.1.0-dev.1/CWF
```

The archive is local. Building it does not publish a release or include your configured accounts, data or model weights.

## Verify a build

```sh
cargo fmt --all -- --check
cargo clippy --workspace --all-targets --locked -- -D warnings
cargo test --workspace --locked
cargo build --release --locked
python3 -B desktop/package_linux.py --offline
python3 -B desktop/test_check_public.py
python3 -B desktop/check_public.py --package dist/CWF-3.1.0-dev.1-linux-x86_64.tar.gz
python3 -B desk/tests/station.py target/release/chat-with-fundamentals
python3 -B desk/tests/universe_queries.py target/release/chat-with-fundamentals
python3 -B desk/tests/baseline.py target/release/chat-with-fundamentals
python3 -B desk/tests/chart_workspace.py target/release/chat-with-fundamentals
python3 -B desk/tests/swing.py target/release/chat-with-fundamentals
python3 -B desk/tests/paired_views.py target/release/chat-with-fundamentals
python3 -B examples/build_preview.py --check
python3 -B desk/tests/first_visit.py target/release/chat-with-fundamentals
python3 -B desk/tests/desktop_setup.py target/release/chat-with-fundamentals
```

The offline preview is built from generated prices using the same Rust engine. Regenerate it with `python3 -B examples/build_preview.py` after changing the preview or ranking logic. `--check` verifies the committed files without replacing them.

The browser checks use Playwright and Chromium. They generate fictional prices, ratios and headlines in a temporary workspace. They check linked blocks, drag and drop, persistence, the audit, market board, simulated costs, Scanner, saved queries, chart alerts and simulation on desktop and phone-sized screens.

Before publishing, stage the intended files and run `python3 -B desktop/check_public.py --range origin/main..HEAD`. This checks the Git index and each commit in the range. Run Gitleaks separately, inspect screenshots, and use only synthetic data for examples. The package builder also checks every bundled file. Automated checks cannot detect every possible secret or copied record.

The application is licensed under [Apache 2.0](../LICENSE.md). See [NOTICE](../NOTICE) for bundled components. The old web stack in [legacy/v2](../legacy/v2/) is retained for reference and is outside the Rust build.

The [station checks](STATION-V31.md#offline-verification) also exercise price coverage, simulation, access restrictions and the [simulated IBKR socket](../desk/tests/ibkr_feed.py). See [publication checks](../SECURITY.md) before pushing source or packaging files.
