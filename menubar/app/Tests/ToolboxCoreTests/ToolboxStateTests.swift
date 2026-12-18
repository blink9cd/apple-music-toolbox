import Foundation
import Testing
import ToolboxCore

private func sampleStateJSON(
  format: Int = 1,
  generatedAt: String = "2026-12-13T16:00:00Z",
  scheduleValue: Any = NSNull(),
  lastActivity: Any = "2026-12-13T15:59:45.500Z"
) -> Data {
  let job: [String: Any] = [
    "id": "scrobbler",
    "title": "Scrobbler",
    "label": "local.listensmith.scrobbler",
    "kind": "daemon",
    "installed": true,
    "verdict": "healthy",
    "summary": "Healthy: idle, queue empty",
    "reasons": [],
    "last_activity_at": lastActivity,
    "schedule": scheduleValue,
    "log_path": "/var/tmp/err.log",
    "details": ["ignored": true],
  ]
  let payload: [String: Any] = [
    "format": format,
    "generated_at": generatedAt,
    "runner": [
      "installed": true,
      "healthy": true,
      "summary": "Runner signed and ready",
      "app_path": "/Applications/Apple Music Toolbox Runner.app",
    ],
    "jobs": [job],
  ]
  guard let data = try? JSONSerialization.data(withJSONObject: payload) else {
    fatalError("invalid fixture")
  }
  return data
}

@Test func validStateDecodesAndComputesStaleness() {
  let loaded = ToolboxState.read(.data(sampleStateJSON()))
  guard case .loaded(let state) = loaded else {
    Issue.record("expected loaded state, got \(loaded)")
    return
  }
  #expect(state.format == 1)
  #expect(state.runner.installed)
  #expect(state.runner.healthy)
  #expect(state.runner.summary == "Runner signed and ready")
  #expect(state.runner.appPath == "/Applications/Apple Music Toolbox Runner.app")
  #expect(state.jobs.count == 1)
  #expect(state.jobs[0].verdict == .healthy)
  #expect(state.jobs[0].kind == .daemon)
  #expect(state.jobs[0].lastActivityAt != nil)
  #expect(state.jobs[0].schedule == nil)
  #expect(state.jobs[0].logPath == "/var/tmp/err.log")

  let freshNow = state.generatedAt.addingTimeInterval(300)
  let staleNow = state.generatedAt.addingTimeInterval(301)
  #expect(!state.isStale(now: freshNow))
  #expect(state.isStale(now: staleNow))
}

@Test func scheduleDecodesStringAndStructuredObjects() {
  if case .loaded(let state) = ToolboxState.read(
    .data(sampleStateJSON(scheduleValue: "Daily at 03:00")))
  {
    #expect(state.jobs[0].schedule == JobSchedule(summary: "Daily at 03:00"))
  } else {
    Issue.record("expected string schedule to decode")
  }

  if case .loaded(let state) = ToolboxState.read(
    .data(sampleStateJSON(scheduleValue: ["hour": 3, "minute": 5])))
  {
    #expect(state.jobs[0].schedule == JobSchedule(summary: "03:05"))
  } else {
    Issue.record("expected hour/minute schedule to decode")
  }

  if case .loaded(let state) = ToolboxState.read(
    .data(sampleStateJSON(scheduleValue: ["time": "04:30"])))
  {
    #expect(state.jobs[0].schedule == JobSchedule(summary: "04:30"))
  } else {
    Issue.record("expected time schedule to decode")
  }

  let badSchedule = ToolboxState.read(.data(sampleStateJSON(scheduleValue: ["unexpected": 1])))
  #expect(badSchedule == .unreadable("state file malformed"))
}

@Test func fileReadAndValidationErrorsAreHandled() {
  #expect(ToolboxState.read(.missing) == .missing)
  #expect(ToolboxState.read(.tooLarge) == .unreadable("state file too large"))
  #expect(ToolboxState.read(.failed("boom")) == .unreadable("state unreadable: boom"))
  #expect(
    ToolboxState.read(.data(Data("not json".utf8))) == .unreadable("state file malformed"))
  #expect(
    ToolboxState.read(.data(sampleStateJSON(format: 9)))
      == .unreadable("state file format 9 is not supported"))
  #expect(
    ToolboxState.read(.data(sampleStateJSON(generatedAt: "not-a-date")))
      == .unreadable("state file malformed"))
  #expect(
    ToolboxState.read(.data(sampleStateJSON(lastActivity: "not-a-date")))
      == .unreadable("state file malformed"))
  if case .loaded(let state) = ToolboxState.read(.data(sampleStateJSON(lastActivity: NSNull()))) {
    #expect(state.jobs[0].lastActivityAt == nil)
  } else {
    Issue.record("expected null last_activity_at to decode as nil")
  }
}
