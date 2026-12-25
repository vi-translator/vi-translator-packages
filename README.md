# VI Translator packages

The signed game packages that [VI Translator](https://vitranslator.app) downloads, served at `https://packages.vitranslator.app/v2/`.

- `v2/index.json` lists the games. `v2/timestamp.json` proves that the list is fresh. `v2/root/` names the keys that sign them.
- `v2/blob/` holds the files, each named by its SHA-256.
- The branch `v2-log` is the record of everything that was signed.

These files are generated and signed, so please don't edit them here: the app refuses any file whose signature or hash does not match.

VI Translator is an unofficial fan project. Game names, pictures and texts belong to their owners.
