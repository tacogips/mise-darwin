---
name: verification-scratch-cleanup
description: Manage disposable build and test directories during verification, including parallel Cargo checks with CARGO_TARGET_DIR under /tmp or TMPDIR. Use when creating isolated verification outputs or finishing a run that created them.
---

# Verification Scratch Cleanup

- Create a unique directory with `mktemp -d` under `${TMPDIR:-/tmp}` when verification needs disposable output. Record its exact path. Put any run-specific Cargo target, build directory, or tool cache beneath it.
- Give each parallel worker its own directory and make the creator responsible for cleanup. If workers share one run-owned directory, the coordinator cleans it after all consumers have exited.
- Install cleanup as soon as the directory is created. Remove the exact run-owned directory after the final check, including failure and cancellation, once its processes have exited. Save required logs or test evidence to the project's evidence location before cleanup. Stop and wait for any background workers before removing their output.
- Limit deletion to directories created for this run. Preserve pre-existing paths, shared caches, and other workers' directories. If an interruption prevents cleanup, report the exact leftover path so it can be removed after confirming the run has stopped.

For foreground Cargo verification in Bash, keep creation and cleanup in the
same invocation. Use the normal project task in place of `mise run check` if
another verification command applies.

```bash
(
  verification_dir=$(mktemp -d "${TMPDIR:-/tmp}/verification.XXXXXXXX") || exit 1
  trap '
    verification_status=$?
    if ! rm -rf -- "$verification_dir" && [ "$verification_status" -eq 0 ]; then
      verification_status=1
    fi
    exit "$verification_status"
  ' EXIT
  trap 'exit 129' HUP
  trap 'exit 130' INT
  trap 'exit 143' TERM
  CARGO_TARGET_DIR="$verification_dir/target" mise run check
)
```
