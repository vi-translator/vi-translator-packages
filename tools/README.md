# tools/ (owner only)

- `ci/gamesci.py`: the CI checks (stdlib Python): `paths`, `route`, `coverage`, `dco`, `frames`,
  `images`, `summary`. check.yml runs it from the PR's **base** (`git show <base>:tools/ci/...`), so a
  PR never changes the rules it is checked by.
- `ci/lint_workflows.py`: the workflow lint (PyYAML), run by workflow-lint.yml and by check.yml for a
  PR touching `.github/**`.
- `ci/settings_audit.py`: checks the GitHub settings that keep the `catalog` / `timestamp` secrets on
  `main` (environment deployment branches = `main` only, no repo or org secrets, read-only token,
  `main` / `staging` rules) from saved `gh api` answers (T92, plan L37). The owner runs it after the
  B1/B3 set-up and after any settings change; `ci/tests/settings-good/` is the expected configuration.
- The OCR patterns refused in frames and in the words sequences recorded are in vtpkg (`vtpkg system-ui`; client-core
  `crates/vtpkg-validate/data/system-ui-patterns.txt`), the same list the Studio's export review reads.
- `ci/tests/`: unit tests (`python -m unittest discover -s tools/ci/tests`).
- `evidence/grant_evidence.py`: builds and reproduces generated grant evidence (`build`/`check`; ported
  from the packs repo, plan L18/L33). evidence.yml runs `check` from main with the pinned vtpkg, the
  recipe from `evidence/frozen/recipes/` (matched by sha256) and the PR's files as data. The labelled
  corpus summary is private game data and is never committed: CI leaves `strikes.degrade.json`
  unreproduced, the owner checks it locally with `--labels-summary`. Tests: `evidence/tests/`.
- `risk-routes.json`: the design 10.2 risk-label routing table as data; `gamesci.py coverage`
  fails if a file kind has no row.
- `vtpkg.lock`, `actionlint.lock`: pinned tool releases (fail closed while a value is OWNER-TO-FILL).
- `tests/dryrun/`: the local dry run of the workflows against the TEST keys (`dryrun.sh`), and the
  `vt.gta6` 1.0.0 PR through check, evidence, staging and the Release PR (`gta6-release.sh`, plan L33),
  and the red-team run with the root rotation drill (`redteam.sh`, plan L37: hostile PRs and pushes,
  `ghsim.py` modelling which job GitHub hands the environment secrets, TEST root v1 -> v2 -> v3 with
  the real core client following).
