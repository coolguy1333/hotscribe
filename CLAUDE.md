# Notes for Claude

## CI runs on the owner's homelab runner, not on GitHub-hosted runners

The owner wants **everything** that can run on the homelab runner to run there, release builds included.
Don't add or bring back jobs on GitHub-hosted runners (`ubuntu-*`, `windows-*`, `macos-*`).

- Every job: `runs-on: ${{ github.event.pull_request.head.repo.fork && 'ubuntu-latest' || fromJSON('["self-hosted","homelab"]') }}`
  (PRs from forks fall back to GitHub's runner so outside code never runs in the homelab; use the job's
  old label, e.g. `windows-latest`, as the fallback).
- The runner is CT 220 (`gh-runner`) on the Proxmox host HELP: Debian 13, internet-only firewall. It behaves
  like `ubuntu-latest`: passwordless `sudo`/`apt-get`, Docker, `gh`, `jq`, `shellcheck`, Playwright's browser
  libraries, and `actions/setup-node`, `actions/setup-python` (3.11–3.13, from the runner's tool cache) and
  `astral-sh/setup-uv` all work.
- **Windows builds** (e.g. PyInstaller `.exe`): `wine-run '<commands>'` runs them under Wine with Windows
  CPython 3.12: `winpython -m pip install …`, `winpyinstaller …`, `xwine some.exe` (virtual display). Use
  `shell: bash` for that step.
- **Another distro or an older glibc**: `in-container ubuntu:22.04 '<commands>'` runs them in a throwaway
  container with the checkout at `/src` and gives the files back to the runner user afterwards.
- Jobs from all repos share one machine and the runner keeps its workspace between jobs: don't hard-code
  ports or container names another repo might use (derive them from `$RUNNER_SLOT` if needed), use
  `$RUNNER_TEMP` instead of fixed `/tmp` paths, and leave nothing root-owned in the workspace.
- Each repo gets its runner automatically (new repos get one within an hour; archived repos lose theirs).

## Code layout and rules

- `bin/hotscribe-stream` (dictation) stays **standard library only**, and dictation must work without the tray,
  PySide6 or any config change. The setting rules (defaults, minimums, legacy `G4_` names, quoting) live once in
  `lib/hotscribe_common.py`, which the stream, `bin/hotscribe-tray` and the tests import; `bin/hotscribe-server` repeats
  the port/threads/model checks in bash and `tests/test_tray.py` checks both agree.
- The `config.env` template exists only in `install.sh` (`write_config`); the Settings window runs
  `install.sh --write-config` when the file is missing. `hotscribe_common.DEFAULTS` must match it (tested).
- Adding a setting touches: `load_config`/`validate`/`DEFAULTS` in `lib/`, the template in `install.sh`,
  `hotscribe-server` if whisper uses it, the Settings form in `bin/hotscribe-tray`, and the README settings table.
- New shipped files go in `packaging/build-release.sh` (`contents`, `required`, `executables`), the PKGBUILD's
  `package()` and the `pkgbuild` CI job's file checks.
- `install.sh` refuses to run as root, so tests that run it skip as root; CI's test job runs as the runner user. In a
  root-only sandbox, run the tests with `unshare --user --map-user=1000 python3 -m unittest discover -s tests`.
- CI sets `HOTSCRIBE_REQUIRE_PYSIDE6=1` so the Qt smoke tests fail instead of skipping; the `tray-distros` job checks
  the distro PySide6 package names that README.md and `install.sh` give.
- When merging a PR, use a merge-commit message that is not itself a conventional commit (e.g. "Merge pull request #N
  from …"): release-please also parses merge commits, and repeating a `feat:` title there lists the change twice.
