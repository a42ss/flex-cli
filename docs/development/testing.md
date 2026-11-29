# Testing

## Snapshot tests

Snapshot ("golden") tests compare output with files that are reviewed and committed under
`src/tests/fixtures/snapshots/`. The Fire-mode snapshots in
`src/tests/integration/test_fire_snapshots.py` record, for three representative command configs
(the built-in defaults, `src/lcli/config/samples/commands/gitw.yml` and
`src/tests/fixtures/configs/wrapper_with_params.yml`):

- the command tree that `Fire.get_available_commands` builds (`fire/<config>.tree.json`), and
- the output of `lcli -- --help` (`fire/<config>.help.txt`).

A snapshot test fails when the output changes, for example when a command description in one of
the configs changes. Snapshots are small and deterministic: JSON keys are sorted, and they hold no
timestamps, absolute paths or object addresses.

Use the `snapshot` fixture from `src/tests/conftest.py` for new snapshot tests:
`snapshot(actual_text, "<area>/<name>")`.

### Regenerate snapshots

Regenerating snapshots is an explicit step whose result is reviewed like any other code change:

1. Make the intended change, then run the tests with `UPDATE_SNAPSHOTS=1`, which writes the
   current output to the golden files instead of comparing it:

   ```bash
   UPDATE_SNAPSHOTS=1 make test
   ```

   To regenerate only some snapshots, select their tests:

   ```bash
   UPDATE_SNAPSHOTS=1 uv run pytest src/tests/integration/test_fire_snapshots.py
   ```

2. Review the diff with `git diff src/tests/fixtures/snapshots/`. Every changed line must be
   explained by the intended change.
3. Run `make test` without `UPDATE_SNAPSHOTS` and commit the updated snapshots together with the
   change that caused them.

A missing snapshot fails its test with a message that names the file; create it the same way.
