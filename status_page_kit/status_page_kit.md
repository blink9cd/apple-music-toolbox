# status_page_kit

The generic shell of a read-only, script-free HTML status page: a stylesheet cut into named
fragments, markup helpers that escape everything they are handed, tabs that switch with CSS
alone, the time and age words, and an atomic private writer with a build record. A status
page producer keeps only its own model and words, and builds the rest from here.

It was factored out from shared status pages so each producer keeps only its own model and
words and builds the rest from here.

## Why a page built on it is safe to open

- **One path in.** Every value from a state file reaches markup through `esc`, which
  escapes `<`, `>`, `&` and both quote characters. Each helper below escapes the text it is
  handed; attributes are built from constants, the caller's class names, and tab keys that
  `check_key` admits (letters, digits, `_` and `-` only).
- **No script, one style block.** `head` writes a content security policy of
  `default-src 'none'`, the hash of the page's one style block, `base-uri 'none'`, and
  `form-action 'none'` (`policy`, `style_hash`), and refuses a style holding `</style`. The
  page loads nothing and runs nothing, so nothing a value carries can run.
- **Whole files only, owner only.** `replace_private` writes through `atomic_write`
  (staged, fsynced, renamed) at mode 0600, so a reader sees the old file or the new one.

## Usage

Import-only, with no CLI. A producer puts this folder on `sys.path`, then:

```python
import status_page_kit as kit

style = kit.THEME + kit.SHELL + kit.TABS + kit.CARDS + kit.ITEMS + kit.TABLES
style += kit.EXTRAS + kit.tab_rules(("overview", "leads")) + kit.NARROW
page = kit.head("example status", style) + "<body>\n" + body + "</body>\n</html>\n"
kit.replace_private(store, "status.html", page)
kit.write_build_record(store, built, True, None)
```

The kit itself finds `atomic_write` by a bounded upward search from its own file (its
folder and its parent, so an export never reads above its root), and puts its private
`src/` on `sys.path`. Callers import this module only, never the `spk_*` modules in `src/`.

## Names

| Name | What it gives |
| --- | --- |
| `esc(value)` | *value* escaped for HTML text or a quoted attribute |
| `el(tag, body, cls=None)` | `<tag class="cls">body</tag>`; *body* is markup already |
| `table(heads, rows, numeric)` | A table card: escaped headings, those at the *numeric* indexes right-aligned, then *rows* |
| `cell(value, cls=None)`, `num(value)` | A text cell and a right-aligned number cell, escaped |
| `empty(words)` | The card a section shows when it has nothing to list |
| `item(cls, label, target, text, when)` | One list item: a kind pill, the bold target (when not None), the text and the time |
| `head(title, style)` | The document head: charset, policy, referrer, viewport, title, the style block |
| `warden_mark(tool)`, `WardenTool` | Inline `<svg class="mark">` for `"fuzzwarden"`, `"markwarden"`, `"proofwarden"`, or `"sourcewarden"` in `currentColor`; ValueError otherwise |
| `tab_input(key, *, checked=False)`, `tab_label(key, words, counted, *, tone)` | A tab's hidden radio input (`t-<key>`) and its label with a count badge in `tone`, a `BadgeTone`: `"none"` plain, `"attention"` amber, `"finding"` blue; any other value is a ValueError |
| `count_tone(classes)` | The tone of a badge counting items of these classes: `"none"` for none, `"finding"` when every one is `finding`, `"attention"` otherwise |
| `tab_rules(keys)` | Each tab's two CSS rules: its label highlighted, its panel (`p-<key>`) shown |
| `check_key(key)` | *key* when it is a valid tab key; ValueError otherwise |
| `style_hash(style)`, `policy(style)` | The CSP source for a style block, and the whole policy |
| `replace_private(folder, name, text)` | `folder/name` replaced atomically at mode 0600, the folder made first |
| `BuildRecord`, `write_build_record(folder, built, ok, error)`, `read_build_record(folder)`, `BUILD_NAME` | The last build's record in `status-build.json`: a failure keeps the last success; a missing, unreadable or misshapen record reads as None |
| `FILE_MODE`, `MAX_RECORD_BYTES` | 0600, and the most of a record that is read (64 KiB) |
| `utc_text(moment)` | A time as UTC ISO 8601, or None for None |
| `local_time(when, tz, today)`, `full_time(when, tz)` | "HH:MM" on *today*, "MM-DD HH:MM" otherwise, or "time unknown"; and "YYYY-MM-DD HH:MM" |
| `age(seconds)`, `ago(seconds)` | "40 s", "12 min", "3 h 5 min", "2 d"; the same with "ago", or "age unknown" |
| `or_dash(value)`, `DASH`, `TIME_UNKNOWN`, `AGE_UNKNOWN` | The placeholders for an absent value, time and age |

## The style fragments

Each fragment starts at its first rule and ends with a newline. The fragments are split at
points where a caller may want to insert custom rules (such as after `CARDS`, `ITEMS`, or
`TABLES`). A page concatenates the fragments it needs in this order,
with `NARROW` last.

| Fragment | First rule | Last rule | Holds |
| --- | --- | --- | --- |
| `THEME` | `:root` | the dark scheme's `@media (prefers-color-scheme: dark)` block | The color tokens, light and dark, the finding blues (`--finding-bg`, `--finding-fg`, `--dot-finding`) among them |
| `SHELL` | `* { box-sizing: border-box; }` | `.shell` | The body, the monospace face, the header (`.top`, `.mark`, `.built`, `.age`) and the two-column frame |
| `TABS` | `.tab-input` | `.panel > h3` | The hidden inputs, captions, the health list, the tab labels and count badges, the panels |
| `CARDS` | `.card` | `.card` | The card |
| `ITEMS` | `.look` | `.item .when` | The item list `item` draws |
| `TABLES` | `table` | `.tablecard` | The table card `table` draws, and the `.st` pill |
| `EXTRAS` | `.st.off` | `.capped` | The muted pill, the ok item, the SVG `.bar`, the empty and capped notes |
| `NARROW` | `@media (max-width: 48rem)` | its closing brace | The narrow-screen layout; its `.hero` selector applies only to pages that define a `.hero` grid container |

No fragment holds `</style`; a test holds that.

### Classes and their colors

A health row, a list item, a table pill and a tab badge take their color from a class:
`ok` green, `warn` amber, `bad` red, `info` muted, and `finding` blue. Blue marks
something found, neither an error nor a warning (for example, new findings or leads).
The finding rules sit beside the warn and bad ones in
`TABS` (`.finding .dot`, `.finding .state`, `.count.finding`), `ITEMS` (`.item.finding`,
`.finding .kind`) and `TABLES` (`.st.finding`), so a page draws a finding by its class
alone and defines no blue of its own.

## The floor

Standard library only, held to the Python floor named in `pyproject.toml`.

## Files

| Path | What it is |
| --- | --- |
| `status_page_kit.py` | The library lookup and every public name, re-exported |
| `src/spk_style.py` | The fragments, `check_key`, `tab_rules`, `style_hash`, `policy` |
| `src/spk_mark.py` | `warden_mark` and `WardenTool` for the warden heading marks |
| `src/spk_markup.py` | `esc` and the markup helpers, `head`, the tab input and label |
| `src/spk_words.py` | The placeholders and the time, age and UTC formats |
| `src/spk_record.py` | `replace_private` and the build record |
| `test_status_page_kit.py` | The surface and lookup tests, and the aggregator that folds in `tests/` with a floor per file |
| `tests/` | One suite per private module, and the sample's suite |
| `samples/` | A sample view in and the page it renders to; see its README |

## Tests

Run `python test_status_page_kit.py` from this folder. `test_spk_markup.py` holds
`test_fuzz_esc`, the `@given` property behind `esc`'s `# fuzz-target` marker: the output
holds no raw `<`, `>` or quote character and no `&` that does not begin one of its
entities, and unescaping it gives the input back.
