# Contributing

Thanks for helping. afield is small on purpose: one stdlib-only Python file (`bin/afield`),
the contract tests (`lib/afield_contracts.py`), systemd units and two test files.

Before a pull request:

```
python3 -I tests/test_afield.py
python3 -I tests/test_contracts.py
afield doctor            # on a machine where afield runs
```

- **Decisions are pure functions** at the top of `bin/afield`, each with a test. Keep side effects
  (systemctl, tmux, files, the API) in the thin layer below them.
- **Relying on something new in Claude Code, Even Terminal, tmux or systemd** (a field, flag, file,
  on-screen text, API)? Add a contract: a check in `lib/afield_contracts.py`, a test that feeds it a broken
  fake, a `### ID` section in `CONTRACTS.md`, and a `# contract: ID` comment where the code relies on
  it. The tests fail if one of those is missing.
- **A contract broke after an update?** Follow the playbook in `CONTRACTS.md`. Fix afield, not the
  check, unless the check itself was wrong; then `afield doctor --update-snapshot` and commit
  `contracts/snapshot.json`.
- **New settings** go in `CONFIG_DEFAULTS` with a safe default, a test, and a row in the table in `docs/configuration.md`.
- No new dependencies: it must run with the system Python 3.10+.
- Add a line under "Unreleased" in `CHANGELOG.md`.

## Repository layout

```
bin/afield                        the CLI and supervisor (Python, stdlib only)
lib/afield_contracts.py           the contract tests that `afield doctor` and the supervisor run
CONTRACTS.md                      every assumption about Claude Code / Even / tmux / systemd, by ID
contracts/snapshot.json           the shapes seen on the last good versions (the baseline for diffs)
tests/test_afield.py              decision tests: python3 -I tests/test_afield.py
tests/test_contracts.py           contract-test tests: python3 -I tests/test_contracts.py
systemd/                          the live units and the slice
claude/commands/afield-retire.md  /afield-retire
claude/skills/afield/SKILL.md     explains this system to Claude sessions
install.sh                        link the live paths to this repo (a replaced plain file is kept as
                                  *.pre-repo), write the config drop-ins, enable afield.target
uninstall.sh                      stop and remove it all (keeps config, state and transcripts)
docs/                             install, commands, configuration, how it works
.github/workflows/tests.yml       CI: both test files on every push; nightly static contracts on
                                  the newest Claude Code
```

The tests use `$AFIELD_SCRIPT` if it is set, then `../bin/afield`, then
`~/.local/bin/afield`.

To run a second supervisor against a throwaway folder, set
`AFIELD_DIR`, `AFIELD_STATE`, `AFIELD_TMUX` and `AFIELD_SERVER_UNIT`.

## After a change on a machine where afield runs

After changing `bin/afield` or `lib/afield_contracts.py`: run both test files and `afield doctor`,
then `systemctl --user restart afield-supervisor` (sessions keep running), then commit. After changing a unit: `systemctl --user daemon-reload`.
