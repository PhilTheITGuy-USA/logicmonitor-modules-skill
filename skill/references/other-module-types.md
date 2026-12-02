# Other module types: Log, Event, Config, Diagnostic, Remediation

Everything here is **[LM recipes]** — from LogicMonitor's `monitoring-recipes` docs and templates
(github.com/logicmonitor/monitoring-recipes @ `a7b45b6`) — not yet imported or run in a portal by
this skill. `lm_lint_module.py` gives these types the shared checks only (secrets, snippets, exit
codes, discovery flags) and says so. Import one, export it again and diff before trusting a shape.

## Choosing a module type

| Collecting | Module | `type` | Import API type |
|---|---|---|---|
| Numeric time series | DataSource | `0` | `datasources` |
| Resource properties / categories / ERIs | PropertySource | `5` | `propertyrules` |
| Relationships | TopologySource | `9` | `topologysources` |
| Searchable logs | **LogSource** — preferred for anything log-like | `10` | `logsources` |
| Alert-only events, never searched | EventSource | `1` | `eventsources` |
| Config file contents, diffed | ConfigSource | `6` | `configsources` |
| Troubleshooting data, on demand or on alert | DiagnosticSource | `11` | `diagnosticsources` |
| A corrective action, on demand or on alert | RemediationSource | `12` | — (not in the import list in `api-and-tooling.md`) |

**LogSource vs EventSource**: prefer LogSource for new work — LM Logs can query, aggregate and alert
on it. EventSource data can only alert; use it only when there is no LM Logs or search is never
needed.

## Output contracts

All JSON output: build it with `groovy.json.JsonOutput.toJson(...)` (or `emit.events(...)`),
never by string concatenation.

| Module | Script prints | Exit code |
|---|---|---|
| LogSource (Script Logs) | `{"events": [{"message": "...", "timestamp": "...", <any fields>}]}` — `message` mandatory, events without one are discarded; `timestamp` optional (defaults to receive time) | **Non-zero discards the whole run's output.** Exit 0 whenever you have events to keep |
| EventSource (`scriptevent`) | `{"events": [{"happenedOn": "...", "severity": "warn\|error\|critical", "message": "...", "Source": "..."}]}` — first three required, `message` ≤ 2000 chars | non-zero = failure |
| ConfigSource, Script | the raw config text | non-zero = failure |
| ConfigSource, BatchScript | `{"data": {"<wildvalue>": {"configuration": "..."}}}` | non-zero = failure |
| DiagnosticSource | `{"data": "...", "format": "markdown"}` (`format` optional; plain text otherwise) | non-zero = failure |
| RemediationSource | as Diagnostic, plus `"remediationStatus": "true"` — a **string**, shown separately in the UI | non-zero = failure |

Limits: EventSource ≤ 50 events per run and ≤ 100 per Collector per minute; ConfigSource ≤ 3 MiB per
config. EventSource `happenedOn` accepts ISO-8601 (with or without zone), HTTP date, ctime and
common-logfile formats.

ConfigSource wildvalues obey the same rules as DataSource wildvalues — fold them, or the instance
reads No Data.

## JSON shapes (from LM's templates)

Common to all: `name`, `description`, `appliesTo`, `group`, `technicalNotes`, plus the
`searchKeywords`/`tags` the template carries. Don't copy `version`, `registryMetadata` or
`integrationMetadata` from an export into a new module.

- **DiagnosticSource / RemediationSource** — no datapoints, no `collectionAttrs`; one
  `"script": {"type": "groovy", "content": "..."}` like a PropertySource.
- **EventSource** — `"collectionMethod": "scriptevent"`, `"collectionAttrs": {"type": "groovy",
  "content": ...}`, plus alert behaviour: `severity`, `clearAfterAck` (bool), `clearAfterMin` (int),
  `doMapping` (bool), optional `alertSubject` / `alertBody`. Non-script EventSources (`wineventlog`,
  …) — clone a portal export, don't hand-author. **A portal's own Script EventSource reads
  differently [portal, 2026-11-05]:** REST and `?format=file` both return `collector: scriptevent`,
  `groovyScript`, `scriptType: embed`, `alertLevel`, `alertEffectiveIval` (minutes), `schedule`
  (seconds), `alertSubjectTemplate`, `alertBodyTemplate` and `suppressDuplicatesES`, with no integer
  `type`. **Create a Script EventSource with `POST /setting/eventsources` in that shape, not with
  `importjson` [portal, 2026-11-05]:** the REST shape fails import with `JSONObject["type"] not
  found` (with `type` added, "JSON could not be read into LogicModule"), and LM's template shape
  above fails with "Non-empty field value required", twice, naming no field. The POST kept
  `schedule` and `suppressDuplicatesES: false`, which the template shape cannot express, and it
  worked with a token holding only `readonly` and `Module Importer`.
- **For a UI import, ship a Script EventSource as XML [portal, 2026-11-12]:** the portal UI's
  import (Modules > My Module Toolbox > Add, from a file) refuses the REST-shape `.json` with
  "Invalid Value", and imports the shape `GET /setting/eventsources/{id}?format=xml` returns:
  `<feed><entry type="preeventsource">` with lower-case tags (`alertlevel` `2` for warn,
  `appliesto`, `collector` `scriptevent`, `alertsubjecttemplate`, `alertbodytemplate`,
  `alerteffectiveival`, `clearafterack`, `suppressduplicates`, `suppressduplicateses`, `tags`,
  `technology`, `doMapping`, `schemaVersion` `3`), and the script as `<params>` of
  `<preeventsourceparam>` name/value/comment entries: `scripttype` `embed`, `scriptgroovy`,
  `windowsscript`, `linuxscript`, `windowscmdline`, `linuxcmdline`, `schedule` (seconds). Over an
  existing EventSource of that name it updated in place, keeping its id. Generate it from a portal
  export, escape the script as XML text, and check it parses back to the same script.
- **Script EventSource duplicates:** LM's docs give no per-event option, saying only that
  suppression is "controlled by the alerts per host", and do not define that. LM's own Cisco DNAC
  EventSource dedupes in its script. Exceeding the EventSource limits pauses processing for a minute
  "without notification" and can drop events, so do not treat an emitted event as a delivered alert.
- **Date a Script event when it is reported, not when its subject happened [portal, 2026-11-05]:** an
  event whose `happenedOn` is older than the clear time raises an alert already cleared, with
  `endEpoch` = `startEpoch` + clear time and an empty `receivedList`, so nobody is notified.
- **Script event alert text [portal, 2026-11-05]:** `alertValue` and `##VALUE##` hold the event as
  `Source:`, `happenedOn:`, `message:` and `severity:` lines. In a module's own `alertBody`, `##MESSAGE##`
  is the event message. In Custom Email Delivery, `##MESSAGE##` is the rendered alert (an `LME<id>
  <subject>` line, that body, then Alert Rule and Recipients lines), `##SOURCE##` is the EventSource's
  name, not the event's `Source`, and `##ALERTBODY##` and `##EVENTMESSAGE##` are blank.
- **ConfigSource** — DataSource-like: `"dataSourceType": 2`, `collectionMethod`, `collectionInterval`,
  `collectionAttrs`, `multiInstance`, `activeDiscovery` (same rules: never Delete Immediately, auto-delete decided per module with `autoDeleteInstances` read inverted on import (module-export-schema.md §3),
  `discoveryInterval` one of `0m`/`15m`/`60m`/`1440m`), `fileFormat` (`arbitrary`, `json`, …) and
  `configChecks`. Ship at least a retrieval check — `{"type": "fetch", "name": "RetrievalTest",
  "severity": "warn", "triggerInterval": 0, "description": ""}` — and an ignore rule for volatile
  lines (timestamps) so every poll isn't a "change". Schedules: 1h default; 4h, 8h, 1d.
  `displayedAs` may hold `-` only as its last character: the portal UI's import refuses
  `F5 BIG-IP Configurations` with "\"-\" is only supported for ConfigSource display name when it
  is the last char" **[portal, 2026-12-02]**; the linter errors on it. The `name` is unaffected.
  `useWildValueAsUniqueIdentifier` must be `false`: the import refuses true with "Wild value as
  unique identifier not supported", code 1001 **[portal, 2026-12-02]**; the linter errors on it.
- **LogSource** — `"type": 10`, `"collectionMethod": "script"`, an **integer** `collectionInterval`
  in the template (unit unconfirmed), `"collectionAttrs": {"type": "groovy", "content": ...,
  "filterOp": "AND", "resourceMappingOp": "AND"}`, `filters`, `logFields` and **`resourceMapping`** —
  keep the `system.deviceId` mapping (`{"key": "system.deviceId", "method": "literal", "value":
  "##system.deviceId##"}`) or imported logs aren't tied to the resource. The linter warns when it is
  missing.
- **`wineventlog` LogSource** [portal export of a `Windows Event Logs` clone that imports,
  2026-11-13] — no script. Top-level keys: `name`, `description`, `appliesTo`, `technicalNotes`,
  `searchKeywords` (`""`), `group` (`""`), `"type": 10`, `"collectionMethod": "wineventlog"`,
  `"collectionInterval": 60`, `"collectionAttrs": {"resourceMappingOp": "OR", "useWrittenTime":
  false, "filterOp": "OR"}`, `filters`, `logFields`, `resourceMapping`, `registryMetadata`, plus
  the optional `version`, `integrationMetadata` and per-entry `originId`. Filters are
  `{"op", "include": "y"|"n", "name", "index": "1".., "comment", "value"}`; logFields
  `{"method": "Attribute"|"Token", "comment", "value", "key"}`; resourceMapping `{"method": "Token",
  "index": "0", "comment", "value": "##system.deviceId##", "key": "system.deviceId"}`.
  **`registryMetadata` is required [portal, 2026-11-13]:** one change at a time from a clone's
  export, dropping it made the portal UI refuse the import with "Invalid File, cannot import into
  LogicModule", code 1500, while dropping `originId`, `version` or `integrationMetadata`, emptying
  AppliesTo or renaming the module were each accepted. **Ship it as `"registryMetadata": {}`**:
  the empty object imported, and so did blanking `authorCompanyUuid`, blanking or replacing
  `currentUuid`/`originalUuid`; every one created a new module, and one carrying an existing
  module's `currentUuid` under a new name did not touch that module [portal, 2026-11-13]. A full
  block is portal-specific: a module built in the editor exports `currentUuid` = `originalUuid`
  (its own id), `locatorId` `""`, `checksum` `""`, `isChangedFromOrigin` `false`, no
  `integrationMetadata`, and the portal's `authorCompanyUuid`; a clone of the core `Windows Event
  Logs` exports `originalUuid` `9Q5RGnfCRJKNkAig1ZUUOw`, `locatorId` `333ZP6` and
  `isChangedFromOrigin` `true`, claiming LM's core module as its origin. Keep both out of a public
  file. The lint errors on a `wineventlog` LogSource without the block. **The
  LogSource editor offers [portal UI, 2026-11-13]:** filter `op` `Equal`, `NotEqual`, `In`,
  `NotIn`, `RegexMatch`, `RegexNotMatch`; filter `name` `Level`, `LogName`, `Message`,
  `SourceName`, `EventId`; Include/Exclude (`include` `y`/`n`); and an AND/OR choice
  (`filterOp`). An `In` filter with a pipe-separated value, a `LogName` filter, `filterOp` `AND`
  and a `{"method": "Static", "value": "<text>", "key": "<field>"}` log field survive an import
  and export unchanged [portal, 2026-11-13], and work on a live domain controller [live target,
  2026-11-13]: `LogName` `Equal` `Security` AND `EventId` `In` 16 pipe-separated IDs let in only
  those events, each mapped to the DC by `system.deviceId` and carrying the static field. A
  Security-log LogSource like this one works alongside the stock module. The stock module excludes `Level` Security Audit Success, so it drops every successful
  audit event (group, user and policy changes): ingest those with a separate LogSource. The linter
  does not ask a non-script LogSource for a script.

## Diagnostic and Remediation runs

Triggered manually from a resource or by an alert's action chain. Only the alert-triggered run has
alert context:

```groovy
if (binding.hasVariable('alertProps') && alertProps.containsKey('alert.datapoint')) {
    def value = alertProps.get('alert.datapoint.value')?.toDouble()
    // targeted path
} else {
    // manual run: no alert context -- do something sensible, don't throw
}
```

Keys include `alert.datapoint`, `alert.datapoint.value`, `alert.severity`, `alert.instance`,
`alert.instance.wildvalue`, `alert.datasource`, `alert.id`, `alert.threshold`, `alert.resource.id`,
`alert.resource.name`, `alert.start.epoch`. Inline `##ALERT.DATAPOINT##`-style tokens also work (and
are the only way in PowerShell); they are empty on manual runs.

A RemediationSource changes the target. Make it idempotent, report what it did in `data`, and say
in `technicalNotes` exactly what it touches and what permission it needs.
