![Codex Pulse · Windows quota monitor by CheeseCat Lab](docs/assets/cover.png)

[简体中文](README.md) · **English**

# Codex Pulse · Desktop quota monitor

See **remaining Codex quota, time until reset and available reset cards** in a desktop widget for Windows and macOS (beta). The widget suggests how much to use over the next 24 hours. With 75% left and five days to go, that’s 15 percentage points.

Codex Pulse tracks **Tibo’s reset forecasts, reset confirmations and card announcements**. Connect WeChat via ServerChan to receive updates. You can also enable low quota and recovery alerts, or record a card’s expiry in the dashboard for a reminder 24 hours in advance.

**[↓ Download for Windows x64](https://github.com/cheesecatlab/codex-pulse/releases/latest)** · [See it in action](docs/assets/demo.gif) · [Report an issue](https://github.com/cheesecatlab/codex-pulse/issues) · [MIT](LICENSE)

![Desktop quota and usage advice, Tibo alerts, card expiry and WeChat settings with sample data](docs/assets/demo.gif)

⭐ Click **Star** at the top of the repository to save Codex Pulse to your GitHub Stars.

## Windows quick start

1. **Install** the .msi file from the release page under Assets. Exit the old app before upgrading. From 0.1.14, right-click the tray icon and select 退出 Codex Pulse.
2. **Open the widget.** Choose 立即打开浮窗 to launch now or 稍后打开 to launch later from the Codex Pulse Desktop shortcut. If the app can read your local Codex session, it shows your quota automatically.
3. **If prompted, click 登录 Codex** and finish signing in on the official OpenAI page. The widget updates automatically.

**Early resets**  The assistant considers a timed early reset when the feed and quota readings are current. It checks the named plan and window, keeps the natural reset visible, and falls back to the normal cycle when a notice expires. Unconfirmed coverage never prompts extra spending. WeChat titles distinguish scheduled resets, completed resets, proposals and reset card announcements. Times in notification titles use Beijing time.

On Windows, × or Esc hides the widget while monitoring continues. Double-click the tray icon or desktop shortcut to restore it. The dashboard offers opt-in WeChat alerts via ServerChan for low quota (20%, 10%, 5%), recovery after reset, and tracked card expiry within 24 hours. Failed sends retry after 1, 5 and 15 minutes while still relevant.

No configuration files, API keys or Python installation required. If the Codex CLI is missing, the app asks before downloading and verifying the official component (about 140 MB). This signs you into the local Codex client and can change its account. A browser-only ChatGPT session is separate. Keychain-only credentials are not supported. Never paste passwords or verification codes into Pulse.

<details>
<summary>macOS beta installation and limitations</summary>

## macOS beta

1. Sign in to Codex on the Mac. Sign in to GitHub, open the latest successful [Mac build](https://github.com/cheesecatlab/codex-pulse/actions/workflows/mac.yml) and download the **ARM64** artifact for Apple Silicon or **X64** for Intel. Artifacts expire after 14 days.
2. Unzip, verify the included SHA-256, open the DMG and drag **Codex Pulse** to Applications. The beta is ad hoc signed and has no Apple notarization. macOS may block it. Keep system protections enabled.
3. Click the quota in the menu bar to show or hide the panel, pin it, set a background, open the dashboard or quit. Closing the panel leaves monitoring active. To launch at sign-in, add the app to Login Items.

The bundle stores data under `~/Library/Application Support/Codex Pulse/`. Automatic sync requires file-based Codex credentials. For Keychain-only sessions, use manual calibration. Screenshots show Windows.

From a Python 3.12 virtual environment on macOS, run `python -m pip install -r requirements.txt pyobjc-framework-Cocoa`, then `python mac_app.py`. To build a DMG, also install PyInstaller and run `bash build_mac.sh`. The build runs an isolated offline smoke test.

</details>

## What to look for

### Plan-aware windows

Plus and Business Standard typically have both five-hour and weekly limits. The same work can affect both, with independent reset times. Never add these percentages. Pro and Business Premium generally use weekly limits and Go uses a monthly allowance. The app uses the windows actually returned, including on Free and custom workspaces. It cannot infer unreported workspace credits or model limits. The widget shows up to two windows and the dashboard lists all primary windows. A reported reset card count of zero overrides the local ledger. See [OpenAI reset rules](https://help.openai.com/en/articles/20001498-how-resets-work-in-codex).

- **Quota windows** — Codex Pulse reads the limits reported for your current account. The widget prioritizes the window most at risk of running out. The local dashboard shows each window separately.
- **Pacing** — The budget can stay the same across days. After using 15 points, 60% over four days still gives you 15 points per day. The planner uses recent readings and local rules, with no LLM calls.
- **Reset cards** — The official count takes precedence when available. Record sources, expiry and redemptions locally. Redeem cards yourself in Codex.
- **Reset alerts** — Check Tibo’s public posts, Chinese translations and possible card announcements. Open the original to verify. Third-party feeds can lag. Announcements never increase your balance.

![Dashboard with sample quota, advice, cards and feeds](docs/assets/dashboard.png)

## Widget controls

Drag the header to move it. Use Ctrl+M to collapse, Ctrl+O to open the dashboard and Ctrl+B to choose a local background. The installer starts the app at Windows sign-in. Closing the installed widget stops its bundled service.

## Privacy and configuration

This independent MIT-licensed project is unaffiliated with OpenAI. History stays in local SQLite. Subscription queries use your existing Codex credentials to read usage from ChatGPT. The endpoint can change. Public feeds are external and public post text goes to Google Translate. Optional WeChat notifications use ServerChan. Keep the local configuration private, as notification keys are stored in plain text.

<details>
<summary>Optional configuration and source installation</summary>

Installed data lives under `%LOCALAPPDATA%\CodexPulse`. For source runs, copy `config.example.yaml` to `config.yaml` to override defaults. Use `offline: true` for manual testing without backend network requests. The browser may fetch CSS from a CDN. Optional ccusage estimates require Node.js and execute an npm package. Estimates are not invoices.

## Run from source

Use Python 3.10+ in an activated virtual environment.

```sh
python -m pip install -r requirements.txt
python main.py
```

Open http://127.0.0.1:8765 locally. Run only one instance. For the Windows widget use `start-widget.cmd` instead. See the [Chinese technical guide](README.md#配置) for feeds, notifications, API routes, tests and credits.

Please remove credentials and personal information from bug reports.

</details>
