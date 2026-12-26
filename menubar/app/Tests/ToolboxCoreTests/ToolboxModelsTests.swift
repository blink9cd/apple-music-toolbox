import Foundation
import Testing
import ToolboxCore

@Test func toolboxTabsAndConfigTargetsExposeIdentifiers() {
  #expect(ToolboxTab.allCases.count == 5)
  for tab in ToolboxTab.allCases {
    #expect(!tab.title.isEmpty)
    #expect(!tab.symbol.isEmpty)
    #expect(tab.id == tab.rawValue)
  }
  for target in ConfigTarget.allCases {
    #expect(target.id == target.rawValue)
  }
}

@Test func refusedListAndRetryDecodeCleanly() throws {
  let listJSON = """
    {
      "refused_dir": "/var/tmp/refused",
      "entries": [
        {
          "filename": "1700000001-p1-001.json",
          "size_bytes": 256,
          "listened_at": 1700000001,
          "artist_name": "Alpha",
          "track_name": "One",
          "release_name": "Album",
          "findings": ["bad duration"]
        }
      ]
    }
    """
  let list = try ToolboxDecoders.decodeRefusedList(Data(listJSON.utf8))
  #expect(list.refusedDir == "/var/tmp/refused")
  #expect(list.entries.count == 1)
  #expect(list.entries[0].id == "1700000001-p1-001.json")
  #expect(list.entries[0].displayTitle == "Alpha - One")
  #expect(list.entries[0].findings == ["bad duration"])

  let unnamed = RefusedEntry(
    filename: "raw.json",
    sizeBytes: 10,
    listenedAt: nil,
    artistName: "",
    trackName: "",
    releaseName: "",
    findings: [])
  #expect(unnamed.displayTitle == "raw.json")

  let retryJSON = """
    {
      "retried": ["a.json"],
      "failed": [{"filename": "b.json", "error": "missing"}]
    }
    """
  let retry = try ToolboxDecoders.decodeRefusedRetry(Data(retryJSON.utf8))
  #expect(retry.retried == ["a.json"])
  #expect(retry.failed == [RefusedRetryFailure(filename: "b.json", error: "missing")])
}

@Test func backupConfigValidatesAndDecodes() throws {
  let validBackup = BackupCheckConfig(
    paths: ["/Volumes/Music"],
    maxBackupAgeDays: 7,
    maxStatusAgeDays: 2,
    hour: 7,
    minute: 30)
  #expect(validBackup.validationErrors().isEmpty)
  #expect(try validBackup.encodedJSON().contains("/Volumes/Music"))

  let badBackup = BackupCheckConfig(
    paths: [], maxBackupAgeDays: -1, maxStatusAgeDays: 0, hour: 24, minute: 60)
  #expect(badBackup.validationErrors().count == 5)

  let badBackupPath = BackupCheckConfig(
    paths: ["-bad", "relative", "/bad\npath"],
    maxBackupAgeDays: 0,
    maxStatusAgeDays: 1,
    hour: 0,
    minute: 0)
  #expect(badBackupPath.validationErrors().count == 3)

  let envelopeJSON = """
    {
      "target": "backup_check",
      "exists": true,
      "path": "/var/tmp/config.json",
      "config": {
        "paths": ["/Volumes/Music"],
        "max_backup_age_days": 7,
        "max_status_age_days": 2,
        "hour": 7,
        "minute": 30
      }
    }
    """
  let env = try ToolboxDecoders.decodeBackupConfig(Data(envelopeJSON.utf8))
  #expect(env.exists)
  #expect(env.config == validBackup)
}

@Test func curationConfigValidatesAndDecodes() throws {
  let validCuration = CurationExportConfig(
    outputDir: "/Volumes/Backups/curation",
    keep: 30,
    maxAgeDays: 7,
    hour: 7,
    minute: 0)
  #expect(validCuration.validationErrors().isEmpty)
  #expect(try validCuration.encodedJSON().contains("/Volumes/Backups/curation"))

  let badCuration = CurationExportConfig(
    outputDir: "relative", keep: -1, maxAgeDays: 0, hour: -1, minute: 99)
  #expect(badCuration.validationErrors().count == 5)

  let controlCuration = CurationExportConfig(
    outputDir: "/bad\u{0007}path", keep: 0, maxAgeDays: 1, hour: 0, minute: 0)
  #expect(controlCuration.validationErrors().count == 1)

  let envelopeJSON = """
    {
      "target": "curation_export",
      "exists": false,
      "path": "/var/tmp/curation.json",
      "config": {
        "output_dir": "",
        "keep": 30,
        "max_age_days": 7,
        "hour": 7,
        "minute": 0
      }
    }
    """
  let env = try ToolboxDecoders.decodeCurationConfig(Data(envelopeJSON.utf8))
  #expect(!env.exists)
  #expect(env.config.keep == 30)
}

@Test func baselineConfigValidatesAndDecodes() throws {
  let validBaseline = PlayCountBaselineConfig(maxAgeDays: 7, hour: 7, minute: 15)
  #expect(validBaseline.validationErrors().isEmpty)
  #expect(try validBaseline.encodedJSON().contains("\"max_age_days\":7"))

  let badBaseline = PlayCountBaselineConfig(maxAgeDays: 0, hour: -1, minute: 99)
  #expect(badBaseline.validationErrors().count == 3)

  let envelopeJSON = """
    {
      "target": "play_count_baseline",
      "exists": false,
      "path": "/var/tmp/baseline.json",
      "config": {
        "max_age_days": 7,
        "hour": 7,
        "minute": 15
      }
    }
    """
  let env = try ToolboxDecoders.decodeBaselineConfig(Data(envelopeJSON.utf8))
  #expect(!env.exists)
  #expect(env.config == validBaseline)
}

@Test func workflowBuildersCoverAllArguments() throws {
  #expect(WorkflowKind.allCases.count == 7)
  for kind in WorkflowKind.allCases {
    #expect(!kind.title.isEmpty)
    #expect(kind.id == kind.rawValue)
  }
  let tagWhole = try WorkflowArgsBuilder.tagRefresh(
    wholeLibrary: true, albums: [], tracks: [], tracksFrom: "", dryRun: true)
  #expect(tagWhole.contains("\"whole_library\":true"))

  let tagExplicit = try WorkflowArgsBuilder.tagRefresh(
    wholeLibrary: false,
    albums: ["/Music/A"],
    tracks: ["/Music/01.mp3"],
    tracksFrom: "/tmp/list.txt",
    dryRun: false)
  #expect(tagExplicit.contains("\"/Music/A\""))

  let libJSON = try WorkflowArgsBuilder.libraryAudit(
    library: "/Music", format: "html", report: "/tmp/a.html", decode: true)
  #expect(libJSON.contains("\"decode\":true"))

  let libMinimal = try WorkflowArgsBuilder.libraryAudit(
    library: "/Music", format: "text", report: "", decode: false)
  #expect(libMinimal.contains("\"format\":\"text\""))

  let phoneJSON = try WorkflowArgsBuilder.phoneAudit(
    format: "json", report: "/tmp/p.json", udid: "UDID1")
  #expect(phoneJSON.contains("\"udid\":\"UDID1\""))

  let phoneMinimal = try WorkflowArgsBuilder.phoneAudit(format: "text", report: "", udid: "")
  #expect(phoneMinimal.contains("\"format\":\"text\""))

  let baselineJSON = try WorkflowArgsBuilder.playCountBaseline(
    output: "/tmp/base.json", autoImport: true)
  #expect(baselineJSON.contains("\"auto_import\":true"))
}

@Test func workflowResultAndDoctorReportDecodeCleanly() throws {
  let resultJSON = """
    {
      "workflow": "play_count_baseline",
      "ok": true,
      "exit_code": 0,
      "summary": "Done",
      "stdout": "out",
      "stderr": "",
      "output_path": "/tmp/base.json",
      "import_result": {
        "ok": true,
        "exit_code": 0,
        "summary": "Imported",
        "stdout": "",
        "stderr": ""
      }
    }
    """
  let res = try ToolboxDecoders.decodeWorkflowResult(Data(resultJSON.utf8))
  #expect(res.succeeded)
  #expect(!res.hasFindings)
  #expect(res.canOpenOutput)
  #expect(res.importResult?.summary == "Imported")

  let auditFindingsJSON = """
    {
      "workflow": "library_audit", "ok": false, "exit_code": 1, "summary": "3 findings",
      "stdout": "", "stderr": "", "output_path": "/tmp/audit.html", "import_result": null
    }
    """
  let auditFindings = try ToolboxDecoders.decodeWorkflowResult(Data(auditFindingsJSON.utf8))
  #expect(auditFindings.hasFindings)
  #expect(auditFindings.canOpenOutput)

  let phoneErrorJSON = """
    {
      "workflow": "phone_audit", "ok": false, "exit_code": 2, "summary": "no device",
      "stdout": "", "stderr": "", "output_path": "/tmp/phone.html", "import_result": null
    }
    """
  let phoneError = try ToolboxDecoders.decodeWorkflowResult(Data(phoneErrorJSON.utf8))
  #expect(!phoneError.hasFindings)
  #expect(!phoneError.canOpenOutput)
}

@Test func doctorReportDecodesCleanly() throws {
  let doctorJSON = """
    {
      "ok": true,
      "checks": [
        {"id": "python", "title": "Python", "status": "ok", "detail": "3.14"},
        {"id": "afc", "title": "afcclient", "status": "warn", "detail": "missing"},
        {"id": "tok", "title": "Token", "status": "error", "detail": "open"}
      ]
    }
    """
  let doc = try ToolboxDecoders.decodeDoctorReport(Data(doctorJSON.utf8))
  #expect(doc.healthy)
  #expect(doc.checks.count == 3)
  #expect(doc.checks[0].status == .healthy)
  #expect(doc.checks[1].status == .warn)
  #expect(doc.checks[2].status == .error)
  #expect(!doc.hasListensmith)

  let withListensmithJSON = """
    {
      "ok": true,
      "checks": [
        {
          "id": "listensmith",
          "title": "Listensmith CLI",
          "status": "ok",
          "detail": "/usr/local/bin/listensmith"
        }
      ]
    }
    """
  let withListensmith = try ToolboxDecoders.decodeDoctorReport(Data(withListensmithJSON.utf8))
  #expect(withListensmith.hasListensmith)

  let warnListensmithJSON = """
    {
      "ok": true,
      "checks": [
        {"id": "listensmith", "title": "Listensmith CLI", "status": "warn", "detail": "Not found"}
      ]
    }
    """
  let warnListensmith = try ToolboxDecoders.decodeDoctorReport(Data(warnListensmithJSON.utf8))
  #expect(!warnListensmith.hasListensmith)
}
