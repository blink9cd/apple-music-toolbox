# menubar_kit

The menu-bar trays' shared kit: a Python half for layout, build, install, and status, and a
Swift half for the shared menu rows.

Each tray used to carry its own copy of the generic half: the layout file, the build, the
agent install, and the status report. The copies drifted, and a fix to one never reached
the others. The kit holds that half once, parameterized by each app's own `layout.json`, so
a new tray starts with a command line of its own and no copies. Nothing in the kit names an
app: an app passes its layout file, its Swift package folder, its settings document, its
environment, and its messages.

## Python half

`menubar_kit.py` is the way in: importing it puts `src/` and the shared libraries
(`atomic_write`, `launchd_agent`, and `signed_app` with its own libraries) on `sys.path`.
It has no command line. The library lookup reads three ancestors from the file that asks
(the kit's `src/`, the kit's folder, and the project root, where every library sits),
never a folder above the root. Every module takes an
`app_host.Host` (signed_app's injectable process facts) and never wraps it.

| Module | Surface |
| --- | --- |
| `mk_layout` | `BASE_KEYS`, `OPTIONAL_KEYS`, `LayoutError`, `Paths`, `Layout`, `load_layout` |
| `mk_libs` | `library_dirs`, `install` |
| `mk_bundle` | `BundleOptions`, `DEFAULT_OPTIONS`, `ResourcesFor`, `build_bundle`, `run_build`, `info_plist`, `scratch_path`, `read_identity` |
| `mk_agent` | `AppInstall`, `install_app`, `switch_on`, `uninstall_app`, `confirm_running`, `agent_plist` |
| `mk_retire` | `MAX_PLIST_BYTES`, `check_retired_names`, `retire_bundles` |
| `mk_switch` | `EXIT_CANNOT`, `switch_agent`, `switch_own`, `report_unbuilt`, `report_failure` |
| `mk_status` | `Reason`, `StatusReport`, `SIGNER_MISMATCH`, `off_report`, `report_json`, `format_lines`, `process_judgment`, `check_switch`, `check_agent`, `check_app` |

### The layout file

The layout holds the ten base keys (`BASE_KEYS`) plus the optional `app_dir`
(`OPTIONAL_KEYS`, a home-relative folder such as `Applications` that `Paths.app_dir` and
`Paths.app_bundle` use while `Paths.legacy_bundle` stays in `data_dir`), and nothing else,
unless the app declares more: `load_layout(path, name_keys=..., path_keys=...)` accepts
exactly the base keys, optional keys, and those, checks each declared key as a name (one
path part) or a home-relative path with no `..`, and returns the app's own values in the
read-only `Layout.extras`. A missing key, an undeclared key, an absolute path, or a name
with a slash is a `LayoutError`. The sample `samples/layout.json` is a fake app's layout,
for reading and for the tests; copy it to start a new app's.

### Build, install, status

- `run_build(host, layout, package, out_dir, sign=..., options=...)` compiles the Swift
  package folder the app names, assembles the bundle, and with `sign` signs and verifies
  it. A signed build makes a missing output folder 0700 and refuses one another user, or
  anything above it, could change, before anything compiles.
- `options` is the app's `BundleOptions`, `DEFAULT_OPTIONS` by default: the hardened
  runtime on the signature (`hardened_runtime`, off unless the app asks), an Automation
  prompt and further Info.plist keys (`automation_prompt`, `plist_extra`, merged last and
  plain values only), and `resources`, called with the host and the scratch folder after
  the compile to name the files copied into `Contents/Resources/` (an icon, say). The
  defaults build the plain menu-bar bundle. An app passes one constant to both its build
  mode and its install, so the two always sign alike.
- `install_app(host, layout, package, ...)` takes the app's `AppInstall` last. It builds
  in a staging folder with that value's `bundle` options, then swaps the bundle in under a
  stopped agent, writes the settings (mode 0600, atomically), loads the agent with its
  `environment` beside PATH, and polls until the app runs. Exit 0 once it runs, 1 when it
  never does. The settings are its `settings`, or, with its `settings_for`, made from the
  staged bundle's designated requirement, read before anything running is touched, so the
  app can record its signer; an `AppInstall` takes exactly one. Its `stopped_note` ends any
  error raised after the old app was stopped. `switch_on` and `uninstall_app` are the
  app's enable and uninstall modes.
- Before building, `install_app` validates `paths.app_dir` with
  `app_location.require_app_folder` (never calling `make_private` on it), registers the
  swapped bundle with LaunchServices (`app_location.register`), and after confirming the
  app runs, retires any earlier copy at `paths.legacy_bundle` when the two bundle paths
  differ (`app_location.retire_legacy`). `uninstall_app` keeps the app in `paths.app_dir`
  and its settings in `paths.data_dir`.
- `AppInstall.retired_bundles` lists the bundle folder's earlier names (its `app_name`
  before a rename). Once the new bundle is swapped in and its agent loaded, each such
  folder is removed when it is a real folder whose Info.plist `CFBundleIdentifier` is the
  layout's `bundle_id` and it is not the live bundle under another spelling (a volume
  that ignores case resolves a name differing only in case to it); anything else is kept
  with a `WARNING:` line, and a removal the file system refuses is a warning too, never a
  failure. A name that is not one plain path part is a `ValueError` when the `AppInstall`
  is made.
- `switch_agent(host, layout, label, tool=..., prefix=..., on=...)` and
  `switch_own(host, layout, tool=..., on=...)` are the switches the app itself runs, through
  its command line: each prints one outcome line on stdout, which the app shows,
  `<tool>: switched on|off [<label>]` and exit 0, or `<tool>: could not switch on|off:
  <reason>` (and an `ERROR:` line on stderr) and exit 2. `tool` is the app's command name.
  `switch_agent` switches only labels in the `prefix` family (name parts and a trailing
  dot), never the app's own label (`switch_own` is that, keeping the agent loaded when off,
  since the app runs it on itself), and only one with a plist installed. It refuses every
  label outside the family the app passes, so a narrow family such as `local.example.`
  keeps it off system, vendor, and other projects' agents, while `local.` alone is every
  local agent. `report_unbuilt` is the outcome when no host could be built.
- The status checks each return rows and reasons, and an app composes them with its own
  into a `StatusReport` whose `tool` is its name. `check_app` takes the bundle path, and
  optionally the executable's name (else any file under `Contents/MacOS` will do), the
  designated requirement the app recorded at install (a valid signature by another signer
  then reads `signer does not match`), the row to show for a good signature when none was
  recorded (`unpinned`, else `signed`), and `legacy=(legacy_bundle, bundle_id, plists)`
  to append an attention reason when an earlier copy still sits in the data folder. `format_lines` leads its verdict line with the
  report's tool name, or the `stem` an app passes. `report_json` is the object a client
  reads: format 1, tool, exit code, verdict, summary, rows, reasons.
  An app composes them in this order: `check_switch` first (a switched-off agent is the
  `off_report`, ahead of every other check), then a missing agent plist reads "not
  installed" as a cannot-judge reason and stops, then `check_agent`, `check_app` and the
  app's own checks.

### What stays app-specific

- The settings document: its keys, its reading back, and the checks of what it names.
- The marks drawn in the bar, and the values of the app's `BundleOptions`: its Info.plist
  keys beyond the menu-bar app mark (an Apple-events or local-networking reason), its
  icon, and whether it signs with the hardened runtime.
- The agent's environment (XDG homes, scratch routing) and the install's own refusals.
- The command line, its modes and its messages, and the Swift package itself.

### Verifying by hand

Load the sample layout and print its derived paths:

```bash
python -c "import sys; sys.path.insert(0, 'menubar_kit'); import menubar_kit, mk_layout, pathlib; \
print(mk_layout.load_layout(pathlib.Path('menubar_kit/samples/layout.json')).paths(pathlib.Path.home()).launch_agent_plist)"
```

The path ends in the agent folder, then `local.example.menubar.plist`. The agent names its
own app (`AssociatedBundleIdentifiers` holds the layout's `bundle_id`), so Login Items lists
the tray under its own row rather than the signing certificate's name.

## Users

- Apple Music Toolbox tray ([`menubar.md`](../menubar/menubar.md)).

## Swift half

The SwiftPM package at `swift/` (macOS 14 floor, Swift language mode 6) ships two products.

### MenubarKitCore

Pure types, tested to 100% region coverage by `swift_gate`:

- `Light` (`good`, `attention`, `failed`, `unknown`, `finding`, `off`) with a VoiceOver
  `spokenName` (`finding` reads `finding`). `finding` is something found, such as a new
  fuzz finding or a believed lead: neither an error nor a warning.
- `Light.rank`: how bad a light is, worst first: `failed` 0, `attention` 1, `unknown` 2,
  `finding` 3, and `good` and `off` 4. Trays sort and pick their worst light by it rather
  than keeping rank switches of their own, so blue shows on the bar only when nothing else
  is wrong.
- `BarState` and `BarDot`: the count beside the glyph (none at 0, `99+` past 99) and the dot
  for the worst light. `BarState(problems:worst:)` maps `failed`, `attention`, `unknown`, and
  `finding` to the dot of the same name; `good`, `off`, and no light draw no dot. `BarDot`
  also has `waiting` (green), which a tray passes directly via `BarState(count:dot:)`.
- `WhenEmpty` and `SectionFill`: what a menu section shows with no rows. `WhenEmpty` is
  `.hide` (the whole section, divider included, is left out) or `.message(String)` (the
  heading over a `MessageLine` with that text). `SectionFill.decide(isEmpty:whenEmpty:)`
  is the pure decision `MenuSection` switches on: `.content` when the section has rows,
  else `.hidden` or `.message(text)`.
- `BarCountFit`: the bar label's arithmetic. `size` gives the glyph alone with no count,
  otherwise the glyph, `countGap`, and the measured count width rounded up. `countRect`
  gives where the count is drawn. The label is exactly as wide as the count shown rather
  than reserving a slot as wide as `99+`, which would leave a visible gap after each
  one-digit count. The bar may shift when the count gains or loses a digit.
- `StatusTime.text`: a status time as `2:15 PM`, `yesterday 2:15 PM`, or `Nov 22 2:15 PM`,
  read on the Gregorian calendar in the caller's time zone whatever the user's calendar is.
- The seams, `Command`, `CommandOutcome`, `CommandRunner`, `MenubarClock`, and
  `Cancellable`, which an app's core is written against and its tests fake. A fake
  `MenubarClock` must implement `now` and also `repeating(every:_:)` and `once(after:_:)`.
  An exit is `exited(code:output:errorTail:)`: `errorTail` is the last non-empty line the
  command wrote to standard error, cut to 200 characters (`CommandOutcome.errorTail(from:)`),
  or empty, so an app can show a reason when standard output holds none.
- The warden family's frame: `WardenMark` (the 24-unit grid, the shield as a
  `WardenShape` of `WardenStep`s, both cracks, `crackPath(_:)`, and the cracks' width, caps
  and joins) and the `WardenSign` protocol, through which a tray passes only its own sign:
  `cutStrokes` (cut in the cracks' stroke), `cutAreas` (cut), and `fillBacks` (filled back
  after every cut).
- `AgentSetting(label:name:confirmOn:)`: one agent a tray's Settings switch, decoded from
  the settings document's `{label, name, confirm_on}`; `confirmOn` asks before switching on.
- `LaunchdOverrides`: `command(uid:)` (the read-only `launchctl print-disabled gui/<uid>`),
  `parse(_:)` (label to disabled, every other line skipped), and `isOn(_:in:)` (on unless an
  override disables it), so a switch shows where launchd left it.
- `BarSpeech.describe(app:state:phrase:)` and `CountPhrase(singular:plural:)`: the bar
  label's spoken words. With a count, `<App>: <count> <phrase>`, where only a bare `1`
  takes the singular (`99+` is plural) and the dot never changes it; with none, by the dot:
  `<App>: all clear`, `something needs a look`, `something cannot be judged`,
  `something failed`, `something was found`, or `something is waiting`. Each tray passes its
  own phrase.
  `BarSpeech.words(for:)` gives the dot's words alone, without the prefix, for a tray that
  speaks its own line first (listensmith's song line).
- `MenuWords`: the words every menu shares. `moreOnPage(_:)` (`3 more on the page`, the
  note for rows only the page shows), `more(_:noun:)` (a fold-out's `3 more`, or
  `3 more healthy` with a noun), `noPageYet` and `pageTrailing(hasPage:)` (a page action's
  trailing text while there is no page), and `shortcutLabel(_:)` (`⌘Q`).
- `LoginToggle`: Start at login's `command(python:menubar:turnOn:timeoutSeconds:)` (the
  tray's `menubar.py --mode enable|disable`) and `quitsAfter(turningOn:)` (switching it off
  quits the app once the command took).
- `PageOpenRoute` and `PageLinkDecision`: pure routing for menu clicks and in-window link
  clicks. `PageOpenRoute.classify(path:)` routes `.html` and `.htm` paths (case-insensitive)
  to `.inAppHTML` and everything else to `.external`. `PageLinkDecision.decide(target:current:
  readAccessRoot:)` allows same-file fragments and local HTML under `readAccessRoot` in place,
  reloads cross-root local HTML with updated read access, sends `http`/`https` and local
  non-HTML files to `.openExternal`, and cancels unknown schemes.
- `DockPolicy`, `PageWindowPhase`, `PageWindowTransition`, `PageWindowState`, and
  `PageWindowTitle`: pure lifecycle state for the tray's single status window and its Dock
  icon. Opening transitions `dockPolicy` from `.accessory` to `.regular` once (showing
  `.showing` or `.missing`), `fileAvailabilityChanged(exists:)` flips between `.showing` and
  `.missing` while open, and closing returns `dockPolicy` to `.accessory`. `PageWindowTitle.
  format(appName:pageTitle:filePath:)` formats `<appName>: <pageTitle>` (or `<appName>` when
  identical), falling back to the file basename.
- `FileFingerprint`, `PageReloadAction`, and `PageReloadTracker`: stat-based fingerprint
  filtering for parent-directory file watches so writes to sibling files (`status.json`,
  `tray.json`) never trigger spurious reloads while changes or disappearance of the displayed
  HTML file yield `.reload` or `.becameMissing`.

### MenubarKitViews

The views and AppKit drawing the kit trays share, excluded from coverage because they
only draw (`[tool.swift_gate] exclude`):

- `BarCountText`: the count in the menu bar's font, measured with AppKit and handed to
  `BarCountFit`, so every count tray sizes and draws its bar label alike (`labelSize`,
  `draw`).
- `MenuStack`, `MenuSection`, `MenuGroup`, `SettingsStack`, and `MenuLayout`: the menu's
  frame, which owns every gap, so no tray picks a spacing number. `MenuStack { ... }` is
  the outer stack: children 6 apart, inset 6 sideways and 4 above and below.
  `MenuSection(header:rows:isEmpty:whenEmpty:content:)` draws a bare `Divider()` in that
  stack, then its heading and rows in a stack of their own. `isEmpty` and `whenEmpty` are
  required, so no section is built without saying what it shows when empty: with no rows,
  `.hide` draws nothing at all, divider included, and `.message(text)` draws the divider,
  the heading, and a `MessageLine(text)`, decided by `SectionFill`. The rows are set by a
  `SectionRows` kind, so a tray names a kind and never a number: `.standard` (the default;
  health and status) is rows 4 apart, inset 2 above and below; `.tight` (compact rows) is
  rows 2 apart with no inset.
  `MenuGroup { ... }` is an unheaded group of action rows: a bare divider, then the rows
  straight in the outer stack. `SettingsStack { ... }` holds the Settings disclosure's groups,
  2 apart, indented 10 and inset 2. `MenuLayout` names every number, and `MenuLayout.width`
  (420, also `MenuStack.width`) is the menu width.
- `TitleRow`: the app name and its version.
- `SectionHeader` and `LeadingColumn`: a Settings group's heading with a dividing line
  above it, and the width and gap that line a health dot up under an action's icon. The
  Settings headings keep that line. A menu's own sections take their heading from
  `MenuSection`, whose divider sits in the outer stack, and never put a `SectionHeader`
  inside one, which would draw two lines.
- `MessageLine(_:)`: a line standing in for a section's content, such as `Nothing playing`:
  menu size, gray and italic, inset 10 at the sides and 4 above and below, listensmith's
  look, shared by every tray.
- `StatusRow`: a label and its value, the value orange when `warn`.
- `HealthRow`: a `Light` dot (green, orange, red, gray, blue for `finding`, or a hollow
  ring for `off`), then three columns: the name (fixed `nameWidth`, tail-truncated), the detail (filling the
  middle, one line), and an optional time (fixed `timeWidth`, right-aligned, monospaced
  digits). With no time there is no time column and the detail spans it, so agent rows get
  the wider detail while names still start in line; the view is the only place this lives
  (a one-line `if`, no logic worth a Core helper). The tooltip is `help`, else the detail and time.
- `LightDot(light:)`: `HealthRow`'s dot on its own (7 points; the hollow ring for `off`), read
  aloud by the light's spoken name, for a tray's own views such as listensmith's full-status
  window, so they draw the dot the menu rows do.
- `MenuItem`: a highlighting menu row with an optional symbol, detail, trailing text
  (italic, secondary, right-aligned: a progress word such as "Checking…"), and disclosure
  chevron. It calls the `closeMenu` environment value before it acts unless `closes` is
  false. An optional `shortcut` key is a Command-key equivalent, its label (`⌘Q`) shown last
  on the row and turning white under the highlight as the row's other trailing text does.
- `OpensPage(path:content:)`: the click wrapper for a row that opens a page or a log. It
  closes the menu and opens `path` through `MenuActions.open`; with no path it is inert (the
  content alone, no button, no highlight).
- `MoreOnPage(count:path:)`: the `N more on the page` `NoteLine`, inside `OpensPage`.
- `FoldDisclosure(count:noun:content:)`: a disclosure `MenuItem` titled `N more` (or with
  the tray's noun) that shows its rows under it while expanded.
- `PageAction(title:symbol:path:)`: a page action, disabled with `no page yet` as its
  trailing text while `path` is nil, never hidden.
- `BarLabelDrawing` and `BarLabelImage`: the bar label. `BarLabelDrawing.image(for:template:
  spoken:)` draws a `BarState` beside a tray's template glyph (the count from
  `BarCountText`, the dot from `tintAndDot`, red for failed, orange for attention, gray for
  unknown, the system blue for finding, through `color(of:)`), a template image until a dot
  shows. `BarLabelImage(state:template:spoken:)`, or `(image:spoken:)` for a label drawn otherwise, is the
  `MenuBarExtra` label: the image with `spoken` as the SwiftUI image's accessibility label.
  Its pixels are checked by `MenubarKitViewsSmokeTests`.
- `SwitchRow`: a mini switch that shows what the tool last said, never the click.
- `NoteLine`: a small secondary line under a row, indented to its title: a failed action's
  or switch's line, a settings problem, or an overflow count, so every tray shows a
  failure alike.
- `WardenMarkDrawing.draw(in:rect:sign:)`: the frame and a `WardenSign` into a flipped
  context, the cuts erased with the clear blend inside a transparency layer of their own, so
  they remove only the shield. Its pixels are proven by `MenubarKitViewsSmokeTests`.
- `PagePresenter`, `ActivationPolicySetter`, `ExternalOpener`, and `LiveHostSeams`: the
  presentation seam for in-app status pages (`showPage(at:)`), plus injectable activation-policy
  and external-opener seams so smoke tests verify Dock toggling and external handoffs without
  mutating the host. Today backed by `PageWindowController`; a future native `status.json`
  window plugs into the same `PagePresenter` protocol.
- `PageWindowController`: one per-app `WKWebView` status window with a compact unified
  Back/Forward/Reload toolbar and `⌘[`, `⌘]`, `⌘R`, and `⌘W` shortcuts. Loads local HTML
  directly via `loadFileURL(_:allowingReadAccessTo:)` scoped to the page's parent directory
  (no HTTP server), switches `NSApplication.shared` to `.regular` while open so the app's
  Dock icon appears and returns to `.accessory` on close, watches the file via `FileWatch` to
  auto-reload on atomic rewrites while preserving scroll position and checked CSS radio tabs,
  and shows a missing-page placeholder (`MenuWords.noPageYet`) until the file appears.
- `MenuActions`: `open(_:)` routes local `.html` and `.htm` files through `MenuActions.presenter`
  (defaulting to `PageWindowController.shared`) and non-HTML files through
  `MenuActions.externalOpener` (defaulting to `LiveHostSeams.openExternal`, which calls
  `NSWorkspace.shared.open`), `quit()`, and `confirmSwitchOn(_:detail:)` (an alert naming the
  agent, its `detail` line saying what switching on starts; true on Switch on).
- `FileWatch` and `ProcessCommandRunner`: the live file watch and the `CommandRunner` over
  `posix_spawn`. Their process and file boundaries, and the window fit, are proven live by
  the `MenubarKitViewsSmokeTests` target, which uses throwaway scripts and folders of its
  own.
- `ProcessCommandRunner.start(_:done:)`: `run` plus a `CommandHandle` for a Stop button.
  The handle's `cancel()` kills the command's whole process group with SIGKILL, at once
  rather than at the timeout; it is idempotent, and a no-op once the run has ended on its
  own. `done` still fires exactly once. A canceled run reports
  `.exited(code: 128 + SIGKILL, ...)` with whatever output arrived, because
  `CommandOutcome` carries no cancel flag (adding one would break every app's exhaustive
  matches), so a caller reads cancellation from `handle.isCanceled`. The flag is set before
  the kill, so it already holds when `done` runs. `run` is unchanged.
- `RunLoopClock`: the live `MenubarClock`, over the system uptime and `Timer`s on the main
  run loop's common modes, so timers keep firing while the menu is open. A repeating timer
  may fire up to `toleranceShare` (a tenth) of its period late, so the system can batch
  wakeups; a one-shot timer fires with no slack, since it times something a person waits
  on. `tolerance(forInterval:repeats:)` is that rule, checked by the smoke target.
- `menuBarWindow(width:)`, and `menuBarWindow()` at `MenuStack.width`: sets `closeMenu` to
  close the menu's own window and fits that window to the content's height, keeping its top
  edge.

An app MUST install `menuBarWindow()` once, on the outermost view of its window-style
menu-bar extra:

```swift
MenuBarExtra { MenuContent().menuBarWindow() } label: { ... }
```

A tray's menu, drawn in the kit's frame:

```swift
MenuStack {
  TitleRow(title: title, version: version)
  MenuSection(header: "STATUS", isEmpty: lines.isEmpty, whenEmpty: .message("None")) {
    ForEach(lines, id: \.label) { StatusRow(label: $0.label, value: $0.value) }
  }
  MenuSection(
    header: "AGENTS", isEmpty: shown.isEmpty && folded.isEmpty, whenEmpty: .message("None")
  ) {
    ForEach(shown, id: \.name) { row in
      OpensPage(path: page) {
        HealthRow(light: row.light, name: row.name, detail: row.detail, help: nil)
      }
    }
    FoldDisclosure(count: folded.count, noun: "healthy") { ... }
    MoreOnPage(count: cut, path: page)
  }
  MenuGroup {
    PageAction(title: "Open status page", symbol: "doc.text.magnifyingglass", path: page)
    MenuItem(title: "Quit", symbol: "power", shortcut: "q") { MenuActions.quit() }
  }
}
```

Without it `closeMenu` does nothing, so no `MenuItem` closes the menu, and the window never
shrinks to a shorter menu.

A warden's mark is the kit's frame with the warden's own sign, which stays in that tray's
core; any other app's mark stays wholly its own.
