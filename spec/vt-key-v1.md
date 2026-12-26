# `vt-key-v1`: the key of an English line

Status: **frozen** (Phase 0). Keying id: `vt-key-v1`. A client that does not know a pack's keying id
refuses the pack. Any change, however small, is a new keying id (`vt-key-v2`) with a migration list.

The key is the lookup key of an English line in a language pack: two lines that differ only in
case, punctuation, apostrophe style, spacing or icon numbering get the same key. It is today's
`memory::key_of` (core `memory.rs`) and `vtpacks.py key_of`, frozen and made exact (design §5.8).

## Unicode version

Every Unicode property and mapping is from **Unicode 16.0.0** (the UCD files
`CaseFolding.txt`, `DerivedCoreProperties.txt`, `extracted/DerivedGeneralCategory.txt`,
`PropList.txt` of `https://www.unicode.org/Public/16.0.0/ucd/`; their sha256s are pinned in
`tools/gen_tables.py`). An implementation must not use its platform's own Unicode version where it
differs. The reference implementations:

| implementation | NFC | folding, letters, spaces |
|---|---|---|
| Rust, `vt-key` crate (this directory), native and `wasm32-wasip1` | `unicode-normalization` `=0.1.24` (Unicode 16.0.0, checked at compile time) | `src/tables.rs`, generated from the UCD by `tools/gen_tables.py` |
| Python, `tools/vt_key_v1.py` and `vtpacks.py key_of` | `unicodedata` of Python 3.14 (16.0.0) | `str.casefold` of Python 3.14 (identical to the C+F table, checked for every code point) and `regex==2024.11.6` (Unicode 16.0.0 properties) |

## Definitions

- **Letter or digit**: a code point with the property `Alphabetic`, or General_Category `Nd`, `Nl`
  or `No`.
- **Space**: a code point with the property `White_Space` (25 code points).
- **Apostrophe**: U+0027 `'`, U+2019 `’`, U+2018 `‘`, U+02BC `ʼ`, U+0060 `` ` ``, U+00B4 `´`.
- **Placeholder**: `⟦` (U+27E6) or `{`, then one or more ASCII digits `0`-`9`, then the matching `⟧`
  (U+27E7) or `}`. Only ASCII digits: `{１}` (fullwidth one) is not a placeholder.
- **Full case folding**: the `C` and `F` mappings of `CaseFolding.txt` (never `S`, never `T`, so no
  Turkic special case), with one carve-out: **U+00DF `ß` is not folded** (it stays `ß`), and
  U+1E9E `ẞ` folds to `ß`. A code point without a mapping folds to itself.

## Algorithm

Input: any Unicode string (scalar values; an implementation that receives bytes rejects invalid
UTF-8 before keying). Output: a string of tokens joined by single U+0020 spaces, each token either
letters, digits and `'` only, or a placeholder `{n}`; the empty string if nothing is left.

1. **NFC**: normalise the whole line to NFC.
2. **Fold**: replace every code point by its full case folding (with the ß carve-out). Then
   **normalise to NFC again**: a full folding can be a letter followed by combining marks
   (`ΰ` → `υ` U+0308 U+0301, `ǰ` → `j` U+030C, `İ` → `i` U+0307); recomposed, the accent belongs to
   a letter and survives step 3 (`ΰ` stays `ΰ`; `İ`'s dot has no precomposed form with `i`, so
   `İ` keys as `i`).
3. **Apostrophes**: replace every apostrophe by U+0027. (This is the spec's step 4, done before
   anything is removed so a curly apostrophe is kept as a plain one; it is after folding because
   U+0149 `ŉ` folds to U+02BC `n`.)
4. **Placeholders apart**: put a U+0020 before and after every placeholder, scanning left to right
   (`x⟦1⟧y` → `x ⟦1⟧ y`). Nested or partial brackets are not placeholders (`{{1}}` → `{ {1} }`).
5. **Tokens**: split on runs of spaces and drop empty tokens. In order, with a counter `n` from 0:
   - a token that is exactly a placeholder becomes `{n+1}` and `n` goes up by one (icons are
     renumbered in order: `{7} ⟦3⟧` → `{1} {2}`);
   - any other token: **remove every character that is not a letter, digit or apostrophe**
     (corrected step 3 of the design: not only at the token's edges), then normalise what is left
     to NFC (removing a character can leave two marks that compose, `ে-া` → `ো`); drop it if empty.
6. **Join** the tokens with single U+0020 spaces.

Properties (checked by the vectors and by the `vt_key_v1` fuzz target): the key is its own key
(`key(key(s)) == key(s)`); it contains only letters, digits, `'`, U+0020 and the placeholders
`{1}`, `{2}`, … in order; it never starts or ends with a space or has two in a row.

## Examples

| line | key |
|---|---|
| `Press ⟦1⟧ to SPRINT.` | `press {1} to sprint` |
| `Don’t  stop—now!` | `don't stopnow` |
| `Bae-Luxe` | `baeluxe` |
| `STRASSE Straße ẞ` | `strasse straße ß` |
| `İstanbul` | `istanbul` |
| `ΟΔΟΣ` and `οδος` | `οδοσ` |
| `ＦＵＬＬ１` | `ｆｕｌｌ１` (fullwidth letters fold to fullwidth lower case; not NFKC) |
| `Cafe` + U+0301 | `café` |
| `x{12}y ⟦3⟧ {} {a}` | `x {1} y {2} a` |

## Differences from today's keying (resolved)

`parity-report.md` runs vt-key-v1 over every key of the 22 packs (478,032 distinct keys in
2,112,591 lines): **no stored key changes**. The 16 keys with `ß` are unchanged by the carve-out
(O5 default). Switching to folding `ß` to `ss` later is a one-line change in `tools/gen_tables.py`
(drop the carve-out) plus a new keying id and the migration list in the report.

On lines that are not keys yet, vt-key-v1 differs from today's `memory::key_of` where today's
was not exact; each is resolved in favour of the spec:

- **final sigma**: today's lower-casing writes `ς` at a word end; folding has no context and gives
  `σ`, so `ΟΔΟΣ` and `οδος` get one key;
- **combining sequences**: today a decomposed `e` + U+0301 lost its accent (`cafe`); NFC first
  keeps it (`café`), the same key as the precomposed line;
- **folding vs lower-casing**: `ﬂ` → `fl`, `ſ` → `s`, `µ` → `μ`, `ᾳ` → `αι`, Cherokee lower case →
  Cherokee capitals (Unicode folds Cherokee to its capitals);
- **placeholders**: today `⟦⟧` and `⟦x⟧` counted as icons; only `⟦digits⟧` and `{digits}` do now;
- **Python**: `vtpacks.py key_of` dropped curly apostrophes (`don’t` → `dont`) where the app made
  them plain (`don't`); both now make them plain.

## Vectors

`vt-key-v1.vectors.jsonl`: 7,401 lines `{"id", "in", "key"}` (JSON with `\u` escapes), generated by
`tools/gen_vectors.py` from the Python reference: the named special cases (ß, ẞ, İ, ı, ς/Σ,
fullwidth forms, combining sequences, Hangul, Indic recomposition, placeholders, hyphens and dashes,
curly apostrophes, controls, bidi and zero-width characters, emoji, unassigned and private-use code
points), every `CaseFolding.txt` entry alone and inside a word, 120 *shapes* from each of the 22
packs (a key's letters and digits replaced by random ones of the same script and case, its marks,
placeholders and spacing kept, then case and punctuation noise; no pack text is copied), and 1,500
random strings. The Rust crate (native and WASM) and `vtpacks.py` must give every key; CI runs all
three (`keying.yml` in core, `keying.yml` in vi-translator-packs).
