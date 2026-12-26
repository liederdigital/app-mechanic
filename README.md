# App Mechanic (`v0.6.11`)

![App Mechanic Icon](icon.jpg)

**App Mechanic** checks macOS apps in `/Applications` and its immediate subfolders for updates. The dashboard combines Homebrew Casks, Mac App Store results and built-in update feeds. Pro also checks developer tools and CLI packages.

🌐 **Official Website & Live Interactive Simulator:** [https://appmechanic.dev](https://appmechanic.dev) (companion repo: [`liederdigital/appmechanic.dev`](https://github.com/liederdigital/appmechanic.dev))  
⚡ **Get App Mechanic Pro (\$12 once, no subscription):** [https://store.liederdigital.com/l/appmechanic](https://store.liederdigital.com/l/appmechanic)

It serves a glassmorphic dark-mode dashboard directly on `http://127.0.0.1:8000` so you can see the health of your entire Mac software stack at a glance.

---

## Features

### Free Starter Tier
- **Five free GUI scans** include the automatic scan at launch and each manual refresh. Reopening the same running instance uses its existing scan.
- **Catalog matching** prefers stable casks and accounts for selected self-updating apps and staged rollouts.
- **Not verified** identifies checks such as unavailable App Store results, failed package lookups and updates with uncertain rollout eligibility. These rows are excluded from the health score.
- **10-Scan Local History Log:** Tracks your overall system health percentage over time in `~/Library/Application Support/AppMechanic/history.json`.
- **macOS System Update Detection:** Inspects `com.apple.SoftwareUpdate.plist` and displays a header badge when a macOS update is waiting.

### App Mechanic Pro (`$12` One-Time License via Gumroad)
- **Unlimited System Scans** anytime.
- **AI and developer CLIs** include Claude Code, Codex, Gemini CLI, Grok, OpenCode, GitHub Copilot and others. Some tools report only their installed version.
- **🛠️ Developer Package Manager & Shell Scanner (Pro Exclusive):** Scans **Homebrew Formulae** (`brew leaves`), **macOS Legacy `/bin/bash`** (detects Apple's frozen 2007 `3.2.57` `/bin/bash` when Homebrew `bash` `5.x` is not installed, with 1-click `brew install bash` and sticky ignore support), **NPM Global** (`npm outdated -g`), **Python `uv` tools** (`uv tool list`), and **Pipx** (`pipx list`).
- **⬆️ 1-Click Terminal CLI Upgrades & 🚀 1-Click App Launch:** Dispatches AppleScript to macOS Terminal to run the exact native upgrade command (`claude update`, `grok update`, `MUSE_SYNC_UPDATE=1 muse --version`, `codex update`, `herdr update`, `basecamp upgrade`, `brew upgrade`, `brew install bash`, `uv tool upgrade`, `npm install -g`, etc.) or opens outdated Mac App Store apps directly to their `macappstore://` page.
- **🚫 Ignore Releases & 🚩 Flag False Alarms:** Skip specific point updates (`ignored_releases.json`) or flag catalog mismatches (`false_alarms.json`) as green/healthy with a 1-click GitHub Issue / Email diagnostic reporter.

---

## Supported Update Channels & Self-Managed Apps

App Mechanic verifies installed GUI and CLI versions across the following channels:
- **Homebrew Casks (`formulae.brew.sh`):** Includes standard `.app` casks, `target`-renamed installers, and `.pkg` / `installer` suites (such as Microsoft Office, Zoom, Cloudflare WARP, Tailscale, Adobe Acrobat Pro, Google Drive, DisplayLink, Karabiner-Elements, Logitech Options+ / G HUB / Logi Tune, and MAMP).
- **Mac App Store (`mas`):** Includes native macOS App Store bundles (`Contents/_MASReceipt`) and Apple Silicon iOS/iPadOS App Store Wrapper bundles (`WrappedBundle/Info.plist` & `Wrapper/iTunesMetadata.plist`).
- **Built-In App Feeds:** Automatically checks **Sparkle Appcast XML feeds** (`SUFeedURL` in `Info.plist`), **`electron-updater` manifests** (`Contents/Resources/app-update.yml` generic `latest-mac.yml` and GitHub Releases providers), **Moth Software Kaju feeds**, **MediaHuman XML feeds**, and **NousResearch Git**.
- **AI & Developer CLI Toolchains:** Homebrew Formulae, macOS `/bin/bash`, NPM Global, Python `uv` & `pipx`, and AI coding tools.

### Self-Managed & Ecosystem Apps
The dashboard counts self-managed apps as healthy and shows their update source in the `?` tooltip. Check those apps directly when a vendor controls update availability.
- **Adobe Creative Cloud Suite** (*Photoshop, Illustrator, InDesign, Lightroom Classic, Bridge, Premiere Rush*): Managed exclusively inside the proprietary **Adobe Creative Cloud Desktop** daemon (except *Adobe Acrobat Pro*, which is checked automatically).
- **macOS Built-In & Companion Apps** (*Safari, Google Drive shortcut stubs, Python IDLE, Automator apps*): Managed by macOS **System Settings ➔ General ➔ Software Update** (which App Mechanic surfaces in the top header badge) or by their parent application.
- **Closed-Feed Standalone Apps**: Apps that require an authenticated in-app license session to check for updates (such as *Hindenburg PRO*, *Sitebulb*, or *Muse Hub*) display `Self-Managed (Check in-app for updates)` in their source tooltip and provide a 1-click **🚀 Launch** button.

---

## Prerequisites & Dependencies
The packaged Mac app includes its Python runtime and the PyObjC bindings for the menu bar. Running the scanner and browser dashboard from source requires only the Python standard library. Install `pyobjc-framework-Cocoa` to enable the native menu bar and Finder reopen support when running from source.

The scanner downloads the Homebrew Cask catalog directly. The local [Homebrew](https://brew.sh) command identifies installed casks and checks CLI formulae. Install [mas](https://github.com/mas-cli/mas) with `brew install mas` for App Store checks. Other CLI checks depend on the corresponding tools being installed.

## Run from source

On macOS, run `python3 app_mechanic.py` to start a scan and open the dashboard at `http://127.0.0.1:8000`. Use `--help` or `--version` for information without scanning. Quit from the dashboard or press Control-C in the terminal.

Use the numeric loopback address for bookmarks. The dashboard accepts only `127.0.0.1` on its listening port. Each POST requires the exact dashboard Origin, a token issued for this server session and a JSON body. Reload old tabs after restarting the app. These checks protect against other sites in your browser. A local process with access to the dashboard can still read the token.

## Development checks

The offline tests use temporary app bundles, mocked commands and services, and a temporary HTTP listener on `127.0.0.1`. CI runs them on Linux with Python 3.11 and 3.14. From the repository root, run

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
bash -n build.sh
python -m compileall -q app_mechanic.py setup.py tests
python -m ruff check --select E4,E7,E9,F app_mechanic.py setup.py tests
python -m pytest -q
```

The separate browser job uses Playwright and axe-core. With the virtual environment active and npm available, install the browser tools once before running the offline checks.

```bash
python -m pip install playwright==1.57.0
python -m playwright install --only-shell chromium
npm install --prefix .venv --ignore-scripts --no-audit --no-fund axe-core@4.11.1
python -m pytest -q tests/browser_check.py
```

The browser checks block external requests and exercise keyboard navigation, dialog focus, scan failures and metadata rendering. They run automated [WCAG 2.2](https://www.w3.org/TR/WCAG22/) A and AA checks on the dashboard and dialogs. Manual review with VoiceOver and keyboard navigation on macOS is still needed to assess full conformance.

## Build on macOS

Use a separate clean virtual environment for packaging. Install `requirements-build.txt` with `python -m pip install -r requirements-build.txt`, then run `python setup.py py2app` to build `dist/App Mechanic.app` locally.

For a distribution build, use the project’s `.venv` with those build dependencies and the Xcode command-line tools. Set `CODESIGN_IDENTITY` to the local Developer ID Application identity. Create a Keychain profile interactively with `xcrun notarytool store-credentials` and set `NOTARY_PROFILE` to its name. Running `./build.sh` clears `build/` and `dist/`, rebuilds the app, signs it, submits it to Apple for notarization, staples the ticket and creates the release ZIP. Keep credentials out of the repository.

---

## Installation

App Mechanic is officially code-signed with a Developer ID by **Lieder Digital, LLC** and **Notarized by Apple**.

1. Download the latest `AppMechanic-v0.6.11-Signed.zip` from the [GitHub Releases](https://github.com/liederdigital/app-mechanic/releases/latest) page (or [appmechanic.dev](https://appmechanic.dev)).
2. Double-click to extract the `.zip`.
3. Drag `App Mechanic.app` into your `/Applications` folder and double-click to launch!

---

## Architecture & Repository Layout
- **Application Repo (`liederdigital/app-mechanic`)**:
  - [`app_mechanic.py`](app_mechanic.py) — Single-file Python scanner, local HTTP server (`127.0.0.1:8000`), Gumroad `/v2/licenses/verify` client, and embedded glassmorphic web UI.
  - [`setup.py`](setup.py) & [`build.sh`](build.sh) — `py2app` bundling, Developer ID code signing, Apple `notarytool` submission, and `stapler` packaging.
  - [`docs/`](docs/) — Redirect to official website and live interactive simulator at [appmechanic.dev](https://appmechanic.dev).
  - [`COLOPHON.md`](COLOPHON.md) — Repository colophon and AI/tool build record.
- **Website Repo ([`liederdigital/appmechanic.dev`](https://github.com/liederdigital/appmechanic.dev))**:
  - Deployed via Cloudflare Pages (`app-mechanic.pages.dev`) to **[https://appmechanic.dev](https://appmechanic.dev)**.

---

## License & Disclaimer
This software is provided under the **MIT License** by Lieder Digital, LLC.

**WARNING:** This software comes with **ABSOLUTELY NO WARRANTIES WHATSOEVER**. While it definitely won't break your computer or delete your emails and passwords, Lieder Digital, LLC is not responsible if it accidentally leaves the back door open and your dog runs away from home. Use at your own risk! See the [LICENSE](LICENSE) file for more details.

How this repository was made is recorded in [COLOPHON.md](COLOPHON.md).

<a href="https://colophon.md/timeline?repo=liederdigital/app-mechanic"><picture><source media="(prefers-color-scheme: dark)" srcset="https://colophon.md/svg/liederdigital/app-mechanic?theme=dark"><source media="(prefers-color-scheme: light)" srcset="https://colophon.md/svg/liederdigital/app-mechanic"><img alt="Timeline of how App Mechanic was made" src="https://colophon.md/svg/liederdigital/app-mechanic"></picture></a>
