# Contributing

Thank you for helping. Please read this once; check.yml enforces most of it.

## Sign-off (DCO), names and credits

- Every commit needs a `Signed-off-by: Name <email>` line matching the commit's author
  (`git commit -s`), certifying the Developer Certificate of Origin 1.1 (https://developercertificate.org).
- A pseudonym and your GitHub noreply address (`<id>+<user>@users.noreply.github.com`) are fine.
  Nothing requires your real name.
- Credits are opt-in: add yourself to a package's credits only if you want to be listed.
- Merge commits in your PR are refused; rebase instead.

## What you may change

Only data in these folders: `games/<id>/package/**`, `games/<id>/strings/**`,
`games/<id>/langs/**`, `games/<id>/evidence/**`, `games/<id>~<name>/(package|evidence)/**`, and
`libraries/<id>/**` (its publisher and maintainers only). Files must be `.json`, `.jsonl` or `.png`.
No code, scripts, archives or executables anywhere (rule 5a). Everything else is the owner's.

Contributors may not change `series`, `version` or `max_status` in `lang.json`, and may not set or
clear `reviewed` in `status.json`: the release tooling does that from reviewer approvals.

A game that has a package already can have yours too: give it an id of its own (`c.<you>.<name>`) and put it into
`games/<id>~<name>/package/` (Package Studio does this for you). Never change the id of the package that is there. The
game's `strings/` and `langs/` are shared by all its packages and stay in `games/<id>/`.

## Frames and images: privacy first

Test frames (`package/tests/frames/`, at most 20 per package) and evidence images must be exported
by the Studio, which re-encodes them without metadata and within the caps (960x540, 8-bit grey or
RGBA, 2 MB). Crop or blur notifications, gamertags, friend lists, chat and anything personal; the
check OCRs those regions and refuses frames that show them. No QR codes or barcodes in images.

Sequences (`package/tests/sequences/<name>.seq.json`) say what an area or a widget shows from one frame
to the next: a line that stays, is translated, and goes. Make them in the Studio (Timeline, choose a
span with I and O, Save span as sequence): it stands on the package's own test frames and holds the text
that was read on them, never a picture of its own and never what another player wrote. `vtpkg replay
games/<id>/package` checks frames and sequences on your PC exactly as the pull request does.

## What a review refuses

The Studio only warns you of some things; the checks of the pull request refuse them: links, contacts, sign-in words,
"official" and the like in a package's texts, output that covers too much of the picture, and a button picture that does
not look like its button. `vtpkg check --review community/review-exceptions.json games/<id>` says the same on your PC. If
your game really needs one, say why in the pull request: a reviewer may write an exception, with the reason, in
`community/review-exceptions.json`, in a pull request of their own.

## Translations

Translate meaning, keep placeholders and digits exactly, and do not translate names marked as
protected terms. Large changes (more than 500 lines in a language per release) and lines the
detector flags need two language reviewers. Critical lines (warnings, prices, controls) always need
two reviewers and a machine back-translation check in the Release PR.

The checks refuse a line whose digits, prices or links are not those of the English. `vtpkg lint lang --strict games/<id>
--review community/review-exceptions.json` names them on your PC. Where the wording is right as it is ("fifty-nine" for
59), say so in the pull request: a reviewer can let exactly those lines through, in the same list as above.

## Sending it from Package Studio

Publish in Package Studio does all of this for you: it checks the package, shows you each picture and
text that would become public, signs in to GitHub with a short code, and opens the pull request into
`staging` from your own account. Publishing again adds to your open request; once a version has been
released, the next one needs a higher number.

- A package's id starts with `c.` and your GitHub name (`c.<name>.<game>`). It is bound to your
  account when it is first accepted, and only you and the maintainers you name can change it.
- For now each game has one package. To improve somebody else's, open an issue or send its
  translations: those are open to everybody.

## Using the web upload

If you do not use git or the Studio's sign-in: on GitHub open the folder (for example `games/<id>/langs/<lang>/`), choose
Add file, Upload files, drop the `.json` files exported by the Studio, and choose "Create a new
branch and start a pull request" with base `staging`. Add `Signed-off-by: Your Name <email>` as the
last line of the commit description.

Export the files from the current `staging` branch just before you upload them. A file exported
earlier still holds the old text of lines other people have changed since. CI refuses a line that goes
back to an older text over a newer one. If you mean to restore an older text, add one line per line id
to the commit description, above the sign-off line:
`Revert-line: <game>/<lang>/<id> <why the older text is right>`.

## Reports and takedowns

Use the Report issue template (design 10.6). Security problems go through a private advisory.
