#!/usr/bin/env python3
"""
Widget builders and a validator for LogicMonitor dashboard exports. Standalone: stdlib only.

Two ways to use it.

As a library -- build a dashboard in Python and render it:

    import sys; sys.path.insert(0, "<skill>/scripts")
    from lm_dashboards import Dashboard, module_ref
    pools = module_ref("TrueNAS Pools", "TrueNAS_Pools")
    d = Dashboard("TrueNAS Overview", "Pool capacity and node CPU.", "TrueNAS")
    d.table(1, 1, 12, 4, "Storage Pools", pools,
            [d.column("UsedPercent", "Used %", warn=80, error=90),
             d.column("CapacityGB", "Capacity", display_type="raw", unit="GB")], top_x=-1)
    d.graph(5, 1, 12, 4, "Node CPU", [d.series(module_ref("TrueNAS Nodes", "TrueNAS_Nodes"),
            "CPUUsagePercent")], vertical_label="%")
    json.dump(d.render(), open("TrueNAS_Overview.json", "w"), indent=2)

As a CLI -- validate any dashboard JSON (hand-written, generated, or exported):

    python lm_dashboards.py check <dashboard.json> [--modules <module.json|dir> ...]

--modules accepts LogicModule export JSON files, directories of them, or a JSON list of
{"name", "displayedAs", "datapoints": [names or {"name": ...}]}. With it, every widget's
"<displayedAs> (<name>)" reference and datapoint name is resolved; without it, only the
schema/vocabulary/grid checks run. Exit 1 on any problem. Widget types and values that only
LM's monitoring-recipes corpus vouches for (gauge, pieChart, text, deviceSLA, gmap; extra
themes; colorBar columns) print as WARN and do not fail the check.

A dashboard is a different resource from a LogicModule: it is imported through
Dashboards > Add > From File rather than My Module Toolbox.

WHERE THE SCHEMA COMES FROM
---------------------------
Every key name, every enum value and every nesting shape below was taken from
LogicMonitor's own published dashboard exports rather than guessed:

    https://github.com/logicmonitor/dashboards  (Apache-2.0)
    Virtualization/Hyper-V.json     cgraph, dynamicTable, noc, alert
    Virtualization/Nutanix.json     bigNumber

That matters for the same reason it matters in build.py: an export format that is
almost right imports cleanly and then renders nothing, and there is no local check that
can tell you. REFERENCE_KEYS and the enum tuples below record what those files actually
contain, so check_dashboard can refuse anything this project invented on its own.

LEGEND CHOICE
-------------
LogicMonitor's VMware and Hyper-V dashboards legend on ##HOSTNAME##, because those
suites give every hypervisor its own resource. When a suite puts many objects on one
resource as *instances*, legend on ##INSTANCE## (the default here) and glob instances
with "*", or every series on the graph gets the same label. Pass legend="##HOSTNAME##"
to series() for one-resource-per-object suites. Both were confirmed in a portal.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

# Widget config key sets, verbatim from the reference exports. A widget this project
# builds must match one of these exactly -- an unexpected key is as likely to break the
# import as a missing one, and neither shows up as an error in the portal.
REFERENCE_KEYS: dict[str, set[str]] = {
    "cgraph": {
        "description", "displaySettings", "graphInfo", "interval", "name", "theme",
        "timescale", "type", "version",
    },
    "dynamicTable": {
        "columns", "dataSourceFullName", "description", "displaySettings", "forecast",
        "interval", "name", "rows", "sortOrder", "theme", "timescale", "topX", "type",
        "version",
    },
    "bigNumber": {
        "bigNumberInfo", "description", "displaySettings", "interval", "name", "theme",
        "timescale", "type", "version",
    },
    "noc": {
        "ackChecked", "description", "displayColumn", "displayCriticalAlert",
        "displayErrorAlert", "displaySettings", "displayWarnAlert", "interval", "items",
        "name", "sdtChecked", "sortBy", "theme", "timescale", "type", "version",
    },
    "alert": {
        "description", "displaySettings", "filters", "interval", "name", "theme",
        "timescale", "type", "version",
    },
}

# A second tier: values and widget types that appear in LogicMonitor's monitoring-recipes
# dashboard skill (schema and templates built from LM's own export corpus,
# github.com/logicmonitor/monitoring-recipes @ a7b45b6) but were never imported and
# re-exported by this project. check_dashboard reports them as WARNINGS, not errors:
# better evidence than an invention, weaker than an import. Promote a value into the
# tuples above only after a portal keeps it.
UNVERIFIED_KEYS: dict[str, set[str]] = {
    "gauge": {
        "colorThresholds", "dataPoint", "description", "displaySettings", "displayType",
        "displayUnit", "interval", "legend", "maxValue", "minValue", "name",
        "peakTimeRange", "showPeak", "theme", "timescale", "type", "version",
    },
    "pieChart": {
        "description", "displaySettings", "interval", "name", "pieChartInfo", "theme",
        "timescale", "type", "version",
    },
    "text": {
        "content", "description", "displaySettings", "interval", "name", "theme",
        "timescale", "type", "version",
    },
    "deviceSLA": {
        "bottomLabel", "calculationMethod", "colorThresholds", "daysInWeek", "description",
        "displayPercentageBar", "displaySettings", "displayType", "interval", "metrics",
        "name", "periodInOneDay", "theme", "timescale", "timezone", "topX", "type",
        "unmonitoredTimeType", "version",
    },
    "gmap": {
        "ackChecked", "description", "displayCriticalAlert", "displayErrorAlert",
        "displaySettings", "displayWarnAlert", "interval", "mapPoints", "name",
        "sdtChecked", "theme", "timescale", "type", "version",
    },
}
# Keys a current portal writes into its own export (santabaRelease 246, Proxmox v2
# dashboards exported 2026-10-27) on top of the reference set: optional, accepted on a
# portal export, never emitted by the builder. "*" applies to every widget type.
PORTAL_EXPORT_KEYS: dict[str, set[str]] = {
    "*": {"isSupportCustomProperty", "supportCustomProperty"},
    "noc": {"displayClearedAlert"},
}
UNVERIFIED_THEMES = (
    "borderPurple", "borderGray", "borderBlue", "solidPurple", "solidGray", "solidBlue",
    "simplePurple", "simpleBlue", "simpleGray", "newBorderGray", "newBorderBlue",
    "newSolidGray", "newSolidBlue", "newSimpleGray", "newSimpleBlue", "newSimpleDarkBlue",
)
UNVERIFIED_DISPLAY_TYPES = ("column",)
UNVERIFIED_COLUMN_DISPLAY_TYPES = ("colorBar",)
UNVERIFIED_TABLE_TOP_X = (10,)

# Enum vocabularies observed in the reference exports. Anything outside these is an
# invention, and inventions are what fail to import.
THEMES = ("newSolidDarkBlue", "newBorderDarkBlue")
TIMESCALES = ("8hour", "12hour", "day", "2days", "7days")
DISPLAY_TYPES = ("line", "area", "stack")
# A dynamicTable column renders as one of these. "number" is NOT one of them -- this
# project invented it, and a portal drops the whole widget rather than reporting it.
COLUMN_DISPLAY_TYPES = ("percent", "raw")
# topX values the reference exports use. A cgraph takes 10 or 25; a dynamicTable takes
# 25 or -1, which means every row. Anything else is an invention, and 20 on a cgraph was
# confirmed in a portal to drop the widget.
CGRAPH_TOP_X = (10, 25)
TABLE_TOP_X = (25, -1)
# Every dynamicTable column in the reference exports carries these bounds, including the
# "raw" ones whose values run far past 100 (Nutanix graphs IOPs this way). They are read
# for the percent bar and ignored otherwise, so they are fixed rather than per-column:
# varying them is one of the things that made a portal refuse to create the widget.
COLUMN_MIN_VALUE = 0
COLUMN_MAX_VALUE = 100
# LogicMonitor severity levels. Only warn and error appear in the reference dashboards'
# colorThresholds, so only those are offered here rather than assuming critical works.
LEVEL_WARN = 2
LEVEL_ERROR = 3

# The portal truncates a dashboard description past this, and says nothing about it.
DESCRIPTION_MAX_CHARS = 256

DEFAULT_THEME = THEMES[0]
GROUP_TOKEN = "##defaultResourceGroup##"
INSTANCE_LEGEND = "##INSTANCE##"

# The grid every LogicMonitor dashboard lays out on.
GRID_COLUMNS = 12


def module_ref(displayed_as: str, name: str) -> str:
    """
    How a widget addresses a LogicModule: "<displayedAs> (<name>)".

    This is a plain string inside the dashboard JSON with nothing enforcing it, so
    renaming a module or its display name breaks every widget that references it and
    reports nothing. check_dashboard resolves these against the module definitions for
    exactly that reason.
    """
    return f"{displayed_as} ({name})"


def parse_module_ref(ref: str) -> str | None:
    """The bare module name out of a "<displayedAs> (<name>)" reference."""
    match = re.search(r"\(([^)]+)\)$", ref)
    return match.group(1) if match else None


class Dashboard:
    """Accumulates widgets, then renders the export dict."""

    def __init__(self, name: str, description: str, group: str,
                 resource_group: str = "*", theme: str = DEFAULT_THEME) -> None:
        self.name = name
        self.description = description
        self.group = group
        self.resource_group = resource_group
        self.theme = theme
        self.widgets: list[dict] = []

    # ------------------------------------------------------------------ placement

    def _place(self, row: int, col: int, sizex: int, sizey: int) -> dict:
        return {"col": col, "sizex": sizex, "row": row, "sizey": sizey}

    def _add(self, row: int, col: int, sizex: int, sizey: int, config: dict) -> None:
        self.widgets.append({"position": self._place(row, col, sizex, sizey),
                             "config": config})

    # -------------------------------------------------------------------- pieces

    def series(self, module: str, datapoint: str, legend: str = INSTANCE_LEGEND,
               display: str = "line", colour: str = "Auto",
               option: str = "custom") -> dict:
        """One series on a cgraph."""
        return {
            "dataPointName": datapoint,
            "instanceName": {"isGlob": True, "value": "*"},
            "dataSourceFullName": module,
            "consolidateFunction": "average",
            "display": {"color": colour, "legend": legend, "type": display,
                        "option": option},
            "name": datapoint,
            "aggregateFunction": "SUM",
            "deviceDisplayName": {"isGlob": True, "value": "*"},
            "deviceGroupFullPath": {"isGlob": True, "value": GROUP_TOKEN},
        }

    def column(self, datapoint: str, label: str, display_type: str = "percent",
               warn=None, error=None, unit: str = "", rounding: int = 2) -> dict:
        """
        One column of a dynamicTable, shaped exactly like the reference exports.

        There is deliberately no way to set the bounds: see COLUMN_MIN_VALUE. A column
        with no thresholds gets an empty list, not null -- null is another value the
        reference exports never contain, and it travels with every column that a portal
        refused, so it is not worth keeping just because it reads more naturally.
        """
        thresholds: list[dict] = []
        if warn is not None:
            thresholds.append({"level": LEVEL_WARN, "threshold": warn, "relation": ">="})
        if error is not None:
            thresholds.append({"level": LEVEL_ERROR, "threshold": error,
                               "relation": ">="})
        return {
            "rpn": "",
            "dataPointName": datapoint,
            "displayType": display_type,
            "minValue": COLUMN_MIN_VALUE,
            "unitLabel": unit,
            "maxValue": COLUMN_MAX_VALUE,
            "colorThresholds": thresholds,
            "columnName": label,
            "enableForecast": False,
            "roundingDecimal": rounding,
        }

    # ------------------------------------------------------------------- widgets

    def graph(self, row: int, col: int, sizex: int, sizey: int, name: str,
              series: list[dict], vertical_label: str, maximum=100, top_x: int = 10,
              timescale: str = "8hour", description: str = "") -> None:
        self._add(row, col, sizex, sizey, {
            "displaySettings": {},
            "name": name,
            "description": description,
            "theme": self.theme,
            "interval": 3,
            "graphInfo": {
                "virtualDataPoints": [],
                "minValue": 0,
                "topX": top_x,
                "maxValue": maximum,
                "dataPoints": series,
                "verticalLabel": vertical_label,
                "aggregate": False,
                "desc": True,
                "scaleUnit": 1000,
                "globalConsolidateFunction": "VaST",
            },
            "type": "cgraph",
            "timescale": timescale,
            "version": 2,
        })

    def table(self, row: int, col: int, sizex: int, sizey: int, name: str, module: str,
              columns: list[dict], top_x: int = 25, timescale: str = "day",
              description: str = "") -> None:
        display_columns = [{
            "visible": True,
            "columnLabel": "Instance",
            "columnSize": 220,
            "columnKey": "device-name-1452842526600",
        }]
        for index, column in enumerate(columns):
            display_columns.append({
                "visible": True,
                "columnLabel": column["columnName"],
                "columnSize": 140,
                "columnKey": str(index),
            })
        self._add(row, col, sizex, sizey, {
            "displaySettings": {"columns": display_columns, "pageSize": "10"},
            "columns": columns,
            "description": description,
            "forecast": {"severity": "warn", "confidence": 70,
                         "timeRange": "Last 30 days", "algorithm": "Linear"},
            "type": "dynamicTable",
            "rows": [{
                "instanceName": "*",
                "label": INSTANCE_LEGEND,
                "deviceDisplayName": "*",
                "groupFullPath": GROUP_TOKEN,
            }],
            "version": 2,
            "topX": top_x,
            "dataSourceFullName": module,
            "sortOrder": "descending",
            "name": name,
            "theme": self.theme,
            "interval": 3,
            "timescale": timescale,
        })

    def numbers(self, row: int, col: int, sizex: int, sizey: int, name: str,
                items: list[tuple], description: str = "") -> None:
        """items: (module, datapoint, label, rounding) per figure, in display order."""
        data_points, number_items = [], []
        for position, (module, datapoint, label, rounding) in enumerate(items, start=1):
            data_points.append({
                "dataPointName": datapoint,
                "instanceName": "*",
                "dataSourceFullName": module,
                "name": datapoint,
                "aggregateFunction": "SUM",
                "deviceGroupFullPath": GROUP_TOKEN,
                "deviceDisplayName": "*",
            })
            number_items.append({
                "dataPointName": datapoint,
                "useCommaSeparators": False,
                "bottomLabel": "",
                "rounding": rounding,
                "position": position,
                "rightLabel": label,
                "colorThresholds": None,
            })
        self._add(row, col, sizex, sizey, {
            "bigNumberInfo": {
                "virtualDataPoints": [],
                "counters": [],
                "dataPoints": data_points,
                "bigNumberItems": number_items,
            },
            "displaySettings": {},
            "name": name,
            "description": description,
            "theme": self.theme,
            "interval": 3,
            "type": "bigNumber",
            "timescale": "day",
            "version": 2,
        })

    def alert_status(self, row: int, col: int, sizex: int, sizey: int, name: str,
                     module_glob: str, group_by: str = "instance") -> None:
        """The noc tile: a coloured grid of current alert state."""
        self._add(row, col, sizex, sizey, {
            "ackChecked": True,
            "displaySettings": {"showTypeIcon": True, "displayAs": "table"},
            "displayWarnAlert": True,
            "description": "",
            "type": "noc",
            "version": 2,
            "displayErrorAlert": True,
            "displayColumn": 2,
            "name": name,
            "displayCriticalAlert": True,
            "theme": self.theme,
            "interval": 3,
            "sortBy": "alertSeverity",
            "timescale": "day",
            "sdtChecked": True,
            "items": [{
                "dataPointName": "*",
                "instanceName": "*",
                "name": INSTANCE_LEGEND,
                "dataSourceDisplayName": module_glob,
                "groupBy": group_by,
                "type": "device",
                "deviceGroupFullPath": GROUP_TOKEN,
                "deviceDisplayName": "*",
            }],
        })

    def alert_table(self, row: int, col: int, sizex: int, sizey: int, name: str,
                    module_glob: str) -> None:
        """The alert list. Column set and visibility copied from the Hyper-V export."""
        columns = [
            ("Severity", "alert-severity", False),
            ("Began", "alert-began", True),
            ("Device/Website", "alert-device", True),
            ("LogicModule", "alert-datasource", True),
            ("Instance", "alert-datasource-instance", True),
            ("Datapoint", "alert-datapoint", True),
            ("Value", "alert-value", True),
            ("Effective Thresholds", "alert-thresholds", True),
            ("Group", "alert-group", False),
            ("Notes", "alert-notes", True),
            ("Acknowledged By", "alert-acked-by", False),
            ("Acknowledged On", "alert-acked-on", True),
            ("Cleared On", "alert-cleared-on", False),
            ("In SDT", "alert-in-sdt", False),
            ("Alert Rule", "alert-rule-name", False),
            ("Escalation Chain", "alert-escalation-chain", False),
            ("Instance Description", "alert-datasource-instance-description", False),
            ("Full Path", "alert-full-path", False),
        ]
        self._add(row, col, sizex, sizey, {
            "displaySettings": {
                "isShowAll": False,
                "showFilter": False,
                "columns": [{"visible": visible, "columnLabel": label,
                             "columnKey": key} for label, key, visible in columns],
                "playSound": {
                    "criticalAlertAudioFileName": "",
                    "errorAlertAudioFileName": "",
                    "warningAlertAudioFileName": "",
                    "shouldPlay": False,
                },
                "fontsize": "normal-font",
                "sort": "-startEpoch",
            },
            "name": name,
            "description": "",
            "theme": self.theme,
            "interval": 3,
            "filters": {
                "severity": "", "sdted": "all", "chain": "", "instance": "",
                "dataPoint": "", "rule": "", "acked": "all",
                "dependencyRoutingState": "", "dependencyRole": "", "host": "",
                "keyword": "", "dataSource": module_glob, "cleared": "no",
                # The group filter is URL-encoded in the reference exports; ##token##
                # becomes %23%23token%23%23.
                "group": "%23%23defaultResourceGroup%23%23*",
            },
            "type": "alert",
            "timescale": "day",
            "version": 2,
        })

    # -------------------------------------------------------------------- render

    def render(self) -> dict:
        return {
            # The portal version that produced the reference export this format was
            # taken from. LogicMonitor stamps it on export and reads it on import.
            "santabaRelease": 169,
            "widgetTokens": [{"name": "defaultResourceGroup",
                              "value": self.resource_group}],
            "name": self.name,
            "description": self.description,
            "overwriteGroupFields": False,
            "widgetsConfigVersion": 2,
            "type": "dashboard",
            "widgets": self.widgets,
            "version": 2,
            "group": {"name": self.group, "fullPath": self.group, "description": ""},
        }


# ------------------------------------------------------------------- validation

# In a widget's script or a dashboard token. REST v3 lists system.categories under
# customProperties, so this filter finds no device and reports no error [portal, 2026-12-10].
CATEGORY_FILTER_WRONG_LIST = re.compile(r'systemProperties\.name:\s*"system\.categories"')


def check_dashboard(label: str, dashboard: dict,
                    modules: dict[str, set[str]] | None,
                    warnings: list[str] | None = None) -> list[str]:
    """
    Cross-check a rendered dashboard against the module definitions and the reference
    schema. `modules` maps "<displayedAs> (<name>)" to that module's datapoint names.
    Returns the problems; values only the monitoring-recipes corpus vouches for are
    appended to `warnings` when a list is passed (and dropped otherwise).

    The expensive failure this guards against is a module or datapoint rename: the
    dashboard keeps importing, the widgets keep rendering, and every one of them is
    empty. Nothing in the portal reports it.
    """
    problems: list[str] = []
    if warnings is None:
        warnings = []
    references: list[tuple[str, str, str]] = []

    description = dashboard.get("description", "")
    if len(description) > DESCRIPTION_MAX_CHARS:
        problems.append(f"{label}: description is {len(description)} characters; the "
                        f"portal truncates past {DESCRIPTION_MAX_CHARS} without saying so")

    texts = [(f"token {t.get('name')!r}", t.get("value")) for t in dashboard.get("widgetTokens") or []]
    texts += [(repr(w["config"].get("name")), w["config"].get("content"))
              for w in dashboard.get("widgets", []) if "config" in w]
    for where, text in texts:
        if isinstance(text, str) and CATEGORY_FILTER_WRONG_LIST.search(text):
            warnings.append(f"{label}: {where} filters devices on systemProperties for "
                            f"system.categories, which REST v3 lists under customProperties; "
                            f"the filter matches nothing and reports no error")

    for widget in dashboard.get("widgets", []):
        if "config" not in widget or "position" not in widget:
            problems.append(f"{label}: widget {widget.get('name', widget.get('id', '?'))!r} is "
                            f"not {{'position': ..., 'config': ...}} as in the reference exports")
            continue
        config = widget["config"]
        kind = config.get("type")
        name = config.get("name", "<unnamed>")

        if kind in UNVERIFIED_KEYS:
            warnings.append(f"{label}: {name!r} is a {kind} widget -- its shape comes from "
                            f"LM's monitoring-recipes templates and has not been import-"
                            f"tested here; count widgets after import")
            expected = UNVERIFIED_KEYS[kind]
        elif kind in REFERENCE_KEYS:
            expected = REFERENCE_KEYS[kind]
        else:
            problems.append(f"{label}: {name!r} has widget type {kind!r}, which appears "
                            f"in no reference export")
            continue
        allowed = expected | PORTAL_EXPORT_KEYS.get(kind, set()) | PORTAL_EXPORT_KEYS["*"]
        if not expected <= set(config) <= allowed:
            extra = sorted(set(config) - allowed)
            missing = sorted(expected - set(config))
            problems.append(f"{label}: {name!r} ({kind}) key set differs from the "
                            f"reference export -- extra={extra} missing={missing}")
        if config.get("theme") in UNVERIFIED_THEMES:
            warnings.append(f"{label}: {name!r} theme {config.get('theme')!r} appears in LM's "
                            f"export corpus but not in an import tested here")
        elif config.get("theme") not in THEMES:
            problems.append(f"{label}: {name!r} theme {config.get('theme')!r} is not one "
                            f"the reference exports use")
        if config.get("timescale") not in TIMESCALES:
            problems.append(f"{label}: {name!r} timescale {config.get('timescale')!r} is "
                            f"not one the reference exports use")

        try:
            problems.extend(_check_kind(label, name, kind, config, references, warnings))
        except (KeyError, TypeError) as exc:
            problems.append(f"{label}: {name!r} ({kind}) is missing a field the reference "
                            f"export carries: {exc}")

        if set(widget["position"]) != {"col", "sizex", "row", "sizey"}:
            problems.append(f"{label}: {name!r} has malformed position keys")

    for module, datapoint, where in references:
        if parse_module_ref(module or "") is None:
            problems.append(f"{label}: {where!r} module reference {module!r} is not "
                            f"'<displayedAs> (<name>)'")
            continue
        if modules is None:
            continue
        if module not in modules:
            problems.append(f"{label}: {where!r} references unknown module {module!r}")
        elif datapoint not in modules[module]:
            problems.append(f"{label}: {where!r} references {module}, which declares no "
                            f"datapoint {datapoint!r}")

    problems.extend(_check_grid(label, [w for w in dashboard.get("widgets", [])
                                        if "config" in w and "position" in w]))
    return problems


def _check_kind(label: str, name: str, kind: str, config: dict,
                references: list, warnings: list[str]) -> list[str]:
    """Per-type checks; appends (module ref, datapoint, widget) tuples to references."""
    problems: list[str] = []
    if kind == "cgraph":
        if config["graphInfo"]["topX"] not in CGRAPH_TOP_X:
            problems.append(f"{label}: {name!r} graph topX "
                            f"{config['graphInfo']['topX']!r} is not one the "
                            f"reference exports use {CGRAPH_TOP_X}")
        for series in config["graphInfo"]["dataPoints"]:
            references.append((series["dataSourceFullName"],
                               series["dataPointName"], name))
            shown = series["display"]["type"]
            if shown in UNVERIFIED_DISPLAY_TYPES:
                warnings.append(f"{label}: {name!r} display type {shown!r} appears in LM's "
                                f"export corpus but not in an import tested here")
            elif shown not in DISPLAY_TYPES:
                problems.append(f"{label}: {name!r} display type {shown!r} is not one the "
                                f"reference exports use")
            # Scope fields on a cgraph are glob objects; plain strings are the bigNumber /
            # table form. [LM recipes]
            for scope in ("instanceName", "deviceDisplayName", "deviceGroupFullPath"):
                if scope in series and not isinstance(series[scope], dict):
                    problems.append(f"{label}: {name!r} cgraph {scope} is "
                                    f"{series[scope]!r}; a cgraph takes "
                                    f'{{"isGlob": true, "value": ...}}')
    elif kind == "dynamicTable":
        if config["topX"] in UNVERIFIED_TABLE_TOP_X:
            warnings.append(f"{label}: {name!r} table topX {config['topX']!r} appears in LM's "
                            f"templates but not in an import tested here")
        elif config["topX"] not in TABLE_TOP_X:
            problems.append(f"{label}: {name!r} table topX {config['topX']!r} is "
                            f"not one the reference exports use {TABLE_TOP_X}")
        for row in config["rows"]:
            if "groupFullPath" not in row:
                problems.append(f"{label}: {name!r} table row scopes its group with "
                                f"{sorted(row)}; dynamicTable rows use groupFullPath "
                                f"(not deviceGroupFullPath)")
        for column in config["columns"]:
            references.append((config["dataSourceFullName"],
                               column["dataPointName"], name))
            problems.extend(_check_column(label, name, column, warnings))
    elif kind == "bigNumber":
        for series in config["bigNumberInfo"]["dataPoints"]:
            references.append((series["dataSourceFullName"],
                               series["dataPointName"], name))
    elif kind == "noc":
        for item in config["items"]:
            if "dataSourceFullName" in item or "dataSourceDisplayName" not in item:
                problems.append(f"{label}: {name!r} noc items name their module with "
                                f"dataSourceDisplayName (a display-name glob), never "
                                f"dataSourceFullName")
    elif kind == "alert":
        settings = config["displaySettings"]
        # Both of these import cleanly and then break the widget at render. [LM recipes]
        if not isinstance(settings.get("sort", ""), str):
            problems.append(f"{label}: {name!r} alert displaySettings.sort must be a string "
                            f"such as '-startEpoch'; an object imports and then crashes "
                            f"the widget at render")
        if "playSound" in settings and not isinstance(settings["playSound"], dict):
            problems.append(f"{label}: {name!r} alert displaySettings.playSound must be an "
                            f"object, not {settings['playSound']!r}")
    elif kind == "gauge":
        point = config["dataPoint"]
        references.append((point["dataSourceFullName"], point["dataPointName"], name))
    elif kind == "pieChart":
        for series in config["pieChartInfo"]["dataPoints"]:
            references.append((series["dataSourceFullName"],
                               series["dataPointName"], name))
    return problems


def _check_column(label: str, widget: str, column: dict, warnings: list[str]) -> list[str]:
    """
    A dynamicTable column, against the reference exports field by field.

    This check exists because every one of these was got wrong at once, and a portal
    reported it only as "Some widgets could not be created due to incompatible version
    or configuration errors" -- on first load, naming no widget. The dashboard imported,
    the offending widgets were silently discarded, and the survivors looked perfect.
    """
    problems: list[str] = []
    where = f"{label}: {widget!r} column {column['columnName']!r}"
    if column["displayType"] in UNVERIFIED_COLUMN_DISPLAY_TYPES:
        warnings.append(f"{where} has displayType {column['displayType']!r}, which appears "
                        f"in LM's export corpus but not in an import tested here")
    elif column["displayType"] not in COLUMN_DISPLAY_TYPES:
        problems.append(f"{where} has displayType {column['displayType']!r}, which "
                        f"appears in no reference export {COLUMN_DISPLAY_TYPES}")
    if not isinstance(column["colorThresholds"], list):
        problems.append(f"{where} has colorThresholds "
                        f"{column['colorThresholds']!r}; the reference exports always "
                        f"carry a list, empty when there are no thresholds")
    if column["minValue"] != COLUMN_MIN_VALUE or column["maxValue"] != COLUMN_MAX_VALUE:
        problems.append(f"{where} has bounds {column['minValue']!r}.."
                        f"{column['maxValue']!r}; every reference column is "
                        f"{COLUMN_MIN_VALUE}..{COLUMN_MAX_VALUE}")
    return problems


def _check_grid(label: str, widgets: list[dict]) -> list[str]:
    """Overlapping widgets render on top of each other rather than erroring."""
    problems: list[str] = []
    occupied: dict[tuple[int, int], str] = {}
    for widget in widgets:
        position = widget["position"]
        name = widget["config"].get("name", "<unnamed>")
        if position["col"] + position["sizex"] - 1 > GRID_COLUMNS:
            problems.append(f"{label}: {name!r} overflows the {GRID_COLUMNS}-column "
                            f"grid (col {position['col']} + {position['sizex']})")
        for row in range(position["row"], position["row"] + position["sizey"]):
            for col in range(position["col"], position["col"] + position["sizex"]):
                if (row, col) in occupied:
                    problems.append(f"{label}: {name!r} overlaps "
                                    f"{occupied[(row, col)]!r} at row {row} col {col}")
                occupied[(row, col)] = name
    return problems


# ------------------------------------------------------------------------ CLI

def load_module_index(paths: list[str]) -> dict[str, set[str]]:
    """
    Map "<displayedAs> (<name>)" -> datapoint names, from module export JSON files,
    directories of them, or a JSON list of {"name", "displayedAs", "datapoints"}.
    Accepts the REST API model too ("displayName", "dataPoints").
    """
    index: dict[str, set[str]] = {}

    def add(defn: dict) -> None:
        if not isinstance(defn, dict):
            return
        name = defn.get("name")
        shown = defn.get("displayedAs") or defn.get("displayName")
        points = defn.get("datapoints") or defn.get("dataPoints") or []
        if name and shown:
            index[module_ref(shown, name)] = {
                p["name"] if isinstance(p, dict) else str(p) for p in points}

    for raw in paths:
        path = Path(raw)
        files = sorted(path.glob("*.json")) if path.is_dir() else [path]
        for file in files:
            data = json.loads(file.read_text(encoding="utf-8"))
            for defn in (data if isinstance(data, list) else [data]):
                add(defn)
    return index


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate LogicMonitor dashboard JSON.")
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("check", help="validate dashboard JSON files")
    check.add_argument("dashboards", nargs="+")
    check.add_argument("--modules", nargs="*", default=None,
                       help="module JSON files/dirs to resolve widget references against")
    args = parser.parse_args(argv)

    index = load_module_index(args.modules) if args.modules else None
    failed = False
    for raw in args.dashboards:
        dashboard = json.loads(Path(raw).read_text(encoding="utf-8"))
        warnings: list[str] = []
        problems = check_dashboard(Path(raw).name, dashboard, index, warnings)
        widgets = len(dashboard.get("widgets", []))
        if problems:
            failed = True
            print(f"FAIL  {raw}  ({widgets} widgets)")
            for problem in problems:
                print(f"  - {problem}")
        else:
            scope = "schema + references" if index is not None else "schema only"
            print(f"{'WARN' if warnings else 'OK  '}  {raw}  ({widgets} widgets, {scope}). "
                  f"After import, count {widgets} widgets in the portal -- dropped ones "
                  f"leave no gap.")
        for warning in warnings:
            print(f"  WARN  {warning}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
