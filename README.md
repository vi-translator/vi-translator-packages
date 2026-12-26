# vi-translator-packages

Game support for VI Translator: one folder per game with its package (how the app recognises the
game's screens and where text sits) and its translations. Everything here is data; the app's core
verifies and runs it. Releases are built, signed and published by `publish.yml` only after the owner
merges a Release PR.

## Branches

| Branch | What is in it | Who changes it |
| --- | --- | --- |
| `main` | the packages as players have them, and the rules of this repository | the owner, by merging a Release PR |
| `staging` | accepted submissions that wait for the next release; every pull request goes here | reviewers |
| `published` | the signed list and files the app downloads (`v2/`), served at packages.vitranslator.app | `publish.yml` only |
| `v2-log` | one line for every signed list, so that none can be replaced unseen | `publish.yml` only |

Never edit `published` by hand: the app refuses files that do not match the signed list.

## Layout (design 10.1)

    games/<id>/package/            manifest, areas, recipes, glyphs, tables, pages, images, tests/frames
    games/<id>/strings/            the original-language catalog
    games/<id>/langs/<lang>/       translations (lang.json, status.json, shards)
    games/<id>/evidence/           cost and profiling evidence for grant requests
    games/<id>~<name>/             one more package of the same game (another author's, or a DLC or edition):
                                   package/ and evidence/ only; the game's texts are shared
    libraries/<id>/                shared recipe libraries (publisher and maintainers in community/publishers.json)
    catalog/                       owner state and root documents (owner only)
    catalog/games/<id>.json, .png  the games catalog: name, makers, release date and picture (owner only)
    community/                     publishers, reviewers, reserved ids, the negative corpus (owner only)
                                   review-exceptions.json: what reviewers let through, and why
    schema/, spec/, keying/        the formats (owner only; copies from the core)
    tools/                         CI rules, risk routes and the vtpkg pin (owner only)

## Several packages of one game

A game can have any number of packages. The official one (`vt.<game>`, by the owner) is listed first and marked
"Official"; the others follow, each with "By @<its author's GitHub name>". An author's package has an id of its own
(`c.<author>.<name>`); Package Studio puts it into `games/<id>~<author>-<name>/` by itself.

## How a change gets to players

1. A contributor sends a package with Publish in Package Studio, or opens a PR into `staging` by
   hand. `check.yml` checks it (paths, format, lint, replay,
   frame privacy, images, no code, Windows checkout, DCO) and the bot comments with its risk labels.
2. Reviewers named by the labels (tools/risk-routes.json) approve; a reviewer merges into `staging`.
3. `release-pr.yml` opens the Release PR from `staging` to `main` with the full summary; the owner
   ticks each flagged item and merges.
4. `publish.yml` recomputes everything with the pinned vtpkg, signs and publishes. A takedown is a
   `takedown/*` Release PR (catalog/README.md).

Read CONTRIBUTING.md before your first PR. Reports: open an issue with the Report template.
