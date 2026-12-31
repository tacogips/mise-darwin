# mise-darwin

This repository rebuilds an Apple Silicon macOS development desktop formerly
managed in `tacogips/nix`, with mise as the entry point. It is intentionally
desktop-only: it is not a home-server or general-purpose host configuration.
It does not depend on the Nix Store or nix-darwin generations.

## New machine setup

On a new Apple Silicon Mac, install Homebrew if it is not already available,
then install mise, check out this repository under the standard workspace path,
and run the desktop bootstrap:

```sh
brew install mise
mkdir -p ~/gits/tacogips
git clone https://github.com/tacogips/mise-darwin.git ~/gits/tacogips/mise-darwin
cd ~/gits/tacogips/mise-darwin
mise trust
./bootstrap
```

The bootstrap configures this Mac as the development desktop. Sign in to the
Mac App Store first if App Store applications should be installed.

The desktop container runtimes are Apple `container` and Docker through Colima.
Podman, podman-compose, and the Podman macOS helper are not provisioned. Existing
Podman VM data is retained when migrating from older configurations.

## Container storage

Desktop bootstrap keeps Colima's VM disks, images, and volumes under
`~/.builds/containers/docker`. Docker CLI settings stay in `~/.docker`.
This layout assumes the default Colima settings for `COLIMA_HOME` and
`LIMA_HOME`.

Preview the link with `mise run containers:setup -- --dry-run`. If a Colima
store already exists, stop all its profiles, back it up, then move
`~/.colima` (or `~/.config/colima` if `~/.colima` is absent) to the unused
`~/.builds/containers/docker` destination. Link the old path to the new
directory to preserve Docker contexts and their socket paths. If both
Colima directories exist, keep the other store intact and inspect its
profiles separately.

Apple `container` uses the local directory
`~/Library/Application Support/com.apple.container`. If a previous setup
linked it through `~/.builds`, stop its services and restore the active data
to that standard path before starting the service again. External volumes
can fail during apiserver startup. [Apple container issue #621](https://github.com/apple/container/issues/621)

## Relocatable desktop tool storage

Desktop bootstrap moves these user-owned stores when they are idle. The
`builds:setup` task can preview or retry an individual move. It keeps the
original paths as symlinks so shells, shims, editors, and tools that record
absolute paths can continue using them.

| Store | Original path | Destination under `~/.builds/` |
| --- | --- | --- |
| `mise` | `~/.local/share/mise/installs` | `mise/installs` |
| `rustup` | `~/.rustup/toolchains` | `rustup/toolchains` |
| `xcode` | `~/Library/Developer/Xcode/iOS DeviceSupport` | `xcode/iOS DeviceSupport` |

```sh
mise -E macos-arm64 -E desktop run --skip-tools builds:setup -- mise --dry-run
mise -E macos-arm64 -E desktop run --skip-tools builds:setup -- mise --migrate
```

Substitute the store name as needed. A run without flags previews the same plan
as `--dry-run`. Keep `--skip-tools` on the mise command so it uses the Python
already installed and skips auto-installing other project tools. Apply the
migrations individually while `~/.builds` is on the
same volume as the original directories. The task preserves both directories
if they already exist. Before applying, exit tools using the relevant store,
quit Xcode and stop any active device debugging for `xcode`. Run the task before copying
`~/.builds` to the SSD if the current data is still on the internal volume.

For custom installs, mise reads `MISE_INSTALLS_DIR` from the environment that
starts it, and Rustup reads `RUSTUP_HOME`. The task handles the default
locations. [mise directories](https://mise.jdx.dev/directories.html) ·
[Rustup environment variables](https://rust-lang.github.io/rustup/environment-variables.html)

The Xcode link applies only to per-user debugging symbols and device support.
Check a physical device with the SSD mounted before relying on the relocation.

### Full Cargo and Rustup homes on the SSD

For a manual relocation, keep the original home paths as symlinks:

| Original path | Destination | Contents |
| --- | --- | --- |
| `~/.cargo` | `~/.builds/cargo` | Rustup executable and proxies, Cargo config, registries, installed commands, and install records |
| `~/.rustup` | `~/.builds/rustup/home` | Rustup settings and downloads, with the existing links to `~/.builds/rustup/toolchains` and `~/.builds/rustup/tmp` |

Stop Cargo, Rustup, and any running Rust language servers before copying.
Check for existing data in the destination first. In particular, both Cargo
roots can contain installed binaries and records in `.crates.toml` and
`.crates2.json`. Preserve both roots if both contain installs until you can
resolve any conflicts. Copy the homes with symlinks intact and verify the
copies before replacing the original paths with links. Keep the originals
until `cargo install --list`, `rustup toolchain list`, and `rustc --version`
work through the new links. Global mise activation puts `~/.builds/cargo/bin`
on `PATH`.

## Go workspace

Bootstrap sets `GOPATH` to `~/.builds/go` in Go's macOS user configuration
while preserving other Go settings. By default, Go downloads modules into
`~/.builds/go/pkg/mod` and `go install` writes executables to
`~/.builds/go/bin`. The global mise configuration adds that bin directory to
`PATH` and lets Go honor a custom `GOBIN`. Projects can still set their own
cache paths. Existing data in `~/go` stays in place.

Apply just the Go workspace settings and check the effective workspace:

```sh
mise -E macos-arm64 -E desktop dot apply \
  '~/Library/Application Support/go/env/gopath' \
  '~/.config/mise/conf.d/go-workspace.toml'
mise exec -- go env GOPATH
```

## iOS Simulator storage

CoreSimulator uses its standard local device directory at
`~/Library/Developer/CoreSimulator/Devices`. It holds installed apps and their
data. Xcode separately manages simulator runtimes, including their mounts
under `/Library/Developer/CoreSimulator/Volumes`.

If a previous setup linked this directory through `~/.builds`, stop any
booted devices and quit Simulator and Xcode. Restore the live device data
to the standard path and check `xcrun simctl list devices`.

## Moving `~/.builds` to an external SSD

Prepare the relocatable stores described above. Quit tools using mise or
Rustup, quit Xcode if it uses the relocated device support directory, and
stop builds and Colima using `~/.builds`. Use an APFS volume with ownership
enabled. Pick a new, unused destination on that volume and an unused backup
path in your home directory. For example, with a volume named `DevSSD`:

```sh
ssd_builds=/Volumes/DevSSD/builds
backup="$HOME/.builds.before-ssd"
test -d "$HOME/.builds" && test ! -L "$HOME/.builds" &&
  test -d /Volumes/DevSSD && test ! -e "$ssd_builds" && test ! -L "$ssd_builds" &&
  test ! -e "$backup" && test ! -L "$backup" &&
  /bin/cp -a "$HOME/.builds" "$ssd_builds" &&
  mv "$HOME/.builds" "$backup" &&
  ln -s "$ssd_builds" "$HOME/.builds"
```

The macOS copy command preserves sparse image holes. Check hard links if
your stores rely on shared inodes.

Verify the stores you moved by running a mise-managed tool, using
`rustup toolchain list` and `rustc --version`, and testing Xcode and Colima as described above. Keep the local backup
until these checks pass. To restore it, stop tools
using the SSD, preserve any new data written there, remove the `~/.builds`
symlink, and rename the backup to `~/.builds`. Mount the SSD before using the
moved stores.

## Expiring generated output

Bootstrap installs `~/.local/bin/builds-gc`, its settings in
`~/.config/builds-gc/config.toml`, and a LaunchAgent (`dev.mise.builds-gc`)
that deletes expired output under `~/.builds` every day at 05:00.

| Store | Deleted when |
| --- | --- |
| `raven`, `odin` entries | unchanged for 1 day; failed `raven builds run` output after 3 days |
| `rust-targets` | unchanged for 7 days |
| `cargo-target`, `swift` | the checkout recorded in `<name>.source` is gone and output is unchanged for 2 days |

If unexpired `raven`, `odin` and `rust-targets` entries exceed 100 GiB, the
oldest go first, but nothing changed within 6 hours. Protected entries do not
count toward this limit. Edit
`dotfiles/.config/builds-gc/config.toml` to change these values.

An entry is always kept while a process uses it, or when it contains
uncommitted changes, stashes, commits that exist nowhere else, unreadable Git
metadata, or release archives. Ignored files do not count as uncommitted, so
keep nothing irreplaceable in ignored paths. Create worktrees outside
`.raven` so they are not treated as disposable. If `~/.builds` is not
mounted, nothing happens.

```sh
builds-gc                              # preview
builds-gc --apply                      # delete now
builds-gc --checkout PATH --apply      # finished with a checkout: clean its Raven and Odin output
```

Run the `--checkout` form before removing a worktree. The last scheduled result,
including entries that need a look, is in `~/.local/state/builds-gc/last-report.txt`;
errors go to `~/Library/Logs/builds-gc.log`. Apply only this feature with:

```sh
mise -E macos-arm64 -E desktop dot apply \
  '~/.config/builds-gc/config.toml' '~/.local/bin/builds-gc'
mise -E macos-arm64 -E desktop bootstrap macos launchd-agents apply
```

macOS may ask once to allow access to files on a removable volume when
`~/.builds` is on an external disk. To stop the schedule, remove its
declaration and run `mise bootstrap services remove builds-gc`.

## Spotlight and Time Machine

`mise.desktop.toml` turns off Spotlight indexing on every mounted volume and
Time Machine's automatic backups. This needs mise 2026.11.16 or later; older
versions refuse to load the profile, so run `brew upgrade mise` first.
Preview, apply and check with:

```sh
mise -E macos-arm64 -E desktop bootstrap macos defaults apply --dry-run
mise -E macos-arm64 -E desktop bootstrap macos defaults apply   # uses sudo
mdutil -as
```

Finder, Mail and Command-Space searches lose file and content results. A volume
mounted later keeps its own state until the next apply. macOS protects the
`mds`, `backupd` and `fseventsd` daemons, so they still exist but have little to do.

The desktop profile installs Raycast and disables both Spotlight keyboard
shortcuts for the current user. Raycast File Search uses its own index.
`~/.rayignore` and `~/.builds/.rayignore` keep generated output out of it, also
when Raycast reaches the folder through the SSD's own path. Mount the SSD before
applying dotfiles.

`mas` finds installed apps through Spotlight, so the App Store packages are in
`mise.appstore.toml`. `./bootstrap` includes them only while indexing is on, as on
a new Mac. To install or update them later:

```sh
sudo mdutil -i on /System/Volumes/Data   # wait until `mas list` shows the apps
mise -E appstore bootstrap packages apply
sudo mdutil -i off /System/Volumes/Data
```

## Repository layout

```text
.miserc.toml                 Default platform and desktop environments
mise.toml                    Shared tools, environment variables, and tasks
mise.macos-arm64.toml        Apple Silicon packages, defaults, and dotfiles
mise.desktop.toml            Desktop GUI applications
mise.appstore.toml           Mac App Store applications
dotfiles/.config/nvim/       Lua and lazy.nvim configuration
assets/wallpapers/           Git-managed desktop wallpaper
agent-user-scope/claude/     Claude Code commands, skills, and Riela package list
agent-user-scope/codex/      Codex skills (including Apple Gateway) and Riela package list
agent-user-scope/cursor/     Cursor CLI configuration and skill
scripts/mise_darwin/         Standard-library Python provisioning commands
tests/                       Python provisioning unit tests
Brewfile.*                   Casks and third-party tap packages
```

`.miserc.toml` enables mise's platform environment detection and selects the
`desktop` environment by default. This repository targets development desktop
Macs only.

The Google Cloud CLI (`gcloud`) depends on the mise-managed Python in
`mise.toml`. Bootstrap installs Python first and passes its interpreter to the
gcloud installer and CLI through `CLOUDSDK_PYTHON`. Run `mise install gcloud`
to retry an interrupted install, then verify it with `mise exec -- gcloud version`.
Authenticate with `gcloud auth login` when needed.

OpenCode is managed by mise in `mise.toml` through `aqua:anomalyco/opencode`.
Run `mise install aqua:anomalyco/opencode` to install it, then
`mise exec -- opencode --version` to verify the installation.

The `pi` coding agent harness is managed by mise in `mise.toml` through the
registry's checksum-verified `aqua:earendil-works/pi` backend. Run
`mise install pi` to install it, then `mise exec -- pi --version` to verify the
installation. Update it with `mise run upgrade-tools`.

Pi keybindings are managed through `dotfiles/.pi/agent/keybindings.json`, linked
by mise to `~/.pi/agent/keybindings.json`. Both Backspace and Ctrl-H delete the
previous character. Apply the link with `mise bootstrap dotfiles apply`, then run
`/reload` in an existing Pi session (or restart Pi). Only the keybindings file
is linked; credentials, settings, and sessions remain user-owned. This uses Pi's
default agent directory; a custom `PI_CODING_AGENT_DIR` needs its own keybindings
configuration.

## mise environments (`-E`)

`-E NAME` tells mise to additionally load `mise.NAME.toml`. This repository
defines the following environments:

| `-E` value | Configuration file | Purpose |
| --- | --- | --- |
| `macos-arm64` | `mise.macos-arm64.toml` | Shared Apple Silicon packages, dotfiles, macOS defaults, and login shell |
| `desktop` | `mise.desktop.toml` | Development desktop packages and GUI applications |
| `appstore` | `mise.appstore.toml` | Mac App Store apps; needs the Spotlight index |

To use Command-Space for Raycast, open Raycast Settings → General, click
Raycast Hotkey, and press Command-Space. If macOS still reserves the shortcut
after bootstrap, log out and back in before assigning it.

Desktop commands use the defaults directly:

```sh
mise bootstrap status --missing

```

The early `.miserc.toml` setting is required because platform and desktop
environments must be selected before `mise.toml` is discovered.

Prefer the wrapper for applying the development desktop:

```text
./bootstrap              -> mise -E macos-arm64 -E desktop bootstrap --yes
```

List profiles or display the mapping at any time:

```sh
./bootstrap --list-profiles
./bootstrap --help
```

From Fish, update everything managed for the Desktop profile with one
command: mise tools, Homebrew formulae and casks, Mac App Store applications,
and installed packages from `tacogips/tap`:

```sh
mupgrade-taco
```

The same non-interactive operation is available directly as a mise task.
`upgrade-all` (and the `mupgrade-all` alias) is kept as an alias of the same
task:

```sh
mise run upgrade-taco
mise run upgrade-all
```

Run an individual update group when needed:

```sh
mise run upgrade-tools
mise run upgrade-packages
mise run upgrade-brew-common
mise run upgrade-brew-desktop
mise run upgrade-tacogips
```

`upgrade-tools` uses mise's normal pruning of unused tool versions.
Desktop bootstrap and `upgrade-taco` finish with `brew cleanup` to remove
outdated Homebrew downloads and old versions.

`upgrade-tacogips` updates only installed formulae and casks from
`tacogips/tap` without a confirmation prompt.

`Brewfile.desktop` declares the `nodetto` diagram/ERD editor cask from
`tacogips/tap`, which also links the `nodetto-cli` command for DDL export and
checks, formatting, and validation of Nodetto JSONL documents. Install it alone,
without applying the rest of the Brewfile, with
`brew install --cask tacogips/tap/nodetto`; `upgrade-tacogips` keeps it current.

The desktop profile also declares `apple-gateway` as a latest-version bootstrap
package. Update it alone without touching other packages with
`mise run upgrade-apple-gateway`. This uses Homebrew directly because mise's
bootstrap updater does not upgrade this unbottled Formula on the current host.

Google gateways use the latest releases from `tacogips/tap`. The common profile
installs `google-calendar-gateway`, which provides separate reader and writer
commands; the retired `calendar-gateway` package is no longer declared. The
desktop Brewfile includes all five Gmail roles, Docs/Sheets/Drive, Analytics,
Marketing, Document OCR, and Service gateways.

The desktop mise profile installs the Cyberduck app and its `duck` CLI for SFTP
transfers. To install just these packages, run
`mise -E macos-arm64 -E desktop bootstrap packages apply --yes brew-cask:cyberduck brew:duck`.

The desktop Brewfile installs Gemini for Mac through the `google-gemini` cask.
Gemini requires Apple Silicon and macOS 15 or later. Open Gemini from
Applications and sign in with your Google Account to finish setup. See the
[Gemini for Mac setup guide](https://support.google.com/gemini/answer/17011627).

Desktop bootstrap installs the Homebrew `tailscale` formula through mise's
`brew:tailscale` package backend. It provides `tailscale` and the
`tailscaled` daemon with Tailscale SSH server support. Bootstrap uses sudo
to register the Homebrew service with launchd so it starts at boot. For a device
already connected through the daemon, bootstrap enables Tailscale SSH while
preserving its other Tailscale settings.

If this Mac uses the GUI app, migrate at the console or with another way to
reach the Mac. Disconnect and quit Tailscale, uninstall the GUI app, and
reboot before starting the system daemon. For the Homebrew cask, run
`brew uninstall --cask tailscale-app` without `--zap`. For an App Store or
manually installed GUI app, follow the
[macOS variant switching instructions](https://tailscale.com/docs/concepts/macos-variants).
Bootstrap defers service setup while the GUI app is installed. It backs up
the old repository-managed CLI launcher as
`~/.local/bin/tailscale.mise-darwin-backup` when switching to the formula.
Any old GUI preferences and authentication data are left in place.

Preview or rerun Tailscale setup independently of desktop bootstrap.

```sh
mise -E macos-arm64 -E desktop run tailscale:setup -- --dry-run
mise -E macos-arm64 -E desktop run tailscale:setup
```

Sign in on the Mac and enable Tailscale SSH if this daemon has never been
enrolled. The browser sign-in may register the Mac as a new tailnet device.

```sh
sudo /opt/homebrew/bin/tailscale up --ssh
tailscale status
```

Allow the client to reach the Mac on port 22 in the tailnet network policy
and add a Tailscale SSH rule for the source identity and destination user.
From a tailnet client, connect with `ssh user@hostname` using the Mac's
MagicDNS name. macOS Remote Login is unnecessary for Tailscale SSH.
`mise -E macos-arm64 -E desktop run verify` checks the Homebrew CLI, system
daemon, and local SSH setting.
[Configure Tailscale SSH access](https://tailscale.com/docs/features/tailscale-ssh)

Use `$google-service-gateway-oauth-setup` in Codex for Google gateway authentication
setup. It uses Service gateway for projects, API enablement, and local client
import, with Google Auth Platform Console registration for Desktop/Web clients.

Homebrew formulae and casks that are not declared in this repository stay
installed until you clean them up. Preview extras first, then uninstall only
after reviewing the exact list. Other projects' `mise.toml` `brew:` packages
are not kept; re-enter those projects to reinstall them. Mac App Store apps
and mise `[tools]` versions are not removed.

```sh
mise run brew:cleanup -- --dry-run
mise run brew:cleanup -- --confirm
```

The keep-set is the union of `brew:` packages in `mise.macos-arm64.toml` and
`mise.desktop.toml` with `Brewfile.common` and `Brewfile.desktop`. Homebrew
dependencies of those packages are retained. Extra taps are listed after
packages. The command refuses to run unless `--dry-run` or `--confirm` is
passed. Mac App Store apps are left installed.

## Temporary packages

Run the latest official qFlipper release without copying it into
`/Applications`:

```sh
mise run shell -- qflipper
```

The task first searches mise's registry. When the name is not present there, it
queries the Homebrew Cask API and verifies the Cask's published SHA-256. DMGs
are stored under mise's cache root and extracted with macOS system tool
`/usr/bin/hdiutil`; its presence and executable permission are checked before
use. Ordinary mise tools are installed with `mise install-into`.
The extracted application is reused from `/tmp/qflipper-<sha256-prefix>` while
that directory exists. The temporary HTTP download cache is pruned after 30
days without reuse. No Fish alias is installed for qFlipper.

Unprefixed names search mise first and Homebrew Cask second. Prefix a name to
select one resolver explicitly:

```sh
mise run shell -- brew-cask:qflipper
mise run shell -- mise:ripgrep
```

For a Cask app, `shell` launches the temporary `.app`. For a mise CLI tool it
starts `$SHELL` with the tool's executable directories prepended to `PATH`.
Pass a command after another `--` to run it directly instead:

```sh
mise run shell -- mise:ripgrep -- rg --version
```

The same temporary installer can run another checksum-pinned HTTPS artifact:

```sh
mise run temp-install -- \
  --name example \
  --version 1.2.3 \
  --url https://example.com/example-1.2.3.tar.gz \
  --sha256 0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef \
  --executable bin/example \
  --bin-path bin \
  --format auto \
  -- --help
```

The managed destination is `/tmp/<name>-<sha256-prefix>`. Existing paths are
reused only when their ownership marker and artifact identity (name, URL, and
SHA-256) match; an unrelated path is never overwritten. Add `--dry-run` before
the final `--` to inspect the destination and command without installing or
launching the tool. Use `--install-only` to install and print the executable
path without launching it.
Fish aliases for mise itself and the upgrade tasks are kept separately in
`dotfiles/.config/fish/conf.d/mise-aliases.fish`. mise's generated completions
are loaded lazily from `dotfiles/.config/fish/completions/mise.fish`, so
subcommands and configured tasks are suggested for commands such as
`mise run` without adding work to shell startup.
The `co` Fish function starts Codex with GPT-6.2 Sol and medium reasoning.
The `pic` Fish function starts Pi with `--provider openai --model gpt-6.2-sol`
and forwards additional arguments.
The desktop Brewfile installs Antigravity CLI (`agy`). In Fish, `ag` starts it
with Gemini 4 Neon (Medium), auto-approves tool requests, and forwards additional
arguments. Antigravity CLI keybindings are managed through
`dotfiles/.gemini/antigravity-cli/keybindings.json`, linked by mise to
`~/.gemini/antigravity-cli/keybindings.json`. `Ctrl-P` and `Ctrl-N` are added to
`navigation.up` and `navigation.down`, so they move through prompt history and
list selections alongside the arrow keys. The file holds the full binding set
because the CLI rewrites it with every action on load; run `/keybindings` in
`agy` to list the effective bindings.

The desktop Brewfile installs Grok Build (`grok`) and Meta Muse Code (`muse`)
through Homebrew. Run either command in a project directory and follow the
first-run sign-in prompts.

The desktop Brewfile also installs Kiro CLI, with the Fish alias `kiro` for
`kiro-cli`. Sign in with `kiro-cli login`, then run `kr` to start Amazon Ergo
1.0 in yolo mode. The function reads the model ID from your Kiro account's model
list, trusts all tools for the session, and forwards additional chat arguments.
The managed `~/.kiro/settings/permissions.yaml` uses a `rules` entry with
`capability: all` and `effect: allow`. The `chat.disableTrustAllConfirmation`
setting skips startup confirmation. Explicit deny rules and Kiro's built-in
security invariants still apply. Amazon Ergo is available to eligible accounts during the
[Kiro preview](https://kiro.dev/changelog/models/amazon-ergo-preview/).
Reload existing Fish shells with `source ~/.config/fish/conf.d/shared-aliases.fish`.

Fish automatically routes a Herdr terminal after changing directories anywhere.
Inside a Git checkout, the checkout root's basename selects the Space;
subdirectories use the same Space. Outside Git (or when Git is unavailable), the
current directory's basename selects the Space. A missing Space is created by
moving the running terminal. Split tabs
and duplicate Space labels are skipped. Moving the last pane out of a Space may
close the empty source Space, and the destination gets a new tab label.
The hook in `dotfiles/.config/fish/conf.d/herdr-auto-space.fish` needs no plugin
or watcher. It prefers the system or Homebrew jq so untrusted mise projects
can still route tabs. It silently does nothing outside Herdr, when Herdr or jq is
unavailable, or when an API call fails. Set `HERDR_AUTO_SPACE_DISABLE=1` to opt out.
After applying dotfiles, reload existing Fish shells with
`source ~/.config/fish/conf.d/herdr-auto-space.fish`. Stop any previously enabled
auto-space plugin watcher before using the Fish hook.

## Set up a clean Mac

This repository targets Apple Silicon Macs with Homebrew installed under
`/opt/homebrew`.

First install the Xcode Command Line Tools. Wait for the installation dialog to
finish before continuing.

```sh
xcode-select --install
```

Run the [official Homebrew installer](https://docs.brew.sh/Installation), then
make Homebrew available in the current zsh session and future login sessions.

```sh
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
echo 'eval "$(/opt/homebrew/bin/brew shellenv)"' >> ~/.zprofile
eval "$(/opt/homebrew/bin/brew shellenv)"
```

Install Git and mise. Homebrew is the
[recommended mise installation method on macOS](https://mise.jdx.dev/installing-mise.html).

```sh
brew install git mise
git --version
mise --version
```

Clone this public repository and apply the desktop configuration. Bootstrap may ask
for the macOS password when changing system settings or the login shell. Sign in
to the App Store first if Mac App Store applications should be installed.

```sh
mkdir -p ~/gits/tacogips
git clone https://github.com/tacogips/mise-darwin.git ~/gits/tacogips/mise-darwin
cd ~/gits/tacogips/mise-darwin
mise trust
./bootstrap
```

When bootstrap finishes, open a new Terminal window so the Homebrew Fish login
shell is active, then verify the complete configuration.

```sh
cd ~/gits/tacogips/mise-darwin
mise -E macos-arm64 -E desktop run verify
```

## Bootstrap an existing Mac

If Homebrew and mise are already installed, run:

```sh
mkdir -p ~/gits/tacogips
git clone https://github.com/tacogips/mise-darwin.git ~/gits/tacogips/mise-darwin
cd ~/gits/tacogips/mise-darwin
mise trust
./bootstrap
```

Preview changes or inspect missing resources without applying them:

```sh
mise -E macos-arm64 -E desktop bootstrap --dry-run
mise -E macos-arm64 -E desktop bootstrap status --missing
```

Bootstrap stops instead of overwriting conflicting Home Manager links or local
files. Inspect and back up those paths before explicitly allowing replacement:

```sh
mise -E macos-arm64 -E desktop bootstrap --yes --force-dotfiles
```

## Neovim

The Neovim configuration translates the previous NVF setup into the layered
layout used by `dotfile_nvim`:

```text
dotfiles/.config/nvim/
├── init.lua
├── ftplugin/
└── lua/taco/
    ├── core/       Options, keymaps, and autocommands
    └── plugins/    Editor, UI, LSP, and completion plugins
```

The first Neovim launch installs `lazy.nvim`. mise tools and bootstrap Homebrew
packages provide language servers, formatters, and supporting CLI tools. Commit
`lazy-lock.json` after reviewing the generated plugin lock.

Update Neovim plugins and Tree-sitter parsers through the shared mise entry
point, then review and commit the resulting `lazy-lock.json` changes:

```sh
mise run nvim:update
```

Yazi openers use the Yazi 26.9+ `%s` file placeholders. Text files open in
Neovim with the file’s parent directory as its working directory; binary files
use the macOS default application.

Yazi Git plugins are pinned in `package.toml`, and their pinned contents are
checked into the managed dotfiles. Sora colors are shared by Neovim, Ghostty,
Herdr, LazyGit, Yazi, bat/Delta, fzf, and eza. The Karabiner config
includes the migrated ANSI/Kana symbol mappings and maps Shift+Space to Tab
across input sources. Desktop bootstrap applies the Git-managed Sora sea image
to every macOS desktop.

Ghostty disables desktop notifications from terminal programs (OSC 9 and
777). Background sessions can still show status in Herdr without posting
macOS banners through Ghostty. Reload with `Cmd+Shift+,` after editing
`dotfiles/.config/ghostty/config`.

Ghostty ignores Cmd+T to prevent accidental tab creation. It forwards Cmd+W
to Herdr using the Kitty keyboard protocol (`csi:119;9u`). Herdr maps it to
`close_tab` and asks for confirmation before closing the active tab. Reload
Ghostty's configuration with Cmd+Shift+, after changing these bindings.

## Lean 4 development

Bootstrap installs Homebrew's `elan-init` formula, which provides `elan` and
the `lean` and `lake` shims. Elan downloads the version specified by each
project's `lean-toolchain` on first use. Lake handles builds and project
dependencies. [Lean toolchain documentation](https://lean-lang.org/doc/reference/latest/Build-Tools-and-Distribution/Managing-Toolchains-with-Elan/)

To start a proof library, use the stable toolchain to create the project:

```sh
lake +leanprover/lean4:stable new ProofDemo lib
cd ProofDemo
lake build
nvim ProofDemo/Basic.lean
```

In Neovim, `lean.nvim` shows the current proof goals and diagnostics in the
Infoview. Use `:LeanInfoviewToggle` to show or hide it. Run `lake build`
from the project root to check the whole project. [lean.nvim documentation](https://github.com/Julian/lean.nvim)

For a project that uses Mathlib, choose the `math` template in place of
`lib` and run `lake exe cache get` in the project before building.
[Lake's Mathlib setup](https://github.com/leanprover/lean4/tree/master/src/lake#adding-dependencies)

## AI agent user scope and Riela

The Fish command `clo` starts Claude Opus 5.6 with medium effort. `cl` starts
Claude Sonnet 5.6 with high effort. Both set `CLAUDE_CODE_EFFORT_LEVEL` for the
launched process.

Bootstrap merges `dotfiles/.codex/config.toml` into `~/.codex/config.toml`
using mise's declarative TOML merge (mise 2026.10.5 or newer). This sets the
default Codex model to `gpt-6-luna` while preserving unrelated settings,
including MCP servers, reasoning effort, profiles, and comments. To apply
only this setting, run:

```sh
mise -E macos-arm64 -E desktop dot apply '~/.codex/config.toml/model'
```

Bootstrap merges `dotfiles/.cargo/config.toml` into `~/.cargo/config.toml`,
preserving unrelated Cargo settings. It sets `build.build-dir` to
`.builds/rust-targets/{workspace-path-hash}`, which Cargo resolves from the
parent of `~/.cargo`, so every Rust workspace and each Git worktree writes its
intermediate artifacts to its own `~/.builds/rust-targets/<hash>/` directory.
Final binaries are still uplifted to the project's `./target`. `cargo clean`
in a workspace also removes its build directory. To move build artifacts to an
external disk, replace `~/.builds` with a symlink while no build is running.

`cargo install` uses `~/.builds/cargo` as its default installation root, and
global mise activation adds `~/.builds/cargo/bin` to `PATH`. Cargo keeps its
metadata for new installs in the same root. Existing installs in
`~/.cargo/bin` stay in place. Apply just the Cargo storage and PATH settings:

```sh
mise -E macos-arm64 -E desktop dot apply \
  '~/.cargo/config.toml/storage' \
  '~/.config/mise/conf.d/cargo-install.toml'
```

Bootstrap merges `build.build-dir` into `~/.config/raven/config.toml` while
preserving unrelated keys. Raven links each checkout's `.raven` to
`~/.builds/raven/{workspace-name}-{workspace-path-hash}`. The hash uses the
first 16 hex digits of SHA-256 of the canonical checkout path. A process
can override the parent with `RAVEN_BUILD_ROOT`. To apply just this setting,
run `mise -E macos-arm64 -E desktop bootstrap dotfiles apply '~/.config/raven/config.toml/storage'`.
Check the destination in a project with `raven builds path`. Existing local
output stays in place until you run `raven builds migrate` with all jobs idle.

The same file sets `veil.home` to `~/.builds/veil`, one Veil installation for all
projects (about 5 GB plus its cache). Run `raven veil install` once per machine;
`raven veil install --check` must report `ready`. `builds-gc` does not touch this
folder. Do not set `RAVEN_VEIL_HOME` in projects, because it takes precedence.

Global mise activation defaults `ODIN_BUILD_ROOT` to `~/.builds/odin` and
respects an explicit override. Projects using the `ign-template/odin-v1`
build wrapper put outputs in `<package>-<hash>/` under that root. The hash
is the first 12 hexadecimal digits of SHA-256 of the resolved absolute
package path. Private `run-*` directories live directly in that directory
and are removed when the compiler exits. Only the wrapper sets the temporary
directory for its children. Other tools keep their normal temporary paths.

Apply only the Odin setting with the following command.

```sh
mise -E macos-arm64 -E desktop dot apply '~/.config/mise/conf.d/odin-build.toml'
```

Bootstrap installs the `runway-api` CLI in `~/.local/bin`, a user-scope `uv`
runtime, and FFmpeg for media finishing. The CLI calls Runway's Developer API
directly from any directory; it does not use MCP. See [Runway CLI setup](docs/runway.md)
for API credentials, generation requests, task polling, and downloads.

Bootstrap merges `agent-user-scope/claude/settings.json` into
`~/.claude/settings.json`, preserving unrelated preferences. Claude Code's
commit and PR attribution and session links are disabled through the
`attribution` JSON setting. Invalid existing JSON is reported without overwriting it.

User-scope skills are managed only by this repository and are kept separate
per agent. `agent-user-scope/claude/skills/` becomes `~/.claude/skills/` and
`agent-user-scope/codex/skills/` becomes `~/.codex/skills/`; a skill both agents
need (for example `wrike-via-gateway`) has a copy in each tree. No skill is
placed in `~/.agents/skills/`. Riela packages are listed per agent in
`agent-user-scope/claude/riela-packages.txt` and
`agent-user-scope/codex/riela-packages.txt`, and only the matching
`skills/claude/` or `skills/codex/` directory of each listed package is
installed for that agent. When two listed packages ship the same skill, the
later entry wins; a package may never shadow a skill defined in this repository.

Every bootstrap refreshes skills by clearing `~/.claude/skills/` and
`~/.codex/skills/` (agent-owned entries are kept: dot-prefixed ones such as
Codex's bundled `.system` skills, and Claude Code's account-synced `synced`
store), deleting `~/.agents/skills/`, and recreating only the skills
defined above. Skills installed by hand or by other tools do not survive a
refresh; add them to `agent-user-scope/` instead. `agent-user-scope/` also holds
the Claude commands and Cursor CLI configuration.

The `disk-cleanup` skill covers Rust targets, SwiftPM/Xcode compilation outputs,
package caches, and container build storage. It preserves source, active builds,
release archives, and persistent volumes, and verifies reclaimed host space.

The Codex `verification-scratch-cleanup` skill manages disposable build and
test directories from creation through cleanup at the end of a verification run.

Desktop bootstrap installs missing Brewfile packages. Use
`mise run upgrade-brew-desktop` to upgrade them. The desktop editor cask is
`grok-build-app`.
Riela resolves managed user packages and their dependencies from the local
`riela-packages` checkout.

The `cursor-agent` CLI is owned by the `cursor-cli` Homebrew cask in
`Brewfile.desktop`, so `mise run upgrade-brew-desktop` updates it. Cursor's own
`install.sh` installs a self-updating copy under `~/.local/share/cursor-agent`
and links it into `~/.local/bin`, which shadows the cask because `~/.local/bin`
precedes `/opt/homebrew/bin` on `PATH`. Do not run that installer; `verify`
fails the `cursor-agent (Homebrew-managed)` check when a shadowing copy
reappears, and the fix is to delete `~/.local/bin/cursor-agent`,
`~/.local/bin/agent`, `~/.local/bin/cursor`, and `~/.local/share/cursor-agent`.

Codex keeps only `user-skill-router` implicitly visible. Detailed user skills
remain explicitly invocable and are loaded lazily through the router, avoiding
the 2% skill-metadata context limit without removing functionality. Bootstrap
derives the Codex, Claude Code, and Cursor roots from one home-directory
path model instead of maintaining repeated absolute paths.

On desktop hosts, bootstrap installs the Riela application and all user-scope
workflow packages listed in either agent's `riela-packages.txt`. If
the public `tacogips/riela-packages` checkout is absent, the installer clones it
under the standard checkout root. Later runs fast-forward that checkout once
(regular Git checkouts and worktrees are supported),
then use `riela package update --source` for installed packages and
`riela package install --overwrite --source` for missing ones; the skill refresh
then rebuilds the agent skill roots from the installed packages. Set `RIELA_PACKAGES_CHECKOUT`
to use a locally managed checkout without pulling it, and set
`RIELA_GIT_EXECUTABLE` when Git is not on `PATH`. No default Riela registry or
`package registry sync` command is needed. The `fable-astra-design-plan-review-loop`
package installs its Fable 5 / GPT-6 Astra design and implementation-plan
review workflow with skills for both Claude Code and Codex (medium effort).

The Sonnet implementation variants `gemini-neon-claude-sonnet-design-and-implement-review-loop`
and `fable-claude-sonnet-design-and-implement-review-loop` inherit the
Gemini Neon/Terra workflow. Both use Claude Sonnet 5.5 for implementation.

The Codex and Claude Code design-and-implement loops, both Sonnet variants, Gemini Neon/Terra,
Opus/Terra and Neon/Opus/Terra optimization workflows ask agents to simulate
invariants with Quint and check proofs with Lean 4 during design and after
implementation. Fable/Astra checks the design and records replay instructions
for implementation. Each unavailable tool is skipped separately with a reason.
A failed check requires revision. These prompts do not install toolchains.

Claude Code uses the
`opus-terra-design-and-implement-review-loop` skill: Opus 5.5 designs, writes
Terra-ready implementation plans, runs every review gate and the final
integration review, and returns implementation findings to the owning Terra
implementer for correction,
while Codex GPT-6.1 Terra (medium effort) implements every
dependency-ready plan in unbounded fanout. It replaces the former
`opus-luna-design-and-implement-review-loop`, `fable-and-improve`,
`fable-and-improve-codex` and `fable-and-improve-opus`
user packages; bootstrap uninstalls those packages and their lock entries, and
the skill refresh drops their skills. Codex uses
`codex-design-and-implement-review-loop`, with GPT-6 Astra handling design,
design review, implementation-plan creation, and implementation-plan review;
GPT-6 Sol handling implementation; and GPT-6 Astra handling test-integrity,
independent, and adversarial review. The compact 18-step graph integrates
author self-checks into design, planning, and implementation, and combines
implementation-plan completion verification with commit preparation while
retaining the independent review gates.
Before invoking the
Riela CLI installed by the desktop cask, bootstrap removes its quarantine
attribute only when present; this prevents a signed CLI update from stalling in
the macOS loader.

GitHub HTTPS authentication uses the `GITHUB_TOKEN` credential helper. Fish
provides `gh-token-export`, `gh-token-save-shared`, `gh-token-refresh`,
`gh-token-reset`, and `gh-clone`. Bootstrap installs or updates Herdr's
built-in Claude and Codex hooks
under each agent's home configuration while preserving their other settings.

Fish provides `sftp-mount` and `sftp-umount` for mounting a remote SFTP
directory as a local filesystem through `rclone nfsmount`, which uses the macOS
NFS client and needs neither macFUSE nor a kernel extension. Connection settings
come from Kinko and are injected only into the rclone process with
`kinko exec --env`:

```sh
kinko set-key SFTP_MOUNT_HOST --shared          # required
kinko set-key SFTP_MOUNT_USER --shared          # required
kinko set-key SFTP_MOUNT_REMOTE_PATH --shared   # optional, default remote home
kinko set-key SFTP_MOUNT_PORT --shared          # optional, default 22
kinko set-key SFTP_MOUNT_KEY_FILE --shared      # optional; otherwise ssh-agent
kinko set-key SFTP_MOUNT_PASSWORD --shared      # optional password auth
kinko set-key SFTP_MOUNT_LOCAL_PATH --shared    # optional, default ~/remote
sftp-mount            # daemonized; -f foreground, -m mount point, -p Kinko profile
sftp-umount
```

The server host key must already be in `~/.ssh/known_hosts`. Use a separate
Kinko profile (`-p`) per server. Arguments after `--` go to rclone.
`sftp-mount` disables rclone's remote modification-time updates because SFTP
servers such as SFTPGo commonly deny `SETSTAT`, which would otherwise make every
cached upload fail; uploaded files carry the server's write time.

The Fish prompt shows the short hostname before the current directory.
For tracked changes, the Fish prompt shows added line totals in green and
deleted line totals in red next to the branch.

## Provisioning implementation

mise owns declarative packages, tools, dotfiles, defaults, and desktop
composition. Custom convergence is implemented as a standard-library Python
package under `scripts/mise_darwin/`; it covers agent assets, Herdr and Riela
integration, Docker configuration, AeroSpace display-topology workspace
assignment, verification, guarded Nix removal, and guarded Homebrew cleanup. On
the desktop profile, workspaces 1 and 2 follow the first two external displays
while workspace 9 follows the built-in display; a single external display owns
both workspaces 1 and 2. Run its unit tests with:

```sh
mise run test
```

Only the clean-machine `bootstrap` wrapper and the pre-package Homebrew conflict
hook remain as POSIX shell because both can run before mise installs Python.

## Verification and Nix removal

Verify the migrated setup from a new shell:

```sh
mise -E macos-arm64 -E desktop run verify
```

Only remove Nix after verification succeeds. Preview the destructive operation
first:

```sh
mise run nix:uninstall -- --confirm --dry-run
```

Then run the uninstall task:

```sh
mise run nix:uninstall -- --confirm
```

The task first removes nix-darwin. It uses the Determinate uninstaller when
available and otherwise follows the
[official legacy macOS multi-user uninstall procedure](https://nix.dev/manual/nix/stable/installation/uninstall#macos).
The legacy path verifies the APFS `/nix` volume, login shell, and user-scope
links before making changes. Modified system files are backed up under
`/var/backups/mise-darwin-nix-uninstall-*`.

Nix removal is irreversible. Keep the former configuration repository only as
a migration reference until this repository passes verification.

## Current boundaries

- mise bootstrap converges sequentially and does not provide nix-darwin atomic
  switches or generation rollback.
- mise manages formulae and the Cyberduck cask directly. Homebrew Bundle handles
  the remaining casks and third-party taps without API metadata, avoiding
  conflicts with existing cask receipts.
- Mac App Store installation may require an Apple Account. Xcode may require a
  first launch and license acceptance.
- Add a dedicated, reviewable task and plist when a system LaunchDaemon becomes
  necessary.

## Go verifier security baseline

The shared tool configuration pins Go 1.27.3 for CVE-2026-111943.
Run the normal mise tool installation to select this compiler consistently.
Existing compiled tools need to be rebuilt separately to incorporate its verifier.

## Runway CLI

The Apple Silicon bootstrap installs `tacogips/tap/runwayml-cli` from the managed Homebrew tap. Use `runwayml-cli auth login` for browser OAuth, then `runwayml-cli mcp call whoami` to verify access. The standalone Go binary needs no Python runtime. Developer API keys are optional and used for REST API testing.
