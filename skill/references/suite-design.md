# Suite design, testing and Exchange readiness

## Contents
1. Naming and module split
2. Cost tiers — the axis that decides architecture
3. Instance identity
4. Making the suite self-applying
5. Where to put the credentials (one resource vs many)
6. Conditional datapoints
7. Topology
8. Local testing
9. Verification discipline
10. Exchange / Community readiness checklist
11. Resources with no address of their own; Enhanced Script NetScans

## 1. Naming and module split

Mirror LogicMonitor's own suite for the nearest product (VMware vSphere, Hyper-V, Nutanix):
- `Vendor_Product_Component` names with human `displayedAs` ("Vendor Product Guest Performance").
- **Capacity, performance and status are separate modules** — they want different intervals and alert
  postures (status flaps matter immediately; CPU spikes need a trigger interval).
- PascalCase datapoints; camelCase gets flagged in review.
- One `group` for the suite; ERI PropertySources go in group `ERI`.

## 2. Cost tiers

Classify every candidate metric by API calls per collection interval:

| Cost | Meaning | Treatment |
|---|---|---|
| O(1) | one call, any size | can join any module already making that call |
| O(members) | one call per host/node | fine; filter to reachable members, per-member `try` |
| O(instances) | one call per VM/object | its own module, long interval (≥15m), ideally opt-in |

Scope ("is it worth monitoring") and cost ("what does it do to the architecture") are independent —
sort the backlog on both. The single biggest win is usually finding the **bulk endpoint** that returns
every object with its metrics in one call, and building BatchScripts on it. Also mine responses you
already fetch: fields parsed and discarded are free datapoints.

If an endpoint returns cluster-wide data from any member, call it once (first member that answers,
then `break`) — it's O(1) even though it looks like fan-out.

## 3. Instance identity

- Wildvalue from the target's own stable, unique id; never from location (current host) for things
  that move. A migrating VM whose id embeds the host is deleted and rediscovered on every move —
  history, SDTs and thresholds lost.
- Things that are physically bound (a disk, a cert, a service on a host) **should** include the host,
  or they collide across hosts.
- Carry mutable context (current host, pool, tags) as **instance properties**, which may change freely.
- Changing a scheme orphans every existing instance in every end-user portal: change AD and collection
  together, and call it out in release notes.

## 4. Making the suite self-applying

Published modules don't ask users to hand-set a flag on every resource. Pattern:
- `addCategory_<Product>` PropertySource, `AppliesTo: true()`, probes the target with the configured
  credential and prints `system.categories=<Product>` plus useful facts (version, clustered).
- Completely silent (exit 0, no output) on non-targets, missing credentials and every error path.
- Every other module: `AppliesTo: hasCategory("<Product>")`, optionally `&& vendor.clustered == "true"`.
- **A PropertySource can add a category but never remove one** **[portal, 2026-10-21]**. Once
  `addCategory_<Product>` has set it, the category stays when the PropertySource later goes silent
  (its credential removed, the host repurposed), so every module keeps applying and failing there,
  and its old instances stay. Document the manual removal step for anything that moves the
  credential, or design the category to follow something set explicitly (a NetScan, an operator)
  rather than inferred.
- **The same holds for ERI keys** **[portal, 2026-10-25]**. Keys an ERI PropertySource stamped stay
  in the resource's `predef.externalResourceID` after its AppliesTo stops matching (an opt-in flag
  set to `false` for over 14 hours left both Proxmox node keys in place, across runs of the other
  ERI modules on that resource, so no rebuild drops them), and the portal refuses to delete
  that auto property. So **don't make an ERI module, or the TopologySource it serves, opt-in**: a
  flag is an on-switch, never an off-switch. LogicMonitor's own topology modules have no flag
  (`VMware_vSphere_VirtualMachine_Topology`, `addERI_ESXi`, `HyperV_Topology`, `addERI_HyperV`,
  `addERI_Linux`, `addERI_Windows` all apply on what already marks the host as the product), so
  stale keys arise only when a host stops being that product. Select the resources by something
  intrinsic instead (a category, `system.virtualization`, a kernel string in `system.sysinfo`),
  check the selector against guests that share the host's kernel (LXC containers do), and keep keys
  specific enough that a stale one cannot match another object.
- Net effect: **setting the credential property on a resource is the on-switch.**
- Optional / expensive modules: gate on an explicit property (`&& vendor.perguest.enabled == "true"`)
  rather than shipping them on by default — DataSources only, never topology or ERI modules (above).
  "Expensive" means O(instances) per poll; an hourly O(instances) read is not reason enough.

## 5. Where to put the credentials

When one member answers for the whole cluster, setting the credential on one resource monitors
everything with minimal load; setting it on every member duplicates every instance and every API call
N times. Document the trade-off in the install guide; recommend one resource per cluster, or a
resource group carrying the property.

## 6. Conditional datapoints

Mark a datapoint conditional only when the source genuinely has no value (feature absent, attribute
unreadable, not applicable to this object type). Print nothing → No Data. Pair with an always-emitted
indicator (`FeatureAvailable`, `SmartHealthKnown`) so "unknown" never alerts like "bad". Document each
in `technicalNotes`. Never print 0 to keep a build check quiet.

**A child that only copies its parent's state never alerts; the parent does.** When an instance has no
state of its own and reports its parent's (a VLAN its bridge's, an SDN VNet its zone's, a guest its
host's), giving it the parent's alerting datapoint turns one outage into 1 + N alerts that fire and
clear together and say nothing the parent's alert does not. Report the state on a datapoint without a
threshold (`Active`, a count) so the child still shows the outage, and keep the alerting datapoint on
the parent. LogicMonitor's Dependent Alert Mapping will not fold the copies: it works on resources,
not instances, and only on Ping and Host Status reachability alerts
([doc](https://www.logicmonitor.com/support/dependent-alert-mapping)), so the module is the one place
to stop them. Once the child gains a state of its own (an API that reports it per child), it earns an
alert of its own **[Proxmox v2 design, user, 2026-10-31]**.

## 7. Topology

Worth building only if the related objects are also monitored — as their own resources, or as
DataSource instances carrying an instance-level ERI. Vertices match on ERI keys; the portal draws
only vertices that match a resource's ERI or an instance's (`predef.externalResourceID` /
`predef.externalResourceType` set in Active Discovery, as LM's `VMware_vSphere_VirtualMachineStatus`
does), so objects that are only instances can be mapped **[portal, 2026-10-19]**. An ERI
PropertySource that must change a resource's ERT needs priority 3 or more: the type comes from the
highest-priority entry across all categories, and the built-in `net.l2` entry is priority 2
**[portal, 2026-10-19]**. A vertex carries **one** key: lm.topo joins several into one ID the portal matches only against a resource carrying all of them **[portal, 2026-10-21]**. An edge between two resources other than the one running the TopologySource is drawn, and a resource wins over an instance with the same key; an instance-only guest is drawn under the host it runs on even when another resource holds the instance **[portal, 2026-10-22]**. **A resource a NetScan creates for a guest has no MAC ERI of its own:** it is only pinged, so `net.l2` (fed by SNMP/WMI in-guest data) never stamps its MAC. If the guest vertex is keyed by the bare MAC, the guest's own ERI PropertySource must stamp that bare MAC too, beside any product-prefixed key; otherwise the edge stops at the instance and the resource is drawn alone beside it, which looks like a duplicate on the map **[portal, 2026-10-26]**. See `collector-scripting.md` §9 for mechanics. Topology fan-out (per-VM config reads) is O(instances) —
hourly interval.

**What each map draws.** An edge that joins two instance-only vertices (bridge → VLAN, SDN zone → VNet,
store → pool) is stored and drawn on either instance's own map, but the wide group or cluster map does
not draw it: every edge that map drew had a resource at one end, so the child sat unconnected at the
top **[portal, 2026-10-30; inferred rule from every edge on the screenshots]**. Where a layer should
read in the overview, hang it off a resource where that is true (a zone under each node it spans, not
under the bridge it rides on). The map's **Connections** filter hides edges of a type (all Network
edges at once), but their vertices stay, unconnected; the **Resources** filter picks instances by name,
not by type, so there is no hiding one kind of vertex **[portal, 2026-10-30]**. Say so rather than
promise that unticking a layer gives the old map back.

## 8. Local testing

Nothing about a Collector is needed to test most of a suite:

- **Compile** every assembled script with `groovyc` in `groovy:4-jdk17` (Docker if Groovy isn't local).
- **Mock API harness**: a Groovy program that starts `com.sun.net.httpserver.HttpServer` serving
  recorded responses keyed by `path + '?' + query` exactly as the script requests it; returns **501**
  (not 404) for an unknown key so a missing fixture is obviously a harness gap; checks auth headers.
- Run each assembled script with `new GroovyShell(new Binding([hostProps: ..., taskProps: ...]))
  .evaluate(file)`, capturing stdout/stderr and the return value.
- Assert the **parse contract**, not just success: AD line regex
  `^([A-Za-z0-9_.\-]+)##([^#]*)##([^#]*)####(.*)$`, `auto.key=value` non-blank properties;
  BatchScript `^([A-Za-z0-9_.\-]+)\.([A-Za-z0-9_]+)=(.*)$`; numeric values; every declared
  non-conditional datapoint present per instance; discovered ⇔ collected ids both directions.
- Pin design decisions with fixed assertions: exit 2 on a dead API and on a bad token, bulk endpoint
  used and per-instance endpoint not, templates excluded, ids stable across a simulated migration.
- **Mutation-test the harness**: deliberately reintroduce a known bug and confirm it goes red. A suite
  that can't fail is worse than none.
- Fixture design: include a mix of states (an online and an offline member, both object kinds). Every
  new endpoint needs a fixture before its module can be tested.
- Snippet-dependent scripts (topology/ERI, and any module written snippet-first — see
  `collector-scripting.md` §11) can't run here — keep their target logic in preamble helpers the
  harness can call directly, and keep the snippet calls a thin layer on top.

## 9. Verification discipline

There are three layers, and each proves something different:
1. **Local** (build checks, compile, mock harness) — proves parsing and output shape against your
   fixtures, not the real API's shape and not how the portal parses module JSON.
2. **Portal import** — proves the JSON is accepted; Poll Now shows that each datapoint parses, and
   a row in Raw Data after the first scheduled collection that it actually records (Poll Now stores
   nothing, so dashboards stay blank until then). Only this layer catches post-processor,
   reserved-name and schema-type defects.
3. **Live target** — proves the API shape, permissions, and real values (threshold directions!).

Report which layers a change went through. Keep verification status in one place (a status table in
the design doc), not scattered. A module that hasn't been run against a real target says so in its
`technicalNotes` as an end-user-facing limitation ("Limitation: not yet tested with ...").
`technicalNotes` and script comments ship to every end user: they explain what the module does and
the constraints it honours, as current fact. Dates, spikes, design-doc references and verification
history belong in the design doc.

Things only a live environment shows: threshold **direction** (e.g. whether a "wearout" field is life
used or life remaining), HA/failover behaviour, permission-filtered empties, scale.

## 10. Exchange / Community readiness checklist

- [ ] `Vendor_Product_Component` names, `displayedAs`, single suite `group`, `searchKeywords`
- [ ] `description` and a substantive `technicalNotes` on every module (what it calls, cost, conditional
      datapoints and why, known limits), each field at most 4096 characters
- [ ] Self-applying via `addCategory_*` PropertySource; no manual per-resource flags
- [ ] Credentials in `*.credential` properties (or LM's built-ins like `ssh.pass`); all properties
      documented with defaults; properties a PropertySource sets are documented and referenced
      by their stored `auto.*` names
- [ ] PascalCase datapoints with descriptions and units; correct gauge/derive; no reserved names;
      status codes mapped in `statusDisplayNames`; every datapoint used by a graph, alert or dashboard
- [ ] Unit convention (canonical vs display units) chosen once and stated
- [ ] HTTP client choice recorded; proxy-aware (`proto.http`) if Collectors may sit behind a proxy
- [ ] Sensible default thresholds and `alertBody` text on the datapoints that should alert
- [ ] `useWildValueAsUniqueIdentifier: true` (false on a ConfigSource, whose import refuses true), stable migration-safe wildvalues
- [ ] Auto-delete decided per module: kept (`autoDeleteInstances: true`, read inverted on import) where disappearing is the failure, after 30 days for retired-by-design objects and a `*_Troubleshooter`, never Delete Immediately; non-zero exit on failure
- [ ] Groovy 4 clean, `//!/lib-groovy/v4` header
- [ ] TLS bypass (if any) opt-in and default off
- [ ] Expensive modules on long intervals and/or opt-in
- [ ] Install doc: minimal-privilege account/token on the target, required permissions, which
      resources get the credential, import order (modules → dashboards; ERI before topology),
      verification steps and a troubleshooting section keyed to symptoms
- [ ] Imported and collecting in a real portal; dashboards export-counted
- [ ] No secrets, portal names or end-user data in scripts, fixtures or screenshots

The exact LM Exchange submission flow (publishing from My Module Toolbox, review, locator codes) is
portal-driven and changes; check current LogicMonitor docs rather than relying on this file.

## 11. Resources with no address of their own; Enhanced Script NetScans

Learned building a Proxmox suite whose cluster-level modules wanted a resource for a cluster that
has no address (Proxmox ships no VIP).

- **A resource must answer on its own address, or it is dead.** HostStatus's `idleInterval`
  counts time since the Collector last got data *from the resource*: "Data collected by script
  DataSources does not affect the value of the idleInterval datapoint"
  ([HostStatus](https://www.logicmonitor.com/support/hoststatus-datasource)). A script module
  collecting every minute on a resource with an unresolvable hostname left `heartbeat` frozen and
  `idleInterval` climbing, and so did a `PingMulti-` instance per real address at 0% loss:
  replies from other addresses do not count either **[portal, 2026-10-25]**.
- **A dead resource silences itself.** "When a host goes down, LogicMonitor does not generate a new
  alert (except HostStatus.)" and "All other existing alert notifications from the host are
  suppressed" (same page). So never design an API-only "logical" resource (a cluster, a service
  endpoint) with a hostname that does not answer: its script modules keep collecting, and every
  alert they raise is held back. Disabling HostStatus does not help; LogicMonitor warns against
  customising it. Put such modules on a resource that really answers (a VIP or proxy name if the
  product has one, else a member, with a standby member that collects only while the first is
  down).
- **A borrowed address brings its own monitoring.** A loopback hostname (`127.0.0.x`) answers ping,
  but the resource becomes the Collector's host: LogicMonitor applied its Collector modules, and
  WMI over loopback applied the Hyper-V modules of the Windows host it ran on **[portal,
  2026-10-25]**. A member's real IP attracts that member's modules the same way.
- **Enhanced Script NetScan, observed [portal, 2026-10-25]:**
  - properties go under Resource Credentials Options → *Use custom credentials for this scan* →
    Add, and reach the script as `netscanProps`; a `.credential` value is masked there. Properties
    defined elsewhere in the portal also arrive (one the user never entered did); LM API
    credentials do not arrive unless entered;
  - a property **cannot be saved empty** ("Properties cannot be empty" **[portal, 2026-10-26]**):
    design every property so that *absent* means the default, treat an empty value as absent
    anyway, and tell users to delete a property, not clear it. A debug-console copy that fills
    `hostProps` must skip blank values too;
  - the group paths in each emitted `groupName` are created if missing;
  - "Exclude duplicate IP addresses: Matching any Monitored Resources" (the default) compares the
    emitted hostname *as written*: an entry whose hostname is an existing resource's IP is
    excluded, but its reverse-DNS name is not, and becomes a duplicate. Keep emitted hostnames as
    IPs, or compare addresses in the script. It does not stop the NetScan updating resources it
    created **[portal, 2026-10-26]**; its options are *Matching any monitored resources*, *…already
    discovered by this NetScan*, *…in these resource groups*, *…currently assigned to these
    Collectors* -- no "off": select *in these resource groups* with no group;
  - **adopting a device the NetScan did not create** (one monitored over SNMP, say) needs
    *Criteria for updating Existing Resources* = *All matching resources* and the script to emit it
    under that device's own hostname. The device then gains the emitted properties, categories
    (merged with its own) and group, and keeps its ID and history **[portal, 2026-10-26]**. Under
    the default criteria nothing happens and nothing says so. Give it a stable id property, and on
    later runs keep its portal display name: matched by that id, a script that lets its own name
    win renames the device;
  - **a manual save of a resource detaches it from its NetScan** (the audit log resets
    `scanConfigId` to 0); the NetScan still updates it. **The audit log is not a record of a
    NetScan's updates** (some appear as `System:Netscan` with `NSE=<execution>`, most not), and
    `system.resourceUpdatedOn` does not change on one: to see whether a run updated a resource,
    have it change a value and read the resource. The audit stores dropdown choices as `type=<n>`,
    the option's 1-based position in the list, and NetScan property edits without detail
    **[portal, 2026-10-26]**;
  - a Dry Run reports counts (Scanned / Found / Added) and fills in over a minute or two,
    duplicates first, so a first look under-counts;
  - **a Dry Run looks like a real run in the API [portal, 2026-11-05]:** its execution has
    `status: finished`, `progress.added` above 0 and devices with `status: added`, though nothing
    was added. Its `scanId` contains `-dry-run-` and its device log reads "Device will be added",
    not "Device added". `repeats` shows the NetScan's schedule, not how a run started;
  - **a run still going has `endEpoch` 9223372036854775807** and `status` `scheduled`, then
    `detectProps`, so `endEpoch > 0` does not mean it ended **[portal, 2026-11-05]**;
  - **`/setting/netscans/{id}/executions/{execId}/devices` is the record of what a run did
    [portal, 2026-11-05]:** each row has `ip`, `dns` and `status` (`added`, `updated`, `already
    monitored`), it takes `filter=status:"added"`, and it still lists a device since deleted. It
    has no display name;
  - a resource deleted and then re-emitted comes back **with its old properties and categories**
    from Recently Deleted. To start clean, purge it from Recently Deleted too.
  - **a re-run overwrites and adds, but never removes.** A changed property value is rewritten
    and a new property added; a property the run stops sending keeps its last value; categories
    are merged with what the resource has (one dropped from the output stays, one added by hand
    stays); a resource is added to the groups it is sent with and never taken out of old ones;
    the display name follows every run, on the same resource (matched by hostname). **A new
    hostname is a new resource**: a run that sent a changed hostname created a second resource
    beside the first, without its properties or history; display names are unique, so
    LogicMonitor named it `<hostname>#<collector id>`. Anything whose address can change (a VM on
    DHCP) needs the script to find its existing resource by a stable id property, through the LM
    API, and keep or update that resource's hostname rather than send the new one. So send
    every property on every run with an explicit value (`none`) rather than omitting it, never
    use a category for something that changes (use a property, and AppliesTo on its value), and
    emit only static groups whose membership never changes; group by anything mutable (pool,
    tag, current host) with dynamic groups on a property. A static group that accumulates is an
    access-control leak, since permissions are granted by group;
  - **a run that stops early shows only "Scanned: 0"**: the portal shows a NetScan script's
    stderr nowhere. Run the same script in the Collector debug console (`!groovy`) to see why,
    with the NetScan's properties set into `hostProps` first;
  - `netscanProps` and `hostProps` are `com.santaba.common.util.ParamMap`, **not a
    `java.util.Map`**: `get(key)`, `get(key, default)`, `set(key, value)`, no `put`, no
    iteration. A closure parameter typed `Map` rejects it with a MissingMethodException that
    shows only on a Collector -- test with a get/set-only stand-in. So is every entry of a
    BatchScript's `datasourceinstanceProps` (collector-scripting.md) **[portal, 2026-11-02]**;
  - `lm.api` 0 is a factory, `lmApiSnippetFactory(props, http, lmDebug)`, needing a
    `proto.http` 0 client (`httpSnippetFactory(props)`) and an `lm.debug` 1 logger
    (`debugSnippetFactory(out, debug, log, context)`). Its client **only reads** (device lists,
    lookups by name, hostname or property, `apiGetV2`): a NetScan cannot update a resource
    through it. It reads `lmaccess.id` / `lmaccess.key` itself; the NetScan screen masks
    `lmaccess.key` although it does not end in `.credential`;
  - `lm.cache` 0's `cacheSnippetFactory(lmDebug, context)` gives `cacheSet(key, value, ttlSec)`,
    `cacheGet(key)`, `cacheRemove(key)`, and a value set in one run is there in the next -- the
    way a module keeps state between polls;
- **An embedded script may not exceed 49,135 characters** ("groovyScript field cannot contain
  more than 49135 characters", import API, 2026-10-26). A suite that prepends a shared preamble
  reaches it fast: assemble each module with only the preamble functions its body reaches and
  without comments, and check the length in the build. An embedded NetScan script is
  recommended at 32 KB or less.
- **Data that alerted stays alerted until a value returns inside the threshold.** No Data never
  clears an alert, and an alert cannot be cleared by hand (acknowledging only marks it). A
  module that stops collecting on purpose -- a standby, a feature switched off -- must report
  one healthy poll first, or its open alerts stay forever.
  - "Criteria for updating Existing Resources" picks *which* resources a run may update (all
    matching, those this NetScan discovered (default), members of selected groups, those on
    selected Collectors, none), not how: the merge rules above hold under every option. Under
    the default, a resource the NetScan did not create is never updated, so adopting existing
    resources needs a wider option.

