# Migration status

Source: `tacogips/nix/nixos/darwin` and its shared Home Manager modules.

## Migrated

- Versioned Go, Rust, Python, Node, Bun, and Zig toolchains
- Common CLI packages and Neovim LSP/formatter dependencies
- Desktop Homebrew formulae, casks, private taps, and Mac App Store apps
- Fish activation, environment variables, common aliases/functions, and Kinko shared-secret import
- Git identity, GitHub HTTPS URL conversion, token credential helper, and Delta integration
- Ghostty, Herdr, AeroSpace, full ANSI/Kana Karabiner mapping, LazyGit, LazyDocker, Jujutsu/Delta, and Yazi configuration
  The US keyboard rules use the kana layer for both Apple Kana and
  Konbu（かな）. Keep the two source IDs together in both the ANSI exclusions
  and the kana mappings. Otherwise the ANSI rule changes the dakuten key
  `[` to the handakuten key `]`. Konbu（ローマ字） stays on the ANSI layer.
  In either kana source, Shift+/ sends Option+Shift+/ for ？ and Option+/
  sends Shift+/ for ・. Plain / still types め. Konbu needs a build that
  supports the Apple Kana Option+Shift+/ chord. Older builds can produce
  ¿ instead. The desktop profile links the Karabiner configuration and
  does not install Konbu.
  The shortcut uses the right Option key: Ghostty is set to
  `macos-option-as-alt = left`, so a left Option never reaches the input
  method there.
- In Konbu kana, `Shift+'` sends Option+Shift+', which Konbu types as `"`.
  Option+Shift+2 is taken by AeroSpace (`workspace 2`).
  Shift+backquote still types ヶ.
- In Konbu kana, `Shift+\` sends Option+Shift+[, so that Konbu can tell `|` from
  `{`. Both still type 「.
- Git-managed Sora sea wallpaper with desktop-wide macOS convergence
- macOS keyboard, trackpad, Finder, Dock, Safari, and control-center defaults
- Xcode selection and host toolchain environment
- Docker CLI plugin paths, Podman helper, Chilla signing workaround, and retired Codex/tmux links
- Hierarchical Neovim Lua configuration with lazy.nvim, LSP, completion, formatting, Telescope, Yazi, and filetype modules
- Pinned Yazi Git plugin, Sora theme, git-diff tree, enter-directory behavior, and custom keymap
- Apple Gateway, Calendar, Clock, Mail, Notes, Notifications, Reminders, and Schedule user skills
- Claude user commands, Claude/Codex shared user skills, and Cursor CLI settings
- Riela desktop CLI/App and all declared user-scope development workflow/skill packages
- GitHub token lifecycle Fish functions and the commit/push credential safety skill
- Profile dry-runs, verification task, lockfile, and guarded Nix uninstall task
- Determinate and official legacy macOS multi-user Nix uninstall paths with APFS and symlink preflight checks
- Standard-library Python provisioning and verification, leaving shell only at the pre-Python bootstrap boundary

## Retired desktop apps

The desktop profile no longer installs Claude Desktop. On an existing Mac,
`brew uninstall --cask claude` removes the app and preserves its local data.

## Follow-up before deleting `tacogips/nix`

- Run Neovim once, review the generated `lazy-lock.json`, and commit it.
- Apply and verify both physical hosts. Only then run `mise run nix:uninstall -- --confirm` on each host.

On desktops that previously installed Peekaboo through this repository, remove
the installed Peekaboo formula, the `peekaboo` server entry in
`~/.cursor/mcp.json`, and the former managed `~/.cursor/skills/peekaboo` skill
if they are still present. Preserve other entries in the MCP configuration.

The old Nix garbage-collector LaunchDaemon is intentionally not recreated. It
is removed with Nix and has no purpose after migration.
