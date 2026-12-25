![Codex Pulse · Windows quota monitor by CheeseCat Lab](docs/assets/cover.png)

[简体中文](README.md) · **English**

# Codex Pulse · Codex usage monitor for Windows and macOS (beta)

With 75% left and five days until reset, how much can you use today? The widget suggests **15 percentage points over the next 24 hours**. If your pace picks up, the dashboard tells you when to save quota or use a reset card.

**[↓ Download for Windows x64](https://github.com/cheesecatlab/codex-pulse/releases/latest)** · [See it in action](docs/assets/demo.gif) · [Report an issue](https://github.com/cheesecatlab/codex-pulse/issues) · [MIT](LICENSE)

⭐ Click **Star** at the top of the repository to save Codex Pulse to your GitHub Stars.

![Collapse, expand and open the dashboard using sample data](docs/assets/demo.gif)

## macOS beta

1. Sign in to Codex on the Mac. Sign in to GitHub, open the latest successful [Mac build](https://github.com/cheesecatlab/codex-pulse/actions/workflows/mac.yml) and download the **ARM64** artifact for Apple Silicon or **X64** for Intel. Artifacts expire after 14 days.
2. Unzip, verify the included SHA-256, open the DMG and drag **Codex Pulse** to Applications. The beta is ad hoc signed and has no Apple notarization. macOS may block it. Keep system protections enabled.
3. Click the quota in the menu bar to show or hide the panel, pin it, set a background, open the dashboard or quit. Closing the panel leaves monitoring active. To launch at sign-in, add the app to Login Items.

The bundle stores data under `~/Library/Application Support/Codex Pulse/`. Automatic sync requires file-based Codex credentials. For Keychain-only sessions, use manual calibration. Screenshots show Windows.

From a Python 3.12 virtual environment on macOS, run `python -m pip install -r requirements.txt pyobjc-framework-Cocoa`, then `python mac_app.py`. To build a DMG, also install PyInstaller and run `bash build_mac.sh`. The build runs an isolated offline smoke test.

## Windows quick start

1. Sign in to Codex on your PC.
2. Open Assets on the release page and run the .msi installer. Python is bundled. Close any previous widget before upgrading.
3. Launch **Codex Pulse Desktop**. Select 看板 for the dashboard. The interface is in Chinese. Allow a few seconds for the first reading.

## What to look for

- **Quota windows** — Codex Pulse reads the limits reported for your current account. The widget prioritizes the window most at risk of running out. The local dashboard shows each window separately.
- **Pacing** — The budget can stay the same across days. After using 15 points, 60% over four days still gives you 15 points per day. The planner uses recent readings and local rules, with no LLM calls.
- **Reset cards** — The official count takes precedence when available. Record sources, expiry and redemptions locally. Redeem cards yourself in Codex.
- **Reset alerts** — Check Tibo’s public posts, Chinese translations and possible card announcements. Open the original to verify. Third-party feeds can lag. Announcements never increase your balance.

![Dashboard with sample quota, advice, cards and feeds](docs/assets/dashboard.png)

## Widget controls

Drag the header to move it. Use Ctrl+M to collapse, Ctrl+O to open the dashboard and Ctrl+B to choose a local background. The installer starts the app at Windows sign-in. Closing the installed widget stops its bundled service.

## Privacy and configuration

This independent MIT-licensed project is unaffiliated with OpenAI. History stays in local SQLite. Subscription queries use your existing Codex credentials to read usage from ChatGPT. The endpoint can change. Public feeds are external and public post text goes to Google Translate. Optional WeChat notifications use ServerChan. Keep the local configuration private, as notification keys are stored in plain text.

Installed data lives under `%LOCALAPPDATA%\CodexPulse`. For source runs, copy `config.example.yaml` to `config.yaml` to override defaults. Use `offline: true` for manual testing without backend network requests. The browser may fetch CSS from a CDN. Optional ccusage estimates require Node.js and execute an npm package. Estimates are not invoices.

## Run from source

Use Python 3.10+ in an activated virtual environment.

```sh
python -m pip install -r requirements.txt
python main.py
```

Open http://127.0.0.1:8765 locally. Run only one instance. For the Windows widget use `start-widget.cmd` instead. See the [Chinese technical guide](README.md#配置) for feeds, notifications, API routes, tests and credits.

Please remove credentials and personal information from bug reports.
