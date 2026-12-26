# catalog/ (owner only)

- `owner-state.json`: the owner's signed-index inputs (design 8.3): `owner_github_id` (numeric; the
  only account whose Release PR merges `publish.yml` accepts), `root_fingerprint` (the pinned root,
  filled in at the root ceremony), `index.games` (games in the index; `packages: false` lists a game
  with no packages yet), `revoked`, `revoked_lines`, `min_version`, `blocked_publishers`, `namespace`,
  `disabled_caps`, `force_legacy*`, `legacy_pages`, `pages_allow`, `blobs`
  (`upload_url: "published-branch"`: the files go to the branch `published`, about 1 GB at most, which GitHub
  Pages allows. `"github-release"`, for later: they go to this repo's last `v2-blobs-<n>` release that
  `mirrors` names, 1,000 files in each; when one is full, add the next at the end and keep the others).
  Changes come only from the owner's own PRs or a `takedown/*` Release PR; `vtpkg publish` refuses
  anything else and refuses a release that drops a revocation.
- `root/<v>.json` and `root/<v>.json.sig`: the root documents from the offline root ceremony (design
  8.2).

Edit `owner-state.json` with the vtpkg commands, which validate it and keep its key order:

    vtpkg revoke <id>@<range> --reason policy|ip|security|author_request
    vtpkg revoke-lines <game>/<lang> <line-id>...
    vtpkg revoke-blob <sha256> --id <id> --reason ...

A takedown: cut `takedown/<name>` from main, make the change there with those commands, then run
`release-pr.yml` with `takedown: takedown/<name>`; the Release PR carries only that change.
