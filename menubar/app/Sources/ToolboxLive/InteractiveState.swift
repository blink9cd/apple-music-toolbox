// Interactive window form drafts and panel state models for the Apple Music Toolbox app.
//
// Excluded from coverage as part of the ToolboxLive UI state layer.
import Foundation
import ToolboxCore

/// Draft form inputs for the Workflows tab, persisted across tab switches.
public struct WorkflowDrafts: Equatable, Sendable {
  var tagWholeLibrary = true
  var tagAlbums: [String] = []
  var tagNewAlbum = ""
  var tagTracks: [String] = []
  var tagNewTrack = ""
  var tagTracksFrom = ""
  var tagBatchSizeEnabled = false
  var tagBatchSize = 200
  var tagMissingList = ""
  var tagRemainingList = ""
  var tagDryRun = true

  var auditLibraryPath = ""
  var auditFormat = "text"
  var auditReportPath = ""
  var auditDecode = false

  var phoneFormat = "text"
  var phoneReportPath = ""
  var phoneUDID = ""

  var baselineOutputPath = ""
  var baselineAutoImport = false

  var backupUseConfig = true
  var backupCustomPath = ""
  var backupMaxAgeDays = 7
  var backupRecordStatus = false
  var backupFormat = "text"

  var curationUseConfig = true
  var curationOutputDir = ""
  var curationKeep = 30
  var curationIfRunning = true

  var albumStatsArtist = ""
  var albumStatsAlbum = ""
  var albumStatsUseMinStars = false
  var albumStatsMinStars = 4
}

/// Interactive window state grouped cleanly off the menu-bar properties.
public struct InteractiveState {
  public var selectedTab: ToolboxTab = .overview
  var backupConfig = BackupCheckConfig()
  var savedBackupConfig = BackupCheckConfig()
  var backupConfigExists = false
  var curationConfig = CurationExportConfig()
  var savedCurationConfig = CurationExportConfig()
  var curationConfigExists = false
  var baselineConfig = PlayCountBaselineConfig()
  var savedBaselineConfig = PlayCountBaselineConfig()
  var baselineConfigExists = false
  var configLoading = false
  var configSaving = false
  var configError: String?
  var configMessage: String?
  var workflows = WorkflowDrafts()
  var runningWorkflow: WorkflowKind?
  var workflowResults: [WorkflowKind: WorkflowResult] = [:]
  var workflowErrors: [WorkflowKind: String] = [:]
  var doctorReport: DoctorReport?
  var doctorLoading = false
  var doctorError: String?
  var lifecycleBusy = false
  var lifecycleMessage: String?
  var lifecycleError: String?
}
