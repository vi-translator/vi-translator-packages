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
- `owner_github_login` in it is the name shown as "By @..." beside the owner's packages; `github_login` of a namespace in
  `community/publishers.json` is the same for its author. Update them when an account is renamed.
- `games/<id>.json`: what the app shows of a game when a player picks one:

      {"kind": "game", "id": "gta6", "name": {"en": "Grand Theft Auto VI"}, "developer": "Rockstar Games",
       "publisher": "Rockstar Games", "released": "2026-11-19", "picture": "gta6.png"}

  `released` is a year, a month (`2026-11`) or a day. `picture` is a PNG beside it, 3 wide to 4 high, at most 600x800
  and 512 KB; use only a picture you may publish. All but `kind`, `id` and `name` may be left out. Check with
  `vtpkg catalog check catalog/games`. A game is listed once `index.games` of `owner-state.json` names it.
  Where the pictures are from: `gta6.png` is the game's logo from Wikimedia Commons ("Grand Theft Auto VI logo (with
  gradient).svg", listed there as public domain, a text logo) on a plain background. The logo is a trademark of its owner,
  shown only to name the game; VI Translator is not affiliated with it.
- `root/<v>.json` and `root/<v>.json.sig`: the root documents from the offline root ceremony (design
  8.2).

Edit `owner-state.json` with the vtpkg commands, which validate it and keep its key order:

    vtpkg revoke <id>@<range> --reason policy|ip|security|author_request
    vtpkg revoke-lines <game>/<lang> <line-id>...
    vtpkg revoke-blob <sha256> --id <id> --reason ...

A takedown: cut `takedown/<name>` from main, make the change there with those commands, then run
`release-pr.yml` with `takedown: takedown/<name>`; the Release PR carries only that change.
