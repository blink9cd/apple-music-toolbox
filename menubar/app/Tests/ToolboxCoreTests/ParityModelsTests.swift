import Foundation
import MenubarKitCore
import Testing
import ToolboxCore

private let paritySettings = ToolboxSettings(
  format: 1,
  python: "/usr/local/bin/python3",
  menubarScript: "/opt/toolbox/menubar/menubar.py",
  stateFile: "/var/tmp/amt/state.json",
  statusHTML: "/var/tmp/amt/status.html",
  watchPaths: [])

@Test func lifecycleAndRepairCommandsMatchCLIShape() {
  #expect(
    ToolboxCommands.manageComponent(paritySettings, component: .runner, action: .reinstall)
      == Command(
        executable: "/usr/local/bin/python3",
        arguments: [
          "/opt/toolbox/menubar/menubar.py", "--mode", "manage-component",
          "--component", "runner", "--action", "reinstall",
        ],
        timeoutSeconds: 360))
  #expect(
    ToolboxCommands.repairSettings(paritySettings).arguments == [
      "/opt/toolbox/menubar/menubar.py", "--mode", "repair-settings",
    ])
  #expect(
    ToolboxCommands.fixTokenPermissions(paritySettings).arguments == [
      "/opt/toolbox/menubar/menubar.py", "--mode", "fix-token-permissions",
    ])
}

@Test func systemSettingsPaneDetectionCoversAutomationAndFDA() {
  #expect(
    SystemSettingsPane.recommended(for: "Automation of Music is denied") == .automation)
  #expect(
    SystemSettingsPane.recommended(for: "Music has not answered for 20 s") == .automation)
  #expect(
    SystemSettingsPane.recommended(for: "requires Full Disk Access") == .fullDiskAccess)
  #expect(
    SystemSettingsPane.recommended(for: "All healthy") == nil)
  #expect(SystemSettingsPane.automation.url.scheme == "x-apple.systempreferences")
  #expect(SystemSettingsPane.fullDiskAccess.url.scheme == "x-apple.systempreferences")
  #expect(SystemSettingsPane.automation.buttonTitle == "Open Automation Settings")
  #expect(SystemSettingsPane.fullDiskAccess.buttonTitle == "Open Full Disk Access Settings")
  #expect(LifecycleTarget.allCases.count == 5)
  for target in LifecycleTarget.allCases {
    #expect(target.id == target.rawValue)
    #expect(!target.title.isEmpty)
  }
}

@Test func workflowExtrasAndExportOkOpenOutputWork() throws {
  #expect(WorkflowArgsBuilder.auditFileExtension(for: "text") == "txt")
  #expect(WorkflowArgsBuilder.auditFileExtension(for: "json") == "json")
  #expect(WorkflowArgsBuilder.auditFileExtension(for: "html") == "html")

  let tagWhole = try WorkflowArgsBuilder.tagRefresh(
    wholeLibrary: true, albums: [], tracks: [], tracksFrom: "", dryRun: false,
    batchSize: 50, missingList: "/tmp/ignored.txt", remainingList: "/tmp/ignored2.txt")
  #expect(tagWhole.contains("\"batch_size\":50"))
  #expect(!tagWhole.contains("missing_list"))

  let tagExplicit = try WorkflowArgsBuilder.tagRefresh(
    wholeLibrary: false, albums: ["/A"], tracks: ["/B.mp3"], tracksFrom: "", dryRun: true,
    batchSize: 50, missingList: "/tmp/m.txt", remainingList: "/tmp/r.txt")
  #expect(tagExplicit.contains("\"missing_list\":\"/tmp/m.txt\""))
  #expect(tagExplicit.contains("\"remaining_list\":\"/tmp/r.txt\""))
  #expect(!tagExplicit.contains("batch_size"))

  let backupJSON = try WorkflowArgsBuilder.backupCheck(
    useConfig: false, paths: ["/Music"], maxBackupAgeDays: 7, recordStatus: true, format: "json")
  #expect(backupJSON.contains("\"record_status\":true"))

  let backupFromConfig = try WorkflowArgsBuilder.backupCheck(
    useConfig: true, paths: ["/Ignored"], maxBackupAgeDays: 7, recordStatus: false, format: "text")
  #expect(backupFromConfig.contains("\"use_config\":true"))
  #expect(backupFromConfig.contains("\"paths\":[]"))
  #expect(!backupFromConfig.contains("max_backup_age_days"))

  let curationJSON = try WorkflowArgsBuilder.curationExport(
    useConfig: false, output: "", outputDir: "/Backups", keep: 14, ifRunning: true)
  #expect(curationJSON.contains("\"output_dir\":\"/Backups\""))

  let curationOutputOnly = try WorkflowArgsBuilder.curationExport(
    useConfig: false, output: "/tmp/out.json", outputDir: "", keep: 14, ifRunning: false)
  #expect(curationOutputOnly.contains("\"output\":\"/tmp/out.json\""))
  #expect(!curationOutputOnly.contains("output_dir"))
  #expect(!curationOutputOnly.contains("keep"))

  let curationFromConfig = try WorkflowArgsBuilder.curationExport(
    useConfig: true, output: "/tmp/ignored.json", outputDir: "/Ignored", keep: 14, ifRunning: false)
  #expect(curationFromConfig.contains("\"use_config\":true"))
  #expect(!curationFromConfig.contains("\"output\""))

  let statsJSON = try WorkflowArgsBuilder.albumStats(
    artist: "Artist", album: "Album", favoriteMinStars: 4)
  #expect(statsJSON.contains("\"favorite_min_stars\":4"))
}

@Test func workflowExportOkOpenOutputAndDoctorCheckWork() throws {
  let failedImportJSON = Data(
    """
    {
      "workflow": "play_count_baseline", "ok": false, "export_ok": true, "exit_code": 0,
      "summary": "Exported", "stdout": "", "stderr": "",
      "output_path": "/tmp/base.json",
      "import_result": {
        "ok": false, "exit_code": 2, "summary": "missing", "stdout": "", "stderr": ""
      }
    }
    """.utf8)
  let failedImport = try ToolboxDecoders.decodeWorkflowResult(failedImportJSON)
  #expect(!failedImport.succeeded)
  #expect(failedImport.canOpenOutput)

  let baselineImportFallbackJSON = Data(
    """
    {
      "workflow": "play_count_baseline", "ok": false, "export_ok": false, "exit_code": 2,
      "summary": "Import failed", "stdout": "", "stderr": "",
      "output_path": "/tmp/base.json",
      "import_result": {
        "ok": false, "exit_code": 2, "summary": "missing", "stdout": "", "stderr": ""
      }
    }
    """.utf8)
  let baselineImportFallback = try ToolboxDecoders.decodeWorkflowResult(baselineImportFallbackJSON)
  #expect(baselineImportFallback.canOpenOutput)

  let backupFindingsJSON = Data(
    """
    {
      "workflow": "backup_check", "ok": false, "exit_code": 1, "summary": "1 offloaded",
      "stdout": "", "stderr": "", "output_path": null, "import_result": null
    }
    """.utf8)
  let backupFindings = try ToolboxDecoders.decodeWorkflowResult(backupFindingsJSON)
  #expect(backupFindings.hasFindings)
  #expect(!backupFindings.canOpenOutput)

  let directCheck = DoctorCheck(
    id: "python", title: "Python", status: .healthy, detail: "3.14", actionID: "repair")
  #expect(directCheck.id == "python")
  #expect(directCheck.actionID == "repair")
}

private let runnerReasonsStateJSON = Data(
  """
  {
    "format": 1,
    "generated_at": "2026-12-13T16:00:00Z",
    "runner": {
      "installed": true,
      "healthy": false,
      "summary": "signature fails",
      "app_path": "/Applications/Runner.app",
      "reasons": ["signature fails", "earlier copy remains"],
      "problems": [
        {"text": "signature fails", "verdict": "attention", "cause": "runner: sig"}
      ],
      "unchecked": false,
      "unchecked_topics": []
    },
    "jobs": [
      {
        "id": "curation_export", "title": "Curation Export",
        "label": "local.music-curation-export.daily",
        "kind": "scheduled", "installed": true, "verdict": "healthy", "summary": "ok",
        "reasons": [], "last_activity_at": null, "schedule": null, "log_path": null
      }
    ]
  }
  """.utf8)

@Test func runnerReasonsDecodeCleanly() throws {
  guard case .loaded(let state) = ToolboxState.read(.data(runnerReasonsStateJSON)) else {
    Issue.record("expected state to load")
    return
  }
  #expect(state.runner.reasons == ["signature fails", "earlier copy remains"])
  #expect(state.runner.problems.count == 1)

  var watch = StateWatch()
  let standing = watch.read(.loaded(state), at: 0)
  var utc = Calendar(identifier: .gregorian)
  utc.timeZone = TimeZone(secondsFromGMT: 0) ?? .current
  let menu = MenuModel.build(
    MenuInput(
      state: standing, disabledLabels: [:], now: state.generatedAt, calendar: utc,
      version: "0.1.0", refreshing: false, refreshFailed: false, canRunCommands: true))
  #expect(menu.runner?.active.count == 1)
  #expect(menu.acknowledgeable == 1)
}

@Test func legacyCopyDetectionMatchesRunnerWording() {
  #expect(LifecycleAction.suggestsRetireLegacy("an earlier copy remains at /x"))
  #expect(LifecycleAction.suggestsRetireLegacy(["ok", "use Retire Legacy in the Toolbox app"]))
  #expect(!LifecycleAction.suggestsRetireLegacy(["Runner signed and ready"]))
}
