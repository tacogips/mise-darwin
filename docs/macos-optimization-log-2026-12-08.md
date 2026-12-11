# macOS Desktop Optimization Log (2026-12-08)

Record of the read-only macOS desktop optimization audit and the declarative
changes converged in `mise-darwin`.

## Scope & Safety Rules

- Audited six areas on an Apple Silicon macOS desktop: system state, network,
  browsers, input/UI responsiveness, startup agents, and regenerable caches.
- Preserved all macOS security features (SIP, Gatekeeper, XProtect, FileVault,
  Software Update) and all personal data (browser profiles, cookies, logins).
- Kept every persistent configuration change declarative in `mise` or
  idempotent in `scripts/mise_darwin/`.

## Baseline Observations

- **UI & Input**: Keyboard repeat and Dock autohide were already managed in
  `mise.macos-arm64.toml`, while window resize, Dock reveal/Exposé, and Finder
  animation timings remained at stock macOS defaults.
- **Browsers**: Brave and Chrome had no managed `defaults` for Memory Saver
  (`HighEfficiencyModeEnabled`) or disabling background apps
  (`BackgroundModeEnabled`).
- **Build Storage (`~/.builds`)**: Spotlight indexing was active on the build
  artifact storage tree, causing `mds_stores` activity during Rust builds.
- **Caches**: `~/.cache/mise` (~2.8 GB) and browser HTTP/Code caches under
  `~/Library/Caches/` (~2.8 GB combined) were safe regenerable targets.
- **Network**: Wi-Fi 6 showed moderate loaded bufferbloat (`226 RPM` loaded vs
  `674 RPM` idle in `networkQuality -v`), pointing to router/Wi-Fi congestion
  rather than a macOS sysctl misconfiguration.

## Changes Applied

### 1. Declarative `mise` Defaults

- **`mise.macos-arm64.toml`** (`[bootstrap.macos.defaults]`):
  - `NSGlobalDomain`: `NSWindowResizeTime = 0.001`
  - `com.apple.finder`: `DisableAllAnimations = true`
  - `com.apple.dock`: `autohide-delay = 0.0`, `autohide-time-modifier = 0.15`,
    `expose-animation-duration = 0.1`
- **`mise.desktop.toml`** (`[bootstrap.macos.defaults]`):
  - `com.brave.Browser`: `HighEfficiencyModeEnabled = true`,
    `BackgroundModeEnabled = false`
  - `com.google.Chrome`: `HighEfficiencyModeEnabled = true`,
    `BackgroundModeEnabled = false`
- Applied on the host with:
  ```sh
  mise -E macos-arm64 -E desktop bootstrap --only macos-defaults --yes
  ```

### 2. Spotlight Exclusion for `~/.builds`

- Added idempotent `ensure_spotlight_excluded()` in
  `scripts/mise_darwin/builds_storage.py`, wired it into the `desktop` profile
  in `scripts/mise_darwin/bootstrap.py`, and added unit tests in
  `tests/test_builds_storage.py`.
- Creates `~/.builds/.metadata_never_index` when `~/.builds` is mounted and
  skips cleanly when missing or unmounted.

### 3. One-Off Safe Cache Prune (Local Maintenance)

- Cleared `~/.cache/mise` via `mise cache clear` (`2.8 GB` -> `19 MB`).
- Pruned regenerable browser HTTP and JS Code Cache directories under
  `~/Library/Caches/` (`BraveSoftware`: `1.9 GB` -> `15 MB`; `Google`:
  `946 MB` -> `216 MB`), reclaiming ~5.4 GB total while leaving
  `~/Library/Application Support/` profiles, cookies, and sessions untouched.

### 4. Router Maintenance (Manual / External)

- Disabled unused EasyMesh on the standalone primary router (no satellite nodes
  present) to remove mesh controller overhead and unlock manual 5 GHz tuning.
- Set 5 GHz bandwidth to **80 MHz** and fixed the channel to a non-DFS W52
  channel (**Ch 44**) instead of Auto/DFS 160 MHz.
- Measured Wi-Fi Before/After (`networkQuality -v` & `ping`):
  - Downlink capacity: `52.5 Mbps` -> `412.4 Mbps` (~7.9x)
  - Idle latency: `674 RPM (89.0 ms)` -> `3484 RPM (17.2 ms)` (~5.2x)
  - Loaded responsiveness: `226 RPM (264.9 ms)` -> `992 RPM (60.5 ms)` (~4.4x)
  - Ping jitter (stddev): `10.0 ms` -> `0.64 ms` (~15x reduction)
- Keep router IPs, SSIDs, and credentials out of this repository.

## Intentionally Skipped / Deferred

- **Disable mouse acceleration (`com.apple.mouse.linear = true`)**: skipped;
  macOS mouse acceleration is intentionally kept.
- **Disable FSEvents logging (`.fseventsd/no_log`) on external build storage**:
  skipped; not worth the FSEvents trade-off for the observed memory impact.
- **Disable third-party LaunchAgents**: deferred.
- **Router Advanced QoS**: kept disabled (app-category software QoS, not
  CAKE/`fq_codel` SQM).

## Verification

- `mise -E macos-arm64 -E desktop config ls` — passed
- `mise -E macos-arm64 -E desktop bootstrap status --missing` — converged
- `mise -E macos-arm64 -E desktop run verify` — passed (`profile: desktop`)
- `python -m compileall -q scripts tests` — passed
- `basedpyright scripts/mise_darwin tests` — 0 errors in modified files
- `mise run test` — 109 tests OK (1 skipped)
- `git diff --check` — clean

## Rollback

```sh
defaults delete NSGlobalDomain NSWindowResizeTime
defaults delete com.apple.finder DisableAllAnimations
defaults delete com.apple.dock autohide-delay
defaults delete com.apple.dock autohide-time-modifier
defaults delete com.apple.dock expose-animation-duration
defaults delete com.brave.Browser HighEfficiencyModeEnabled
defaults delete com.brave.Browser BackgroundModeEnabled
defaults delete com.google.Chrome HighEfficiencyModeEnabled
defaults delete com.google.Chrome BackgroundModeEnabled
rm -f ~/.builds/.metadata_never_index
killall Dock Finder
```
