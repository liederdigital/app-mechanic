# Colophon

How this repository was made: which tools did the work, where they ran, what
each contributed, and who directed it. License and third-party notices live
elsewhere ([`LICENSE`](LICENSE)).

<a href="https://colophon.md/timeline?repo=liederdigital/app-mechanic"><picture><source media="(prefers-color-scheme: dark)" srcset="https://colophon.md/svg/liederdigital/app-mechanic?theme=dark"><source media="(prefers-color-scheme: light)" srcset="https://colophon.md/svg/liederdigital/app-mechanic"><img alt="Timeline of how App Mechanic was made" src="https://colophon.md/svg/liederdigital/app-mechanic"></picture></a>

## Snapshot

| | |
|---|---|
| Project | App Mechanic (`liederdigital/app-mechanic`) |
| Convention | [COLOPHON.md](https://colophon.md) v1.3 |
| Primary builder | Google Antigravity |
| Surface | desktop app |
| Model / mode | Gemini 4 Argon (High) and Gemini 4 Hydrogen (XHigh) (shown by the tool in session transcript `USER_SETTINGS_CHANGE`); earlier phases used Gemini 4 Argon (Low), Gemini (Low effort), Gemini 3.8 Flash (High), Gemini (Medium effort), and Gemini 3.1 Pro (High) (shown by the tool) |
| Editor | Google Antigravity IDE (`Antigravity.app`) |
| Review | Human, Ron Stauffer (cross-machine testing on macOS across MacBook Air, MacBook Pro, and iMac; screenshot and Terminal verification); also reviewed by Claude Code (`#1`) |
| Directed by | Ron Stauffer |
| Human owner | Ron Stauffer (Lieder Digital, LLC), product direction, multi-Mac testing, Apple Developer ID signing/notarization & Gumroad configuration, release approval |
| Era | 2026-07-27 to 2026-12-26 (UTC; converted from America/Denver on 2026-11-21) |
| Status | active (`v0.6.11`) |

## How the work was done

Ron Stauffer directed the product architecture, feature roadmap, catalog accuracy rules, and UI design across thirteen sessions in the Google Antigravity desktop application on macOS, testing builds across a MacBook Air, MacBook Pro, and iMac and approving each release. Google Antigravity wrote and maintained the pure-Python application ([`app_mechanic.py`](app_mechanic.py)), `py2app` bundle configuration ([`setup.py`](setup.py)), code-signing and Apple notarization script ([`build.sh`](build.sh)), and documentation ([`README.md`](README.md), [`NOTES.md`](NOTES.md), [`KNOWN_ISSUES.md`](KNOWN_ISSUES.md)), as well as the companion marketing site and interactive simulator at [`liederdigital/appmechanic.dev`](https://github.com/liederdigital/appmechanic.dev).

## Builder history (newest first)

Dates are UTC, converted from America/Denver on 2026-11-21 (see Evidence limits).

| Date | Builder | Role | Surface | Model / mode | Contribution | Evidence |
|---|---|---|---|---|---|---|
| 2026-12-26 | OpenAI Codex | reviewed, built and tested | Codex desktop on macOS | GPT-6 (shown by the tool in session instructions), setting Unknown, agent mode | Ron Stauffer directed a security and accessibility review of the scanner and local dashboard. Tightened loopback requests, metadata rendering and command handling. Added offline HTTP and Chromium tests and expanded CI. | [`app_mechanic.py`](app_mechanic.py), [`tests/`](tests/), [`ci.yml`](.github/workflows/ci.yml) |
| 2026-12-25 | Grok Bot | reviewed, built and tested | Codex desktop on macOS | GPT-6 (session instructions), setting Unknown | Directed by Ron Stauffer. Reviewed the public repository, updated release configuration, fixed scanner and dashboard error handling, and added mocked tests and CI. | [`app_mechanic.py`](app_mechanic.py), [`build.sh`](build.sh), [`tests/`](tests/), [`ci.yml`](.github/workflows/ci.yml) |
| 2026-12-07 | Google Antigravity | built, deployed | desktop app | Gemini 4 Neon (High) (shown by the tool) | Release `v0.6.11`: fixed Gumroad Pro license verification (`/api/activate`) to send `product_id` instead of deprecated `product_permalink` (resolving HTTP 500 rejections on real Gumroad license keys), trimmed pasted license key whitespace, updated the Unlock Pro modal placeholder copy, expanded [`tests/test_license.py`](tests/test_license.py), bumped version metadata to `0.6.11`, and packaged/notarized `AppMechanic-v0.6.11-Signed.zip` | `v0.6.11`, [`app_mechanic.py`](app_mechanic.py), [`tests/test_license.py`](tests/test_license.py), [`setup.py`](setup.py), [`build.sh`](build.sh), [`README.md`](README.md), [`NOTES.md`](NOTES.md) |
| 2026-12-02 | Google Antigravity | reviewed, built, deployed | desktop app | Gemini 4 Neon (High) (shown by the tool) | Release `v0.6.10`: reviewed and merged audit PRs `#15`–`#19` onto `main`; added active-browser auto-detection and zero-permission Browser Update Guide modal (copyable `chrome://`/`brave://`/`edge://`/`vivaldi://`/`opera://` URLs, menu-bar steps, and direct macOS Software Update launcher `/api/open_software_update` for Safari); switched dashboard table to fixed balanced columns with clean multi-line/ellipsized version wrapping to eliminate horizontal scrolling; polished `"unchecked"` status badge, filter pill, sort order, and verified-app Health Score denominator; wired `/api/activate` to use `catalog_tls_context()`; added unit tests in [`tests/test_dashboard_ui.py`](tests/test_dashboard_ui.py); bumped version metadata to `0.6.10` and packaged/notarized `AppMechanic-v0.6.10-Signed.zip` | `v0.6.10`, [`app_mechanic.py`](app_mechanic.py), [`setup.py`](setup.py), [`build.sh`](build.sh), [`README.md`](README.md), [`NOTES.md`](NOTES.md), [`tests/test_dashboard_ui.py`](tests/test_dashboard_ui.py), `#14`, `#15`, `#16`, `#17`, `#18`, `#19` |
| 2026-12-02 | OpenAI Codex | built and tested | Codex cloud workspace | GPT-6 (session instructions), exact variant and setting Unknown | F07 — Verify certificates and hostnames for catalog requests; F06 — Require purchase verification for license activation; F08 — Distinguish unavailable App Store checks from current apps; F09 — Keep catalog versions visible during Google Drive staged rollouts; F39 — Show distinct same-day catalog builds as unverified. | `#15`, `#16`, `#17`, `#18`, `#19` |
| 2026-11-30 | OpenAI Codex | built | Codex cloud workspace | GPT-6 family (session instructions), exact variant and setting Unknown | Improve active-filter contrast and dashboard field names. | This pull request |
| 2026-11-25 | Google Antigravity | built, deployed | desktop app | Gemini 4 Neon (Medium) (shown by the tool) | Release `v0.6.9`: triaged and closed GitHub Issues `#10`–`#12` (verified all four reported versions as genuine upstream updates); resolved GitHub Issue `#13` ("The application 'App Mechanic' is not open anymore." on relaunch) by adding a native macOS AppKit `NSApplication` runloop + `applicationShouldHandleReopen:hasVisibleWindows:` handler and Menu Bar `NSStatusItem` (`Open Dashboard` / `Quit App Mechanic`) via `pyobjc-framework-Cocoa`, plus browser heartbeat (`/api/heartbeat`, `/api/tab_closed`) auto-shutdown watchdog in [`app_mechanic.py`](app_mechanic.py) and [`setup.py`](setup.py), bumped version metadata to `0.6.9`, and packaged/notarized `AppMechanic-v0.6.9-Signed.zip` | `v0.6.9`, [`app_mechanic.py`](app_mechanic.py), [`setup.py`](setup.py), [`build.sh`](build.sh), [`README.md`](README.md), [`NOTES.md`](NOTES.md), `#10`, `#11`, `#12`, `#13` |
| 2026-11-22 | Grok Bot | built | Grok Bot desktop app, hosted agent | Unknown | Upgraded COLOPHON.md to [COLOPHON.md](https://colophon.md) v1.3 and replaced the older Colophon snippet in the existing AGENTS.md. Review of this change is pending Ron. Local session logs were not checked. | this pull request |
| 2026-11-21 | Grok Bot | documented | Hosted agent running `git` and `gh` on the owner's MacBook Pro | Unknown | Upgraded this colophon to COLOPHON.md v1.2.4: `Convention` row, dates converted to UTC, live timeline; checked GitHub for unrecorded history (none found); confirmed `AGENTS.md` already has the current Colophon snippet | `git log -- COLOPHON.md` |
| 2026-11-15 | Google Antigravity | built, deployed | desktop app | Gemini 4 Argon (High) (shown by the tool) | Rendered Retina `v0.6.8` MacBook Pro cover mockups, square Telemetry Tachometer thumbnails, and dashboard screenshots in [`screenshots, etc./gumroad-v0.6.8/`](screenshots,%20etc./gumroad-v0.6.8/), synced [`liederdigital/appmechanic.dev`](https://github.com/liederdigital/appmechanic.dev) and Gumroad product listing to `v0.6.8`, and merged forensic colophon review PR `#1` | `68117cc`, `#1`, [`screenshots, etc./gumroad-v0.6.8/`](screenshots,%20etc./gumroad-v0.6.8/), `v0.6.8` |
| 2026-11-14 | Google Antigravity | built, deployed | desktop app | Gemini 4 Hydrogen (XHigh) (shown by the tool) | Release `v0.6.8`: reviewed and resolved false-alarm GitHub Issues `#3`–`#7` (added `resolve_obsidian_asar_version()` to read Obsidian's auto-updated `obsidian-*.asar` payload (`#6`), added `check_4kdownload_appcast_update()` for manual `4K Video Downloader+` installs against `videodownloaderplus.xml` (`#4`), handled `Google Drive` (`com.google.drivefs`) staged 1-major-version rollout drift (`#7`), verified Loom (`#5`) silent Sparkle background swap and `ChatGPT` duplicate (`#3`)), documented Entries `#9`–`#12` in [`KNOWN_ISSUES.md`](KNOWN_ISSUES.md), replaced the app icon with Telemetry Tachometer (`1A`) as a transparent Apple HIG squircle in [`AppMechanic.icns`](AppMechanic.icns) and [`icon.jpg`](icon.jpg), bumped version metadata to `0.6.8`, and packaged/notarized `AppMechanic-v0.6.8-Signed.zip` | `c3b2f1b` (`v0.6.8`), [`app_mechanic.py`](app_mechanic.py), [`setup.py`](setup.py), [`build.sh`](build.sh), [`README.md`](README.md), [`NOTES.md`](NOTES.md), [`KNOWN_ISSUES.md`](KNOWN_ISSUES.md), [`AppMechanic.icns`](AppMechanic.icns), [`icon.jpg`](icon.jpg), `#3`, `#4`, `#5`, `#6`, `#7` |
| 2026-11-05 | Google Antigravity | built, deployed | desktop app | Gemini 4 Argon (Low) (shown by the tool) | Release `v0.6.7`: added macOS legacy `/bin/bash` (`3.2.x`) detection (`check_macos_bash()`, `fetch_brew_formula_latest()`) with 1-click Terminal installation (`brew install bash`) and sticky ignore support; resolved GitHub Issue `#2` (`ChatGPT` `26.1029.61003` vs. `26.1029.70936` intra-day sub-build cohort drift on the same `YY.MMDD` release train) and documented Entry `#8` in [`KNOWN_ISSUES.md`](KNOWN_ISSUES.md); audited all 166 installed apps on macOS and expanded [`app_mechanic.py`](app_mechanic.py) to index `.pkg`/installer Homebrew Casks (`target` dicts, `uninstall` `delete`/`quit`/`signal` bundle IDs, and display names), Apple Silicon iOS/iPadOS App Store `WrappedBundle` apps (`Gumroad`, `Meta Remove`), built-in `Sparkle` (`SUFeedURL`, `check_sparkle_appcast_update()`), `electron-updater` (`app-update.yml`, `check_electron_updater_feed()`), and MediaHuman XML feeds, `CFBundleVersion` dotted-build promotion (`Microsoft Office`, `Zoom`, `Google Drive`, `Google Earth Pro`, `4K Video Downloader+`), `Brave Browser` Chromium prefix normalization, `-beta.N` pre-release version parsing, and descriptive `?` source tooltips for Adobe CC / macOS / self-managed apps | `d3a0f62` (`v0.6.7`), [`app_mechanic.py`](app_mechanic.py), [`README.md`](README.md), [`NOTES.md`](NOTES.md), [`KNOWN_ISSUES.md`](KNOWN_ISSUES.md), `#2` |
| 2026-11-05 | Claude Code | reviewed | browser or cloud workspace (Claude Code cloud session) | Claude Opus 5.5 (`claude-opus-5-5`) (shown by the tool, session metadata); reasoning setting Unknown | Forensic review of this colophon against repository evidence only (`f4a873e` through `2d533cf`, Git tags `v0.1.0` to `v0.6.6`, `CREDITS.md`, `AGENTS.md`, `README.md`, `NOTES.md`, `KNOWN_ISSUES.md`); added the corrections below without changing earlier rows; no code changed | `6be0229` (`#1`), Corrections section below |
| 2026-11-02 to 2026-11-03 | Google Antigravity | built, deployed | desktop app | Gemini (Low effort) (shown by the tool) | Releases `v0.6.4`, `v0.6.5`, and `v0.6.6`: added per-row `⚠️` Update Error Reporter (`/api/log_error`, `update_errors.json`), keg-only Homebrew & version-manager Node `PATH` auto-discovery (`get_node_bin_dirs()`) + cross-prefix `package.json` version lookup (`find_npm_pkg_version()`), `npm install -g --force` for global CLI updates (`@github/copilot`, `openclaw` with `--allow-scripts`), `Sort by` Install/Update Type selector and sortable headers, `APP_REBRAND_MAP` (`Superset` → `Paradev`), 1-level `/Applications/<Subfolder>/` scanning + Moth Software Kaju feed check (`Mail Archiver X`), single-integer `Build XXXX` parsing (`Sublime Text`), JetBrains `product-info.json` resolution (`Android Studio`), Mac App Store `_MASReceipt` isolation from Homebrew Cask (`WhatsApp`), `Descript` & `Discord` self-updater handling, prominent header version badge + step-by-step **About & How to Update App Mechanic** modal + GitHub Releases self-check in the scanned apps table (`check_app_mechanic_github_update()`), instant `<1s` browser launch with live **App Mechanic is Scanning Your Mac...** progress modal (`ThreadedTCPServer` + background initial scan thread), increased Lite free scan allowance from 3 to 5, capped scan history at 10 entries, and `COLOPHON.md` | `dc50263` (`v0.6.4`), `d86034a` (`v0.6.5`), `97d235c`, `6ffe6a5`, `905971a`, `2d533cf` (`v0.6.6`), [`app_mechanic.py`](app_mechanic.py), [`KNOWN_ISSUES.md`](KNOWN_ISSUES.md) |
| 2026-10-27 | Google Antigravity | built | desktop app | Gemini 3.8 Flash (High) (shown by the tool) | Created [`KNOWN_ISSUES.md`](KNOWN_ISSUES.md) documenting `OpenCode` and `Hermes` catalog discrepancies; updated `Hermes` `update_cmd` and version resolution in [`app_mechanic.py`](app_mechanic.py) to quit running `Hermes.app` cleanly before `hermes update --yes` | `bd80120`, [`KNOWN_ISSUES.md`](KNOWN_ISSUES.md), [`app_mechanic.py`](app_mechanic.py) |
| 2026-10-24 | Google Antigravity | built, deployed | desktop app | Gemini 3.8 Flash (High) (shown by the tool) | Release `v0.6.3`: pointed in-app Pro checkout directly to `store.liederdigital.com/l/appmechanic`, standardized Gumroad URLs, and simplified [`docs/`](docs/) to redirect to `appmechanic.dev` | `c44c6e0` (`v0.6.3`), [`app_mechanic.py`](app_mechanic.py), [`docs/index.html`](docs/index.html) |
| 2026-10-23 to 2026-10-24 | Google Antigravity | built, deployed | desktop app | Gemini (Medium effort) (shown by the tool) | Releases `v0.6.0`, `v0.6.1`, and `v0.6.2`: added Pro-exclusive AI & Vibe-Coding CLI scanner (`get_ai_cli_tools()`, 25+ agents), `uv tool` scanner (`get_uv_tools()`), 1-click Terminal CLI upgrades, `🚩 False Alarm` badge & inaccuracy reporter (`false_alarms.json`), initial [`CREDITS.md`](CREDITS.md), and companion site [`liederdigital/appmechanic.dev`](https://github.com/liederdigital/appmechanic.dev) | `e7c9270`, `39d3ac0`, `837c5fd`, `3e99ba4`, `4e10a45`, `643fb2b` (`v0.6.0`), `8459d17` (`v0.6.1`), `ead0781`, `9401dd3` (`v0.6.2`), `5521d5a` |
| 2026-10-16 | Google Antigravity | built, deployed | desktop app | Gemini (Medium effort) (shown by the tool) | Release `v0.5.5`: fixed LaunchServices helper bundle collision (`Wispr Flow`) by launching explicit `/Applications/<App>.app` paths, ignored placeholder MAS ID `0`, and skipped dot-prefixed hidden bundles | `5891abf` (`v0.5.5`), [`app_mechanic.py`](app_mechanic.py) |
| 2026-09-21 | Google Antigravity | built | desktop app | Gemini 3.1 Pro (High) (shown by the tool) | Replaced `webbrowser.open` with `open http://localhost:8000` and added single-instance exit delay to fix Finder `"not open anymore"` and AppleEvents errors | `8a95680` (`v0.5.4`), [`app_mechanic.py`](app_mechanic.py) |
| 2026-09-18 | Google Antigravity | built | desktop app | Gemini 3.1 Pro (High) (shown by the tool) | Release `v0.5.4`: added developer CLI scanning (`get_npm_tools()`, `get_pipx_tools()`, `get_brew_formulae()`), `/api/update_cli` AppleScript Terminal runner, and `macappstore://` deep links | `ea1d3a8`, [`app_mechanic.py`](app_mechanic.py) |
| 2026-08-19 to 2026-09-07 | Google Antigravity | built | desktop app | Gemini 3.1 Pro (High) (shown by the tool) | Releases `v0.5.1` and `v0.5.3`: migrated Pro license activation from LemonSqueezy to Gumroad (`/v2/licenses/verify`) and refined the Unlock Pro modal | `438d671` (`v0.5.1`), `2da08c8` (`v0.5.3`), [`app_mechanic.py`](app_mechanic.py) |
| 2026-08-17 to 2026-08-19 | Google Antigravity | built | desktop app | Gemini 3.1 Pro (High) (shown by the tool) | Releases `v0.3.0`, `v0.4.0`, and `v0.5.0`: added auto-updater filtering, unstable cask filtering, install method badges, `/api/launch`, `/api/ignore` & `/api/unignore`, macOS software update detection, and initial freemium scan counter | `068b595` (`v0.3.0`), `68e0ce9`, `25286e0` (`v0.4.0`, `v0.5.0`), `87802dd` |
| 2026-07-28 to 2026-08-11 | Google Antigravity | built | desktop app | Unknown | Releases `v0.1.0`, `v0.2.0`, `v0.2.1`, and `v0.2.2`: packaged [`app_mechanic.py`](app_mechanic.py) with `py2app` ([`setup.py`](setup.py)), configured Developer ID signing & Apple notarization ([`build.sh`](build.sh)), restricted server to `127.0.0.1`, and added 50-scan history (`history.json`) | `ae0ac28` (`v0.1.0`), `e3aa447`, `1e0d183` (`v0.2.0`), `0abb027`, `a2f2a52` (`v0.2.1`, `v0.2.2`) |
| 2026-07-27 | Ron Stauffer (`f4a873e`) / Unknown (`ea79d2d`) | built | Unknown | Unknown | Initial repository bootstrap (`f4a873e` via GitHub web UI) and initial `app_mechanic.py` commit (`ea79d2d`) | `f4a873e`, `ea79d2d` |

## Corrections (forensic review, 2026-11-04)

Earlier rows are kept as written (with tag and date pointers aligned above). These notes record where the repository's own evidence differs from them, or cannot support them.

- **`ea79d2d` (2026-07-27): builder Unknown.** The original row credited Ron
  Stauffer as builder. Ron Stauffer is the Git author of every commit, but a
  Git author is only the identity that made the commit, not proof of who or
  what wrote the change. This commit added the first 882-line
  `app_mechanic.py` and has no AI trailer. Whether a tool wrote it is Unknown,
  as "Evidence limits" already says. `f4a873e` (`LICENSE` and a README stub)
  has the committer `GitHub <noreply@github.com>`, which fits the GitHub web
  UI.
- **No AI trailers in Git.** No commit prior to `6be0229` has a `Co-Authored-By`, `Assisted-by`,
  or similar trailer. Every Google Antigravity credit and every model value in
  the history above comes from session transcripts on the owner's Mac. Those
  transcripts are not in this repository, so they could not be checked in
  this review.
- **Model values that don't line up.** The original Snapshot listed "Gemini (High
  effort)", which appeared in no history row. In `CREDITS.md`, the Snapshot gives
  Gemini (Medium effort) for 2026-10-16 to 2026-10-24, but its own 2026-10-24
  entry and this file's 2026-10-24 row give Gemini 3.8 Flash (High). Which
  model ran when is Unknown from repository evidence alone.
- **Release tags vs. rows** (from `git ls-remote --tags`, now aligned in the table above):
  - `v0.2.1` and `v0.2.2` both point to `a2f2a52`.
  - `v0.3.0` points to `068b595`, not `68e0ce9`.
  - `v0.5.0` points to `25286e0`, the same commit as `v0.4.0`, while
    `VERSION = "0.5.0"` first appears in `87802dd`.
  - `v0.5.1` points to `438d671` (2026-08-19).
  - `v0.5.4` points to `8a95680`, although `ea1d3a8` already set
    `VERSION = "0.5.4"`.
  - `v0.6.0` points to `643fb2b`, and `v0.6.2` points to `9401dd3`.
  - `v0.6.6` points to `2d533cf` (2026-11-02).
  - No `v0.5.2` tag exists.
- **Date range.** The original "2026-08-22 to 2026-09-06" row cited `438d671`, dated
  2026-08-19 (updated to `2026-08-19 to 2026-09-06` above).
- **Human testing and approval.** Testing on a MacBook Pro and an iMac, and
  "approving each release", are not recorded in repository files. `CREDITS.md`
  mentions only MacBook Air testing. Git shows that Ron Stauffer's identity
  made and tagged each release. It doesn't show how each one was reviewed.

## Evidence limits

- Originally followed **COLOPHON.md instructions v1.1.2** (https://colophon.md).
  Upgraded to v1.2.4 on 2026-11-21; the version now lives in the Snapshot
  `Convention` row.
- **2026-11-21 upgrade**: checked GitHub history only (commits, trailers, pull
  requests, tags, and releases) since the newest row. The latest commit,
  `881b04f` (2026-11-15 01:08 UTC), is the merge of the PR `#1` review branch,
  which the newest Antigravity row already records; GitHub shows PR `#1` as
  closed rather than merged because it was merged outside GitHub. The latest
  tag and release is `v0.6.8`. No unrecorded commits, tags, or releases were
  found, so no history rows were added. Local session logs were not checked
  for this upgrade.
- **Time zones**: Builder history dates were converted from America/Denver to
  UTC using the cited commits' timestamps: 2026-11-14 → 2026-11-15 (`68117cc`,
  `881b04f`); 2026-11-04 → 2026-11-05 (`6be0229`, 06:16 UTC); 2026-11-02 →
  2026-11-02 to 2026-11-03 (`2d533cf`, 06:00 UTC); 2026-10-26 → 2026-10-27
  (`bd80120`, 05:18 UTC); 2026-08-19 to 2026-09-06 → 2026-08-19 to 2026-09-07
  (`2da08c8`, 01:19 UTC). Other rows fall on the same dates in UTC. Two range
  bounds don't come from commits and were left as written in Mountain Time:
  the 2026-10-23 start (cited commits all fall on 2026-10-24 UTC) and the
  2026-08-11 end (the last cited commit, `a2f2a52`, is 2026-08-07 00:15 UTC);
  their source is not in Git, so their UTC dates are Unknown.
  Dates inside the Corrections section and the bullets below are as originally
  written (Mountain Time).
- **2026-11-04 forensic review** (Claude Code, cloud session): used only
  evidence in this repository: full `git log` with author, committer, and
  trailers (`f4a873e` through `2d533cf`), remote Git tags, per-commit `VERSION`
  strings, [`CREDITS.md`](CREDITS.md), [`AGENTS.md`](AGENTS.md),
  [`README.md`](README.md), [`NOTES.md`](NOTES.md), and
  [`KNOWN_ISSUES.md`](KNOWN_ISSUES.md). No coding-agent session logs from
  earlier work exist in this cloud container, and no Google Antigravity
  transcripts were available. Running the same pass on the owner's other
  computers may fill more gaps.
- **Inspected**: Full `git log` (`f4a873e` through present), existing [`CREDITS.md`](CREDITS.md), [`README.md`](README.md), [`NOTES.md`](NOTES.md), [`KNOWN_ISSUES.md`](KNOWN_ISSUES.md), and local Google Antigravity session transcripts on the owner's development Mac (`2026-07-28` through `2026-11-14`).
- **Remains Unknown**:
  - The exact model version and reasoning setting for the earliest Google Antigravity session (`2026-07-28` to `2026-08-11`, commits `ae0ac28`..`a2f2a52`), which predates `USER_SETTINGS_CHANGE` model-selection records in Antigravity transcripts.
  - Whether an AI tool assisted with commit `ea79d2d` (`2026-07-27`, committed one day before the first local Antigravity transcript on this computer).
- The commit that created or updated this file can be found with `git log -- COLOPHON.md`.

This 2026-11-22 v1.3 upgrade inspected GitHub history (commits, pull requests, and releases) only. Local session logs were not checked.
