#!/usr/bin/env python3
"""
Self-test for the skill's bundled scripts. Run before committing any change to them:

    python tests/test_tools.py

Known-good input: tests/fixtures/proxmox/ -- 17 of the Proxmox VE v2 suite's built exports
(github.com/PhilTheITGuy-USA/Proxmox-LogicModule.v2, tag v2.5.0, 2026-11-04), the ones a test
names or a dashboard references, imported in a real portal and collecting where the lab has the
feature (it has no Ceph, ZFS or replication), and its two dashboards as the portal exported them. They must
lint with zero errors. tests/fixtures/proxmox-v1/ keeps v1's addCategory_Proxmox_VE, a
known-good PropertySource on AppliesTo true(), a kind v2 does not have.

Known-bad input: each mutation below reintroduces one defect that fails silently in a
portal. Every one must make the tools fail. A checker that cannot go red is worse than none.
"""

from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "skill" / "scripts"
GOOD = ROOT / "tests" / "fixtures" / "proxmox"
GOOD_V1 = ROOT / "tests" / "fixtures" / "proxmox-v1"
NODES = "Proxmox_VE_Cluster_Nodes.json"
TOPOLOGY = "Proxmox_VE_Cluster_Topology.json"
DASHBOARD = GOOD / "dashboards" / "Proxmox_VE.json"
BAD_INPUT = ROOT / "evals" / "inputs" / "Acme_Array_Volumes.json"
LINT = [sys.executable, str(SCRIPTS / "lm_lint_module.py")]
DASH = [sys.executable, str(SCRIPTS / "lm_dashboards.py"), "check"]

failures: list[str] = []


def run(cmd: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True)


def expect(name: str, ok: bool, detail: str = "") -> None:
    print(f"{'PASS' if ok else 'FAIL'}  {name}")
    if not ok:
        failures.append(name)
        if detail:
            print("      " + detail.strip().replace("\n", "\n      ")[:1500])


def load(name: str, where: Path = GOOD) -> dict:
    return json.loads((where / name).read_text(encoding="utf-8"))


GATE = "if (pveHostProp('pve.api.insecure', 'false').toBoolean()) {"


def in_all_scripts(module: dict, old: str, new: str) -> dict:
    m = copy.deepcopy(module)
    m["collectionAttrs"]["content"] = m["collectionAttrs"]["content"].replace(old, new)
    if "activeDiscovery" in m:
        p = m["activeDiscovery"]["params"]
        p["content"] = p["content"].replace(old, new)
    return m


def module_mutations() -> dict[str, dict]:
    nodes = load(NODES)
    m = {}

    x = copy.deepcopy(nodes); x["datapoints"][0]["interpretExpr"] = x["datapoints"][0]["name"]
    m["batchscript datapoint without ##WILDVALUE##."] = x
    x = copy.deepcopy(nodes); x["activeDiscovery"]["deleteInactiveInstances"] = True
    m["AD deleteInactiveInstances on"] = x
    # A troubleshooter's instances are findings, so it auto-deletes -- after 30 days, never
    # immediately: Delete Immediately drops history even for a finding that returns.
    x = copy.deepcopy(nodes); x["name"] = "Proxmox_VE_Troubleshooter"
    x["activeDiscovery"].update(autoDeleteInstances=False, deleteInactiveInstances=True)
    m["troubleshooter deletes immediately"] = x
    # The import reads autoDeleteInstances inverted: true keeps a fixed finding in the tree
    # for good, as the first troubleshooter import did [portal, 2026-11-01].
    x = copy.deepcopy(nodes); x["name"] = "Proxmox_VE_Troubleshooter"
    x["activeDiscovery"].update(autoDeleteInstances=True, deleteInactiveInstances=False)
    m["troubleshooter keeps its findings (autoDeleteInstances true)"] = x
    x = copy.deepcopy(nodes); x["useWildValueAsUniqueIdentifier"] = False
    m["useWildValueAsUniqueIdentifier off"] = x
    x = copy.deepcopy(nodes); x["datapoints"][0]["name"] = "In"; x["datapoints"][0]["interpretExpr"] = "##WILDVALUE##.In"
    m["reserved datapoint name 'In'"] = x
    m["secret property without .credential"] = in_all_scripts(nodes, "pve.token.credential", "pve.token")
    m["TLS bypass ungated"] = in_all_scripts(nodes, GATE, "if (true) {")
    m["TLS bypass property defaults true"] = in_all_scripts(nodes, "'pve.api.insecure', 'false'", "'pve.api.insecure', 'true'")
    x = copy.deepcopy(nodes)
    x["collectionAttrs"]["content"] = x["collectionAttrs"]["content"].replace(GATE, "{")
    m["TLS bypass ungated in one script only"] = x

    ps = load("addCategory_Proxmox_VE.json", GOOD_V1)
    x = copy.deepcopy(ps)
    x["script"]["content"] = x["script"]["content"].replace(
        "System.err.println('Proxmox detection failed: ' + exception.message)",
        "println 'system.categories=ProxmoxVE'")
    m["true() PropertySource prints from catch"] = x
    x = copy.deepcopy(ps); x["collectionInterval"] = 1800
    m["plain PropertySource carries collectionInterval"] = x

    topo = load(TOPOLOGY)
    x = copy.deepcopy(topo); x["collectionAttrs"] = json.loads(x["collectionAttrs"])
    m["TopologySource collectionAttrs as object"] = x
    x = copy.deepcopy(topo); x["type"] = "9"
    m["TopologySource type as string"] = x
    # The import refused 900: "Invalid Duration offset, must be one of [1800, 3600, 14400,
    # 43200]" [portal, 2026-10-29].
    x = copy.deepcopy(topo); x["collectionIntervalSec"] = 900
    m["TopologySource interval the portal refuses"] = x
    # The portal refused to save a TopologySource whose technicalNotes ran to 4302
    # characters: "Field value cannot contain more than 4096 characters" [portal].
    x = copy.deepcopy(topo); x["technicalNotes"] = "x" * 4097
    m["technicalNotes over 4096 characters"] = x
    x = copy.deepcopy(nodes); x["description"] = "x" * 4097
    m["description over 4096 characters"] = x
    # Instance grouping by instance-level property is the pair groupMethod "ilp" +
    # groupExpr <property> [portal export, 2026-10-22]; ilp with no property groups nothing.
    x = copy.deepcopy(nodes); x["activeDiscovery"]["groupMethod"] = "ilp"
    m["groupMethod ilp without groupExpr"] = x
    # Graph lines refer to the graph's own datapoint aliases, which read module datapoints
    # [LM export, portal 2026-10-24]: a broken link at either layer draws nothing.
    x = copy.deepcopy(nodes); x["graphs"][0]["datapoints"][0]["datapointName"] = "NoSuchDatapoint"
    m["graph reads an undeclared datapoint"] = x
    x = copy.deepcopy(nodes); x["graphs"][0]["lines"][0]["datapointName"] = "NoSuchAlias"
    m["graph line names no graph datapoint"] = x
    # statusDisplayNames [LM recipes, portal 2026-10-27]: objects, metricValue a string.
    x = copy.deepcopy(nodes); x["datapoints"][0]["statusDisplayNames"] = [
        {"statusDisplayName": "Offline", "metricValue": 0, "operator": "EQ"}]
    m["status name metricValue as a number"] = x
    x = copy.deepcopy(nodes); x["datapoints"][0]["statusDisplayNames"] = ["Offline", "Online"]
    m["status names as plain strings"] = x
    return m


STATUS_NAMES = [{"statusDisplayName": "Offline", "metricValue": "0", "operator": "EQ"},
                {"statusDisplayName": "Online", "metricValue": "1", "operator": "EQ"}]


def dashboard_mutations() -> dict[str, dict]:
    tier1 = json.loads(DASHBOARD.read_text(encoding="utf-8"))

    def first(d: dict, kind: str) -> dict:
        return next(w for w in d["widgets"] if w["config"]["type"] == kind)["config"]

    m = {}
    x = copy.deepcopy(tier1); first(x, "cgraph")["graphInfo"]["dataPoints"][0]["dataPointName"] = "CPUPercent"
    m["widget names a datapoint the module lacks"] = x
    x = copy.deepcopy(tier1); first(x, "cgraph")["graphInfo"]["dataPoints"][0]["dataSourceFullName"] = "Proxmox VE Nodes (Proxmox_VE_Node)"
    m["widget names a module that does not exist"] = x
    x = copy.deepcopy(tier1); first(x, "cgraph")["graphInfo"]["topX"] = 20
    m["cgraph topX 20"] = x
    x = copy.deepcopy(tier1); first(x, "dynamicTable")["topX"] = 50
    m["table topX 50"] = x
    x = copy.deepcopy(tier1); first(x, "dynamicTable")["columns"][0]["displayType"] = "number"
    m["column displayType number"] = x
    x = copy.deepcopy(tier1); first(x, "dynamicTable")["columns"][0]["colorThresholds"] = None
    m["column colorThresholds null"] = x
    x = copy.deepcopy(tier1); first(x, "dynamicTable")["columns"][0]["maxValue"] = 1000
    m["column bounds not 0..100"] = x
    x = copy.deepcopy(tier1); x["widgets"][1]["position"] = dict(x["widgets"][0]["position"])
    m["overlapping widgets"] = x
    x = copy.deepcopy(tier1); x["description"] = "x" * 300
    m["description over 256 chars"] = x
    x = copy.deepcopy(tier1); x["widgets"][0]["config"]["theme"] = "newBorderTeal"
    m["invented theme"] = x
    x = copy.deepcopy(tier1); x["widgets"][0]["config"]["id"] = 1
    m["extra widget key"] = x
    x = copy.deepcopy(tier1); first(x, "alert")["displaySettings"]["sort"] = {"columnKey": "alert-severity", "order": "descending"}
    m["alert sort as an object"] = x
    x = copy.deepcopy(tier1); first(x, "alert")["displaySettings"]["playSound"] = False
    m["alert playSound as a boolean"] = x
    x = copy.deepcopy(tier1); item = first(x, "noc")["items"][0]
    item["dataSourceFullName"] = item.pop("dataSourceDisplayName")
    m["noc item names dataSourceFullName"] = x
    x = copy.deepcopy(tier1); row = first(x, "dynamicTable")["rows"][0]
    row["deviceGroupFullPath"] = row.pop("groupFullPath")
    m["table row uses deviceGroupFullPath"] = x
    x = copy.deepcopy(tier1); first(x, "cgraph")["graphInfo"]["dataPoints"][0]["instanceName"] = "*"
    m["cgraph scope as a plain string"] = x
    x = copy.deepcopy(tier1); first(x, "cgraph")["displayClearedAlert"] = True
    m["noc-only portal key on a cgraph"] = x
    return m


def dashboard_portal_export_keys() -> dict[str, dict]:
    """Keys a release-246 portal writes into its own export: must pass cleanly."""
    tier1 = json.loads(DASHBOARD.read_text(encoding="utf-8"))
    m = {}
    # The fixture is itself a release-246 export, so it carries these keys already; strip
    # them and put them back, so the case still proves they are accepted, not just present.
    x = copy.deepcopy(tier1)
    for widget in x["widgets"]:
        for key in ("isSupportCustomProperty", "supportCustomProperty", "displayClearedAlert"):
            widget["config"].pop(key, None)
    r = copy.deepcopy(x)
    m["the reference key set alone, without the portal's extra keys"] = r
    for widget in x["widgets"]:
        widget["config"]["isSupportCustomProperty"] = False
        widget["config"]["supportCustomProperty"] = False
        if widget["config"]["type"] == "noc":
            widget["config"]["displayClearedAlert"] = True
    m["isSupportCustomProperty, supportCustomProperty, noc displayClearedAlert"] = x
    return m


def dashboard_corpus_values() -> dict[str, dict]:
    """Values only LM's monitoring-recipes corpus vouches for: must pass, with a WARN."""
    tier1 = json.loads(DASHBOARD.read_text(encoding="utf-8"))

    def first(d: dict, kind: str) -> dict:
        return next(w for w in d["widgets"] if w["config"]["type"] == kind)["config"]

    m = {}
    x = copy.deepcopy(tier1); x["widgets"][0]["config"]["theme"] = "newBorderBlue"
    m["theme newBorderBlue"] = x
    x = copy.deepcopy(tier1); first(x, "dynamicTable")["columns"][0]["displayType"] = "colorBar"
    m["column displayType colorBar"] = x
    x = copy.deepcopy(tier1); first(x, "dynamicTable")["topX"] = 10
    m["table topX 10"] = x
    return m


def dashboard_category_filters() -> dict[str, tuple[dict, bool]]:
    """Device filters on system.categories: a WARN on systemProperties, none on customProperties."""
    tier1 = json.loads(DASHBOARD.read_text(encoding="utf-8"))
    m = {}
    for bucket, warns in (("systemProperties", True), ("customProperties", False)):
        value = f'{bucket}.name:"system.categories",{bucket}.value~"Acme"'
        x = copy.deepcopy(tier1)
        x["widgetTokens"] = [*(x.get("widgetTokens") or []), {"name": "DeviceFilter", "value": value}]
        m[f"{bucket} in a token"] = (x, warns)
        x = copy.deepcopy(tier1)
        bottom = max(w["position"]["row"] + w["position"]["sizey"] for w in x["widgets"])
        x["widgets"].append({
            "position": {"col": 1, "sizex": 12, "row": bottom, "sizey": 4},
            "config": {"type": "text", "name": "Custom", "description": "", "interval": 3,
                       "timescale": "day", "theme": x["widgets"][0]["config"]["theme"], "version": 2,
                       "displaySettings": {}, "content": f"<script>const F = '{value}';</script>"}})
        m[f"{bucket} in a text widget"] = (x, warns)
    return m


SNIPPET_BOOTSTRAP_UNBOUND = (
    "import com.santaba.agent.groovy.utils.GroovyScriptHelper as GSH\n"
    "import com.logicmonitor.mod.Snippets\n"
    "def modLoader = GSH.getInstance(GroovySystem.version).getScript('Snippets', Snippets.getLoader())\n"
    "def emit = modLoader.load('lm.emit', '0')\n")


# Without registryMetadata the portal UI refuses a wineventlog LogSource with code 1500; the
# empty object imports [portal, 2026-11-13].
WINEVENT_REGISTRY = {}


def other_module(kind: int, **extra) -> dict:
    """A minimal module of a type the linter gives shared checks only."""
    m = {"name": "Vendor_Product_Thing", "displayedAs": "Vendor Product Thing",
         "description": "x", "technicalNotes": "x", "appliesTo": 'hasCategory("VendorProduct")',
         "type": kind}
    m.update(extra)
    return m


def rest_eventsource(body: str) -> dict:
    """A Script EventSource as the portal returns it from GET /setting/eventsources/{id}."""
    return {"name": "Vendor_Events", "collector": "scriptevent", "appliesTo": "vendor.id",
            "description": "x", "technology": "x", "alertLevel": "warn", "alertEffectiveIval": 60,
            "scriptType": "embed", "schedule": 900, "groovyScript": "//!/lib-groovy/v4\n" + body}


def other_module_mutations() -> dict[str, dict]:
    nodes = load(NODES)
    groovy = {"type": "groovy", "content": "//!/lib-groovy/v4\nprintln 'x'\nreturn 0\n"}
    m = {}
    x = copy.deepcopy(nodes); x["activeDiscovery"]["discoveryInterval"] = "1d"
    m["discoveryInterval outside 0m/15m/60m/1440m"] = x
    x = copy.deepcopy(nodes)
    x["collectionAttrs"]["content"] = x["collectionAttrs"]["content"].replace(
        "//!/lib-groovy/v4\n", "//!/lib-groovy/v4\n" + SNIPPET_BOOTSTRAP_UNBOUND, 1)
    m["snippets loaded without withBinding"] = x
    # Per loader: the fixture's own bound loader (lower-case `snippets`) with its binding cut.
    bound = "snippets.getLoader()).withBinding(getBinding())"
    assert bound in nodes["collectionAttrs"]["content"], "Nodes fixture no longer carries " + bound
    x = copy.deepcopy(nodes)
    x["collectionAttrs"]["content"] = x["collectionAttrs"]["content"].replace(bound, "snippets.getLoader())")
    m["the script's own snippet loader with its binding removed"] = x
    x = copy.deepcopy(nodes)
    x["collectionAttrs"] = {"type": "powershell",
                            "content": "$secret = '##vendor.api.password##'\nWrite-Output 'x'\nexit 0\n"}
    m["PowerShell token for a secret without .credential"] = x
    # Only LM's exact name is allowed: a near miss is an ordinary unmasked secret.
    x = copy.deepcopy(nodes)
    x["collectionAttrs"]["content"] += "\ndef dbPass = hostProps.get('jdbc.mysql.password')\n"
    m["near miss of LM's jdbc.mysql.pass"] = x
    m["portal-shape EventSource reading a secret without .credential"] = rest_eventsource(
        "def secret = hostProps.get('vendor.api.password')\nreturn 0\n")
    x = copy.deepcopy(nodes); x["appliesTo"] = ""
    m["DataSource with an empty AppliesTo"] = x
    m["wineventlog LogSource without registryMetadata"] = other_module(
        10, collectionMethod="wineventlog", collectionInterval=60,
        resourceMapping=[{"index": "0", "method": "Token", "comment": "",
                          "value": "##system.deviceId##", "key": "system.deviceId"}])
    m["DiagnosticSource script not an object"] = other_module(11, script="println 'x'")
    m["script LogSource with no script"] = other_module(
        10, collectionMethod="script", collectionAttrs={"type": "groovy", "content": ""},
        resourceMapping=[{"index": "0", "method": "Token", "value": "##system.deviceId##",
                          "key": "system.deviceId"}])
    m["ConfigSource deletes instances immediately"] = other_module(
        6, collectionMethod="script", multiInstance=True, collectionAttrs=groovy,
        activeDiscovery={"discoveryMethod": "ad_script", "discoveryInterval": "60m",
                         "deleteInactiveInstances": True, "autoDeleteInstances": True,
                         "params": groovy})
    # The portal UI's import refuses it: "\"-\" is only supported for ConfigSource display name
    # when it is the last char" [portal, 2026-12-02].
    m["ConfigSource display name with a hyphen before its last character"] = other_module(
        6, displayedAs="Vendor BIG-IP Configurations", collectionMethod="script",
        collectionAttrs=groovy)
    # The portal UI's import refuses it: "Wild value as unique identifier not supported",
    # code 1001 [portal, 2026-12-02].
    m["ConfigSource with useWildValueAsUniqueIdentifier true"] = other_module(
        6, collectionMethod="script", multiInstance=True, collectionAttrs=groovy,
        useWildValueAsUniqueIdentifier=True)
    return m


def module_must_pass() -> dict[str, dict]:
    nodes = load(NODES)
    groovy = {"type": "groovy", "content": "//!/lib-groovy/v4\nprintln 'x'\nreturn 0\n"}
    m = {}
    x = copy.deepcopy(nodes)
    x["collectionAttrs"]["content"] += "\ndef sshPass = hostProps.get('ssh.pass')\n"
    m["LM built-in credential property ssh.pass"] = x
    x = copy.deepcopy(nodes)
    x["collectionAttrs"]["content"] += "\ndef dbPass = hostProps.get('jdbc.mysql.pass')\n"
    m["LM MySQL package credential property jdbc.mysql.pass"] = x
    m["minimal DiagnosticSource"] = other_module(11, script=groovy)
    # A wineventlog LogSource carries filters, not a script [LM's Windows Event Logs export].
    m["wineventlog LogSource with no script"] = other_module(
        10, collectionMethod="wineventlog", collectionInterval=60,
        collectionAttrs={"resourceMappingOp": "OR", "useWrittenTime": False, "filterOp": "AND"},
        filters=[{"op": "Equal", "include": "y", "name": "LogName", "index": "1", "value": "Security"}],
        resourceMapping=[{"index": "0", "method": "Token", "value": "##system.deviceId##",
                          "key": "system.deviceId"}],
        registryMetadata=WINEVENT_REGISTRY)
    m["portal-shape EventSource script over 4096 characters"] = rest_eventsource(
        "// padding " + "x" * 5000 + chr(10) + "return 0" + chr(10))
    m["portal-shape EventSource reading lmaccess.key"] = rest_eventsource(
        "def key = hostProps.get('lmaccess.key')\nreturn 0\n")
    x = copy.deepcopy(load(TOPOLOGY)); x["technicalNotes"] = "x" * 4096
    m["technicalNotes of exactly 4096 characters"] = x
    x = copy.deepcopy(nodes)
    x["activeDiscovery"].update(groupMethod="ilp", groupExpr="auto.pve_node")
    m["instances grouped by auto.pve_node (ilp)"] = x
    x = copy.deepcopy(nodes); dp = x["datapoints"][0]
    dp["statusDisplayNames"] = copy.deepcopy(STATUS_NAMES)
    dp["alertBody"] += "\n\nStatus: ##ALERTVALUEDISPLAYSTATUSNAME## (##VALUE##)."
    m["status names, with the name in the alert body"] = x
    x = copy.deepcopy(nodes); x["name"] = "Proxmox_VE_Troubleshooter"
    x["activeDiscovery"].update(autoDeleteInstances=False, deleteInactiveInstances=False)
    m["troubleshooter auto-deletes after 30 days (autoDeleteInstances false)"] = x
    # ##DSIDESCRIPTION## renders the instance description in an alert [portal, 2026-11-01].
    x = copy.deepcopy(nodes); x["datapoints"][0]["alertBody"] += "\n\n##DSIDESCRIPTION##"
    m["alert body carrying the instance description (##DSIDESCRIPTION##)"] = x
    return m


ERI_CALL = "emitEri('proxmoxve', 3, keys, ert"


def module_warns() -> dict[str, tuple[dict, str]]:
    """Heuristic findings: each must pass (exit 0) with a WARN containing the given text."""
    eri = load("addERI_Proxmox_VE_Node.json")
    m = {}
    x = copy.deepcopy(eri)
    assert ERI_CALL in x["script"]["content"], "addERI fixture no longer carries " + ERI_CALL
    x["script"]["content"] = x["script"]["content"].replace(
        ERI_CALL, "emitEri('virt.x', 1, keys, 'VirtualMachineResource'")
    # A LogSource may ship opt-in, AppliesTo empty, so it ingests nothing until the user
    # points it at resources (user, 2026-11-13).
    m["LogSource shipped with an empty AppliesTo"] = (other_module(
        10, appliesTo="", collectionMethod="wineventlog", collectionInterval=60,
        resourceMapping=[{"index": "0", "method": "Token", "comment": "",
                          "value": "##system.deviceId##", "key": "system.deviceId"}],
        registryMetadata=WINEVENT_REGISTRY), "opt-in")
    # The ERT comes from the highest-priority ERI entry across all categories [portal]:
    # at priority 1 the built-in net.l2 entry (priority 2) keeps PhysicalServer.
    m["ERI type override below priority 3"] = (x, "priority")
    # lm.topo joins a vertex's keys into one ID, and the portal then matches only a resource
    # carrying every one of them [portal, 2026-10-21].
    topo = load(TOPOLOGY)
    one_key = "eriPreProcessor([key], lmTopoData.blockedKeys"
    attrs = json.loads(topo["collectionAttrs"])
    assert one_key in attrs["scriptgroovy"], "Topology fixture no longer carries " + one_key
    attrs["scriptgroovy"] = attrs["scriptgroovy"].replace(
        one_key, "eriPreProcessor([key, 'proxmoxve--' + key], lmTopoData.blockedKeys")
    x = copy.deepcopy(topo); x["collectionAttrs"] = json.dumps(attrs)
    m["topology vertex built from two keys"] = (x, "carrying all")
    # AD properties are stored as auto.<key>; a bare name groups nothing.
    x = copy.deepcopy(load(NODES))
    x["activeDiscovery"].update(groupMethod="ilp", groupExpr="pve_node")
    m["ilp groupExpr without the auto. prefix"] = (x, "auto.pve_node")
    # A move up a band restarts the count, so a value crossing the upper line never alerts
    # [portal, 2026-11-05].
    x = copy.deepcopy(load(NODES)); dp = x["datapoints"][0]
    dp.update(threshold="> 5 15", triggerInterval=2)
    m["two levels with a trigger interval"] = (x, "restarts the consecutive-poll count")
    # The portal UI refuses the REST shape with "Invalid Value" and takes the XML export
    # [portal, 2026-11-12].
    m["REST-shape EventSource handed to an importer"] = (
        rest_eventsource("return 0\n"), "format=xml")
    x = copy.deepcopy(load(NODES)); dp = x["datapoints"][0]
    dp["statusDisplayNames"] = copy.deepcopy(STATUS_NAMES)
    dp["alertBody"] = "Proxmox node ##INSTANCE## is offline."
    m["status names the alert body never uses"] = (x, "ALERTVALUEDISPLAYSTATUSNAME")
    # On exit 0 the portal shows no stderr [portal, 2026-10-24]: end-user text must not send
    # the reader to the collection log.
    x = copy.deepcopy(load("Proxmox_VE_Node_Replication.json"))
    dp = next(d for d in x["datapoints"] if d["name"] == "Failed")
    dp["alertBody"] += " The error text is in this module's collection task log."
    m["alert body pointing at the collection log"] = (x, "stderr")
    # Without graphs the portal plots every datapoint on one chart [portal, 2026-10-24].
    x = copy.deepcopy(load("Proxmox_VE_Cluster_Ceph.json")); del x["graphs"]
    m["DataSource with many datapoints and no graphs"] = (x, "no graphs")
    # gray beside green read as one colour in the portal's legend [portal, 2026-10-24].
    x = copy.deepcopy(load("Proxmox_VE_Cluster_StorageCapacity.json"))
    cap = next(g for g in x["graphs"] if g["title"] == "Capacity")
    next(l for l in cap["lines"] if l["color"] == "black")["color"] = "gray"
    m["graph colours gray and green together"] = (x, "read as")
    # A VMDatastore vertex carried by DataSource instances took no edges; StorageVolume did
    # [portal, 2026-10-28].
    x = copy.deepcopy(load("Proxmox_VE_Cluster_StorageCapacity.json"))
    x["activeDiscovery"]["params"]["content"] += "\ndef storeErt = 'VMDatastore'\n"
    m["instance vertex typed VMDatastore"] = (x, "VMDatastore")
    # Likewise a cluster vertex typed HyperVisorCluster; Cluster drew it [portal, 2026-10-28].
    x = copy.deepcopy(load("Proxmox_VE_Cluster_Status.json"))
    x["activeDiscovery"]["params"]["content"] += "\nraw['predef.externalResourceType'] = 'HyperVisorCluster'\n"
    m["instance vertex typed HyperVisorCluster"] = (x, "HyperVisorCluster")
    # autoDeleteInstances false is auto-delete ON after import: every Proxmox module shipped
    # false landed deleting, and a wrong pve.node dropped two pools [portal, 2026-11-01].
    x = copy.deepcopy(load(NODES)); x["activeDiscovery"]["autoDeleteInstances"] = False
    m["AD autoDeleteInstances false (deletes after 30 days)"] = (x, "inverted")
    x = copy.deepcopy(load(NODES)); del x["activeDiscovery"]["autoDeleteInstances"]
    m["AD without autoDeleteInstances"] = (x, "set it")
    # datasourceinstanceProps entries are ParamMaps: a Map filter dropped every instance, and a
    # pulled disk read No Data instead of 0 [portal, 2026-11-02].
    x = copy.deepcopy(load(NODES))
    x["collectionAttrs"]["content"] += BINDING_READ.format(entry="props instanceof Map")
    m["datasourceinstanceProps entries filtered as Map"] = (x, "ParamMap")
    x = copy.deepcopy(load(NODES))
    x["collectionAttrs"]["content"] += "\ndatasourceinstanceProps.each { String name, Map props -> println(props.get('wildvalue')) }\n"
    m["datasourceinstanceProps entry typed Map"] = (x, "ParamMap")
    return m


BINDING_READ = ("\ndef instances = binding.hasVariable('datasourceinstanceProps') ? datasourceinstanceProps : null\n"
                "if (instances instanceof Map) {{ instances.findAll {{ name, props -> {entry} }}.each {{ name, props -> "
                "println(props.get('wildvalue')) }} }}\n")


def main() -> int:
    good_modules = sorted(str(p) for p in GOOD.glob("*.json"))
    r = run(LINT + good_modules)
    errors = [l for l in r.stdout.splitlines() if l.strip().startswith("ERROR")]
    expect(f"{len(good_modules)} known-good modules lint with 0 errors", r.returncode == 0 and not errors,
           "\n".join(errors) or r.stdout + r.stderr)

    good_dash = sorted(str(p) for p in (GOOD / "dashboards").glob("*.json"))
    r = run(DASH + good_dash + ["--modules", str(GOOD)])
    expect(f"{len(good_dash)} known-good dashboards pass with reference resolution", r.returncode == 0,
           r.stdout + r.stderr)

    # Proxmox's PropertySource prints bare pve.* keys, which the portal stores as
    # auto.pve.* [portal]: the lint must name the real property (a warning, not an error).
    r = run(LINT + [str(GOOD / "Proxmox_VE_Info.json")])
    expect("lint names the auto. property a bare PropertySource key becomes",
           r.returncode == 0 and "'auto.pve.version'" in r.stdout, r.stdout)

    r = run(LINT + [str(GOOD / "addERI_Proxmox_VE_Node.json")])
    expect("lint does not warn on the known-good ERI PropertySource's priority",
           r.returncode == 0 and not any(l.strip().startswith("WARN") and "priority" in l
                                         for l in r.stdout.splitlines()), r.stdout)

    r = run(LINT + [str(GOOD / TOPOLOGY)])
    expect("lint does not warn on the known-good TopologySource's one-key vertices",
           r.returncode == 0 and "carrying all" not in r.stdout, r.stdout)

    r = run(LINT + good_modules)
    expect("lint does not warn on the known-good modules' end-user text",
           "collection log" not in r.stdout, r.stdout)
    # From v2.4.0 the fixtures read datasourceinstanceProps as ParamMaps [portal, 2026-11-02].
    expect("lint does not warn on the known-good modules' datasourceinstanceProps reads",
           "ParamMap" not in r.stdout, r.stdout)

    # The fixed read: an entry that answers get(String) is kept, whatever its class.
    with tempfile.TemporaryDirectory() as tmp:
        x = copy.deepcopy(load(NODES))
        x["collectionAttrs"]["content"] += BINDING_READ.format(
            entry="props instanceof Map || (props != null && props.metaClass.respondsTo(props, 'get', 'wildvalue'))")
        path = Path(tmp) / "m.json"
        path.write_text(json.dumps(x), encoding="utf-8")
        r = run(LINT + [str(path)])
        expect("lint does not warn on a datasourceinstanceProps read that accepts ParamMap",
               r.returncode == 0 and "ParamMap" not in r.stdout, r.stdout)

    r = run(LINT + [str(GOOD_V1 / "addCategory_Proxmox_VE.json")])
    expect("known-good true() PropertySource (v1) lints with 0 errors", r.returncode == 0, r.stdout)

    r = run(LINT + [str(BAD_INPUT)])
    # Its auto-delete is planted twice: Delete Immediately (an ERROR) and autoDeleteInstances
    # false, which the import reads as auto-delete on (a WARN).
    expect("planted-bug eval input fails lint", r.returncode == 1 and r.stdout.count("ERROR") >= 4
           and "inverted" in r.stdout, r.stdout)

    # --allow-delete-inactive <name>: a deliberate, named opt-out for one module (the F5
    # ConfigSource deletes a deselected file's instance at discovery, user 2026-12-02). Only the
    # named module is let off, and it still warns.
    with tempfile.TemporaryDirectory() as tmp:
        # Delete Immediately is a sub-option of Automatically Delete Instances, which the import
        # reads inverted: it needs autoDeleteInstances false as well.
        x = copy.deepcopy(load(NODES))
        x["activeDiscovery"].update(deleteInactiveInstances=True, autoDeleteInstances=False)
        path = Path(tmp) / "m.json"
        path.write_text(json.dumps(x), encoding="utf-8")
        r = run(LINT + ["--allow-delete-inactive", x["name"], str(path)])
        expect("lint --allow-delete-inactive <name> lets that module delete immediately, with a WARN",
               r.returncode == 0 and any(l.strip().startswith("WARN") and "--allow-delete-inactive" in l
                                         for l in r.stdout.splitlines()), r.stdout + r.stderr)
        r = run(LINT + ["--allow-delete-inactive", "Some_Other_Module", str(path)])
        expect("lint --allow-delete-inactive for another module still errors",
               r.returncode == 1 and "deleteInactiveInstances is true" in r.stdout, r.stdout + r.stderr)
        x["activeDiscovery"]["autoDeleteInstances"] = True
        path.write_text(json.dumps(x), encoding="utf-8")
        r = run(LINT + ["--allow-delete-inactive", x["name"], str(path)])
        expect("lint --allow-delete-inactive still errors when autoDeleteInstances true leaves auto-delete off",
               r.returncode == 1 and any(l.strip().startswith("ERROR") and "autoDeleteInstances" in l
                                         for l in r.stdout.splitlines()), r.stdout + r.stderr)
        x = copy.deepcopy(load(NODES))
        path.write_text(json.dumps(x), encoding="utf-8")
        r = run(LINT + ["--allow-delete-inactive", x["name"], str(path)])
        expect("lint --allow-delete-inactive on a module that does not delete immediately adds no WARN",
               r.returncode == 0 and "--allow-delete-inactive" not in r.stdout, r.stdout + r.stderr)

    with tempfile.TemporaryDirectory() as tmp:
        for name, module in module_mutations().items():
            path = Path(tmp) / "m.json"
            path.write_text(json.dumps(module), encoding="utf-8")
            r = run(LINT + [str(path)])
            expect(f"lint catches: {name}", r.returncode == 1, r.stdout)
        for name, module in other_module_mutations().items():
            path = Path(tmp) / "m.json"
            path.write_text(json.dumps(module), encoding="utf-8")
            r = run(LINT + [str(path)])
            expect(f"lint catches: {name}", r.returncode == 1, r.stdout)
        for name, module in module_must_pass().items():
            path = Path(tmp) / "m.json"
            path.write_text(json.dumps(module), encoding="utf-8")
            r = run(LINT + [str(path)])
            expect(f"lint accepts: {name}", r.returncode == 0, r.stdout)
        for name, (module, needle) in module_warns().items():
            path = Path(tmp) / "m.json"
            path.write_text(json.dumps(module), encoding="utf-8")
            r = run(LINT + [str(path)])
            expect(f"lint warns but passes: {name}",
                   r.returncode == 0 and any(l.strip().startswith("WARN") and needle in l
                                             for l in r.stdout.splitlines()), r.stdout)
        for name, dash in dashboard_mutations().items():
            path = Path(tmp) / "d.json"
            path.write_text(json.dumps(dash), encoding="utf-8")
            r = run(DASH + [str(path), "--modules", str(GOOD)])
            expect(f"dashboard check catches: {name}", r.returncode == 1, r.stdout)
        for name, dash in dashboard_corpus_values().items():
            path = Path(tmp) / "d.json"
            path.write_text(json.dumps(dash), encoding="utf-8")
            r = run(DASH + [str(path), "--modules", str(GOOD)])
            expect(f"dashboard check warns but passes: {name}",
                   r.returncode == 0 and "WARN" in r.stdout, r.stdout)
        for name, (dash, warns) in dashboard_category_filters().items():
            path = Path(tmp) / "d.json"
            path.write_text(json.dumps(dash), encoding="utf-8")
            r = run(DASH + [str(path), "--modules", str(GOOD)])
            expect(f"dashboard check {'warns on' if warns else 'accepts'} a category filter: {name}",
                   r.returncode == 0 and ("lists under customProperties" in r.stdout) == warns, r.stdout)
        for name, dash in dashboard_portal_export_keys().items():
            path = Path(tmp) / "d.json"
            path.write_text(json.dumps(dash), encoding="utf-8")
            r = run(DASH + [str(path), "--modules", str(GOOD)])
            expect(f"dashboard check passes a portal export's keys: {name}",
                   r.returncode == 0, r.stdout)

    print(f"\n{'ALL PASSED' if not failures else f'{len(failures)} FAILED'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
