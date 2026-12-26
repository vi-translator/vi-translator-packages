# community/negative-corpus/

The frozen negative corpus (design 4.9.8, 10.3 step 3): frames that must **not** trigger any page,
recipe or slot of a package (menus of other games, desktop, loading screens). `vtpkg replay` runs each
package's recipes over it; a match is a failure. Only the owner adds frames, each re-encoded by the
Studio export (no metadata, within the 4.10 caps) and listed with its sha256 in
`../negative-corpus.lock`. Empty until the owner seeds it (owner item).
