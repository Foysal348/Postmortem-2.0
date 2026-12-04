/*
 * PostMortem 2.0 - the organ map (task 12.2). Vanilla JS + vendored Cytoscape.js.
 *
 * Listens for "postmortem:patient-loaded" (app.js) and draws the GET
 * /api/patients/{id} payload as a Cytoscape graph plus an accessible organ list.
 * Which classes an element gets comes from window.PostMortemVisual (the mirror of
 * app/visual.py) and the VISUAL_LANGUAGE table; this file only says how each class
 * looks. Text goes in with textContent only; Cytoscape draws labels on a canvas.
 * An organ with an Assumed version (version_source "assumed-latest", R10.2) gets a
 * dashed border on the canvas, "(assumed)" in its label, and "Assumed <version>
 * (newest allowed by <spec>)" in the organ list, so it never reads as a pin.
 *
 * Layout and fit come from window.PostMortemLayout (static/js/layout.js), a pure
 * module tested under Node: requirers above what they require, wide layers wrapped
 * into rows, a free band between rows for vessel labels, label sizes chosen so they
 * render at least 13 px (vessels 12 px) at fit, and a fit that keeps every organ,
 * halo and label inside the canvas. When the what-if banner is showing, the fit
 * leaves room under it so nothing hides behind the banner.
 *
 * Motion encodes data: the breathing period comes from the table through
 * PostMortemVisual.nodeBreathMs (status, and the worst known severity for infected
 * organs), healthy organs barely breathe (STILL_DEPTH), unpinned-ok organs breathe
 * slowly, Unknown organs drift in fog, conflict edges pulse, and after a force
 * remove the dependents that declare the removed package shake once. All of it stops
 * under prefers-reduced-motion; the static styles (shape, colour, thick outline,
 * text) carry the same information.
 *
 * Clicking an organ, or activating its button in the organ list, dispatches
 *   "postmortem:organ-open"  detail = {id, opener, section}
 * Clicking a torn artery (conflict vessel) opens its requirer with section "conflict",
 * so the drawer shows the conflict first.
 * which drawer.js answers by opening the evidence drawer. drawer.js drives the
 * what-if view through window.PostMortem.graph (applySurgery, clearSurgery, fit,
 * focusOrgan). theatre.js drives the after-state overlay (R7.7) through showAfter and
 * clearAfter; the overlay and the what-if view are never shown together.
 */
(function () {
  "use strict";

  var V = window.PostMortemVisual;
  var L = window.PostMortemLayout;
  var PM = window.PostMortem;
  var VL = PM.visualLanguage;

  var KIND_ORDER = ["conflict", "vulnerable", "vulnerable-unknown-severity", "unknown", "unpinned-ok", "healthy"];
  var NODE_SIZE = 88;
  var NODE_FONT = 17;               // base label sizes in model units; layout.js raises them
  var EDGE_FONT = 14;               // so they render >= 13 px / 12 px at fit
  var BREATH_DEPTH = 0.05;          // +-5 % size: a gentle breath, not a bounce
  var STILL_DEPTH = 0.012;          // healthy organs: almost still
  var FOG_PERIOD_MS = 7000;
  var ARTERY_PERIOD_MS = 700;
  var FRAME_MS = 66;                // ~15 fps is plenty for slow motion
  var SHAKE_MS = 1100;
  var SHAKE_PX = 10;
  var DIM_TEXT_OPACITY = 0.8;      // dimmed labels stay above 4.5:1 (tests/unit/test_accessibility.py)
  var BANNER_GAP = 8;
  var HIGHLIGHT = "is-highlighted"; // hover/focus from the organ list (not a data class)

  var SURGERY_CLASSES = Object.keys(VL.surgery).reduce(function (all, kind) {
    return all.concat(VL.surgery[kind].classes);
  }, []).join(" ");
  var REMOVED_CLASS = VL.surgery.removed.classes[0];
  var DIMMED_CLASS = VL.surgery.bystander.classes[0];
  var AFTER_CLASSES = Object.keys(VL.after).reduce(function (all, kind) {
    return all.concat(VL.after[kind].classes);
  }, []).join(" ");
  var AFTER_REMOVED_CLASS = VL.after.removed.classes[0];
  var HEALED_CLASS = VL.after.healed.classes[0];
  // R7.8: organs showing their after state, and organs the surgery left alone. Their
  // breathing period describes the uploaded status, so they hold still.
  var AFTER_STILL = ["changed", "closed", "calm"].map(function (k) { return VL.after[k].classes[0]; });
  // Organs and vessels the what-if view has cut out or dimmed, and the after-state
  // overlay has ghosted, healed, re-labelled or faded: no motion at all.
  function stilled(el) {
    return el.hasClass(REMOVED_CLASS) || el.hasClass(DIMMED_CLASS) ||
      el.hasClass(AFTER_REMOVED_CLASS) || el.hasClass(HEALED_CLASS) ||
      AFTER_STILL.some(function (c) { return el.hasClass(c); });
  }

  var cy = null;
  var current = null;
  var after = null;   // the after-state overlay on show (R7.7), or null
  var plan = null;
  var buttons = Object.create(null);
  var notes = Object.create(null);
  var rows = Object.create(null);   // id -> {glyph, status, text: as uploaded} for the overlay
  var order = [];
  var breathing = null;
  var fogged = null;
  var arteries = null;
  var raf = null;
  var lastFrame = 0;
  var shakeRaf = null;
  var shakeOrigin = null;
  var measureCtx = null;
  var fontFamily = "Georgia, serif";

  function $(id) { return document.getElementById(id); }
  function cssVar(name, fallback) {
    var value = window.getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    return value || fallback;
  }
  function phaseOf(id) {
    var h = 0;
    for (var i = 0; i < id.length; i += 1) h = (h * 31 + id.charCodeAt(i)) % 100003;
    return (h / 100003) * Math.PI * 2;
  }
  function plural(n, one, many) { return n + " " + (n === 1 ? one : many); }
  function sel(section, kind) { return "." + VL[section][kind].classes.join("."); }

  // ---------- text for nodes and edges ----------

  function assumedSpec(node) { return node.assumed_spec ? node.assumed_spec : "any version"; }

  // "Assumed 2.32.3 (newest allowed by >=2.0)": an Assumed version never reads as a pin.
  function assumedText(node) {
    return "Assumed " + (node.version || "version") + " (newest allowed by " + assumedSpec(node) + ")";
  }

  // Organ list status, with the worst known severity as text (R9.4):
  // "Vulnerable: HIGH", "Conflict, also infected (HIGH)". The unknown-severity kinds
  // already say "(severity unknown)" in their table label.
  function statusText(node, vulns) {
    var kind = V.nodeKind(node, vulns);
    var severity = V.severityText(node, vulns);
    var text = kind === "unknown" ? "Unknown: no evidence" : VL.nodes[kind].label;
    if (kind === "vulnerable" && severity !== null) text += ": " + severity;
    var marker = V.nodeMarker(node, vulns);
    if (marker !== null) text += ", " + VL.markers[marker].label.toLowerCase();
    // "Also infected (severity unknown)" already names it; otherwise add the severity.
    if (marker !== null && severity !== null && VL.markers[marker].label.indexOf(severity) === -1) {
      text += " (" + severity + ")";
    }
    if (kind === "unknown" && node.unknown_reason) text += " (" + node.unknown_reason + ")";
    if (V.nodeAssumed(node)) text += ". " + assumedText(node);
    if (V.nodeNoWheel(node)) text += ". " + noWheelText(node);
    return text;
  }

  // R2.13: "No wheel for the target: pip cannot install numpy 1.21.0 there".
  function noWheelText(node) {
    return V.noWheelMarker(VL).label + ": pip cannot install " + node.id +
      (node.version ? " " + node.version : "") + " there";
  }

  // Canvas label. An Assumed version is marked on the first line so it never looks pinned.
  // The second line names the status and the worst known severity, so a still frame or
  // reduced motion loses nothing (R9.4): "\u2623 Vulnerable: HIGH",
  // "\u2716 Conflict + \u2623 findings: HIGH". An infected conflict keeps its red glow,
  // so the \u2623 in its label carries the infection.
  function nodeLabel(node, vulns) {
    var kind = V.nodeKind(node, vulns);
    var severity = V.severityText(node, vulns);
    var second = VL.nodes[kind].glyph + " " + VL.nodes[kind].label;
    if (kind === "vulnerable" && severity !== null) second += ": " + severity;
    if (V.nodeMarker(node, vulns) !== null) {
      second += " + " + VL.nodes.vulnerable.glyph + " findings" + (severity !== null ? ": " + severity : "");
    }
    var first = node.id + (node.version ? " " + node.version : "");
    if (V.nodeAssumed(node)) first += " (assumed)";
    if (V.nodeNoWheel(node)) first += " " + V.noWheelMarker(VL).glyph + " no wheel";
    return first + "\n" + second;
  }

  // R4.3: the conflict record behind a torn artery, so its label can say which side
  // is at an assumed version. Null when the payload has none for this edge.
  function conflictFor(conflicts, edge) {
    for (var i = 0; i < conflicts.length; i += 1) {
      var c = conflicts[i];
      if (c && c.requirer === edge.source && c.required === edge.target && c.specifier === edge.specifier) return c;
    }
    return null;
  }

  function requirerAssumed(conflict) {
    return Boolean(conflict) && (conflict.assumed_side === "requirer" || conflict.assumed_side === "both");
  }

  function edgeText(edge, nodesById, conflict) {
    var target = V.own(nodesById, edge.target);
    var spec = edge.specifier ? edge.specifier : "(any version)";
    var text = edge.source + " requires " + edge.target + " " + spec;
    if (V.edgeKind(edge, nodesById) === "conflict" && target && target.version) {
      text += V.nodeAssumed(target)
        ? ", but the assumed version (not pinned) is " + target.version + "; pip may pick another"
        : ", but the manifest pins " + target.version;
      if (requirerAssumed(conflict)) {
        text += "; " + edge.source + " is at an assumed version" +
          (conflict.requirer_version ? " (" + conflict.requirer_version + ", not pinned)" : " (not pinned)") +
          ": pip may pick another " + edge.source;
      }
    }
    return text;
  }

  // Second line of a torn artery's label: "pinned 1.24.1" or "assumed 2.0.7", plus
  // "(flask assumed)" when the requirement was read from an assumed requirer (R4.3).
  function tornVersion(target, conflict) {
    if (!target || !target.version) return "";
    var text = "\n" + (V.nodeAssumed(target) ? "assumed " : "pinned ") + target.version;
    if (requirerAssumed(conflict)) text += " (" + conflict.requirer + " assumed)";
    return text;
  }

  // Accessible name of the canvas, from the payload (P2-04), e.g. "Dependency graph:
  // 11 organs, 1 torn artery, 7 with known OSV findings, 2 Unknown. ..."
  function graphName(payload, byId, vulns) {
    var ids = Object.keys(byId);
    var torn = Array.isArray(payload.conflicts) ? payload.conflicts.length : 0;
    var infected = ids.filter(function (id) {
      return V.hasFindings(byId[id]) || byId[id].status === "vulnerable";
    }).length;
    var unknown = ids.filter(function (id) { return V.nodeKind(byId[id], vulns) === "unknown"; }).length;
    var assumed = ids.filter(function (id) { return V.nodeAssumed(byId[id]); }).length;
    var parts = [
      plural(ids.length, "organ", "organs"),
      plural(torn, "torn artery", "torn arteries"),
      infected + " with known OSV findings",
      unknown + " Unknown"
    ];
    if (assumed > 0) parts.push(assumed + " on an assumed version");
    return "Dependency graph: " + parts.join(", ") + ". Use the organ list to explore it by keyboard.";
  }

  // ---------- elements ----------

  function indexNodes(payload) {
    var byId = Object.create(null);
    (Array.isArray(payload.nodes) ? payload.nodes : []).forEach(function (n) {
      if (n && typeof n.id === "string") byId[n.id] = n;
    });
    return byId;
  }

  function elementsFor(payload, byId) {
    var vulns = payload.vulnerabilities || {};
    var conflicts = Array.isArray(payload.conflicts) ? payload.conflicts : [];
    var els = [];
    Object.keys(byId).forEach(function (id) {
      var n = byId[id];
      var kind = V.nodeKind(n, vulns);
      var label = nodeLabel(n, vulns);
      var classes = V.nodeClasses(VL, n, vulns).join(" ");
      els.push({
        group: "nodes",
        data: {
          id: id,
          label: label,
          base: label,   // the label as uploaded; the after-state overlay adds to it
          baseClasses: classes,   // status classes as uploaded; the overlay may swap them (R7.8)
          version: n.version || null,
          labelMax: 600,
          breath: V.nodeBreathMs(VL, n, vulns) || 0,
          depth: kind === "healthy" ? STILL_DEPTH : BREATH_DEPTH,
          urgent: V.nodeUrgent(n, vulns),
          fog: kind === "unknown" && V.nodeMarker(n, vulns) === null,
          phase: phaseOf(id)
        },
        classes: classes
      });
    });
    (Array.isArray(payload.edges) ? payload.edges : []).forEach(function (e, i) {
      if (!e || !V.own(byId, e.source) || !V.own(byId, e.target)) return;
      var kind = V.edgeKind(e, byId);
      var target = V.own(byId, e.target);
      var conflict = kind === "conflict" ? conflictFor(conflicts, e) : null;
      var label = kind === "conflict" ? "torn: needs " + (e.specifier || "?") + tornVersion(target, conflict) : "";
      els.push({
        group: "edges",
        data: {
          id: "e:" + i,   // ':' never appears in a canonical package name
          source: e.source,
          target: e.target,
          conflict: e.conflict === true,
          pulse: kind === "conflict",
          torn: kind === "conflict",
          label: label,
          base: label,
          lmx: 0,
          lmy: 0,
          text: edgeText(e, byId, conflict)
        },
        classes: V.edgeClasses(VL, e, byId).join(" ")
      });
    });
    return els;
  }

  // ---------- how each data class looks ----------

  function stylesheet() {
    var c = {
      bg: cssVar("--bg", "#0f0d10"),
      bone: cssVar("--bone", "#ece4d4"),
      boneDim: cssVar("--bone-dim", "#c2b7a5"),
      blood: cssVar("--blood", "#ff8a8a"),
      ichor: cssVar("--ichor", "#9be37a"),
      amber: cssVar("--amber", "#ffc05c"),
      ash: cssVar("--ash", "#bcb7b0"),
      fog: cssVar("--fog", "#a3acb6"),
      focus: cssVar("--focus", "#ffd98a"),
      calm: cssVar("--calm", "#9fe6f2")
    };
    return [
      { selector: "node", style: {
        width: NODE_SIZE, height: NODE_SIZE, shape: "ellipse",
        "background-color": "#3a343d", "border-width": 3, "border-color": c.boneDim,
        label: "data(label)", color: c.bone, "font-family": fontFamily, "font-size": NODE_FONT,
        "font-weight": 600, "text-wrap": "wrap", "text-max-width": "data(labelMax)",
        "text-valign": "bottom", "text-halign": "center", "text-margin-y": 12,
        "text-outline-color": c.bg, "text-outline-width": 4, "line-height": 1.25,
        "text-events": "no",
        "underlay-shape": "ellipse", "underlay-color": c.bone, "underlay-opacity": 0, "underlay-padding": 0
      } },
      // Visual hierarchy: healthy organs are the calmest objects on the slab (dark
      // fill, thin dim outline, no halo, dimmer label). Conflicts and critical or high
      // findings (node[?urgent]) are the loudest.
      { selector: ".node-healthy", style: {
        "background-color": "#24202a", "border-color": c.boneDim, "border-width": 2,
        "border-opacity": 0.6, color: c.boneDim, "font-weight": 400,
        "underlay-opacity": 0, "underlay-padding": 0
      } },
      // Unpinned-ok (Assumed version, R10.4): between healthy and unknown. A little
      // lighter fill and a fog outline (dashed via .assumed), a faint thin halo, label
      // in bone-dim. Calmer than any finding or conflict, never drawn like healthy.
      { selector: ".node-unpinned-ok", style: {
        "background-color": "#2a2731", "border-color": c.fog, "border-width": 3,
        "border-opacity": 0.85, color: c.boneDim, "font-weight": 400,
        "underlay-color": c.fog, "underlay-opacity": 0.1, "underlay-padding": 8
      } },
      // Non-urgent infection (moderate, low or unknown severity): a soft halo, so it
      // never out-shouts a conflict. node[?urgent] restores the loud halo for critical
      // and high findings; the label names the severity either way.
      { selector: ".node-vuln", style: {
        shape: "hexagon", "background-color": "#23361b", "border-color": c.ichor, "border-width": 5,
        "underlay-color": c.ichor, "underlay-opacity": 0.2, "underlay-padding": 12
      } },
      { selector: ".node-vuln.sev-unknown", style: {
        "background-color": "#2e2d2b", "border-color": c.ash, "underlay-color": c.ash
      } },
      { selector: ".node-conflict", style: {
        shape: "diamond", "background-color": "#3e1016", "border-color": c.blood, "border-width": 5,
        "underlay-color": c.blood, "underlay-opacity": 0.3, "underlay-padding": 16
      } },
      { selector: ".node-unknown", style: {
        shape: "round-rectangle", "background-color": c.fog, "background-opacity": 0.18,
        "border-style": "dashed", "border-color": c.fog, color: c.fog,
        "underlay-color": c.fog, "underlay-opacity": 0.22, "underlay-padding": 28
      } },
      { selector: ".has-findings", style: {
        "underlay-color": c.ichor, "underlay-opacity": 0.4, "underlay-padding": 24
      } },
      { selector: ".has-findings.sev-unknown", style: { "underlay-color": c.ash } },
      // An infected conflict keeps its red glow (later rules win in Cytoscape): the
      // conflict is the more urgent fact, and the label's "+ \u2623 findings: <severity>"
      // still shows the infection.
      { selector: ".node-conflict.has-findings", style: { "underlay-color": c.blood } },
      // Assumed version (R10.2): dashed border on any kind; the kind keeps its colours.
      { selector: ".assumed", style: { "border-style": "dashed" } },
      // No wheel for the target (R2.13): dashed red outline on any kind (only pinned
      // organs get it, so it never meets .assumed); the label carries the \u2298 glyph.
      { selector: ".no-wheel", style: { "border-style": "dashed", "border-color": c.blood } },
      { selector: "node[?urgent]", style: {
        "border-width": 7, "underlay-opacity": 0.5, "underlay-padding": 24, "z-index": 5
      } },
      { selector: "edge", style: {
        width: 2.4, "curve-style": "bezier",
        "line-color": c.boneDim, "line-opacity": 0.6,
        "target-arrow-shape": "triangle", "target-arrow-color": c.boneDim, "arrow-scale": 1.3,
        "font-family": fontFamily, "font-size": EDGE_FONT, "font-weight": 600, color: c.blood,
        "text-wrap": "wrap", "text-max-width": 1000, "line-height": 1.25,
        "text-margin-x": "data(lmx)", "text-margin-y": "data(lmy)",
        "text-background-color": c.bg, "text-background-opacity": 0.92,
        "text-background-padding": 4, "text-background-shape": "round-rectangle",
        "text-border-color": c.blood, "text-border-width": 1, "text-border-opacity": 0.6,
        "text-events": "no"
      } },
      { selector: ".edge-conflict", style: {
        width: 6, "line-color": c.blood, "line-opacity": 1,
        "line-style": "dashed", "line-dash-pattern": [16, 7],
        "target-arrow-color": c.blood, label: "data(label)", "z-index": 10
      } },
      { selector: ".edge-unknown", style: {
        width: 3, "line-color": c.amber, "line-opacity": 0.9,
        "line-style": "dotted", "target-arrow-color": c.amber
      } },
      // force remove (what-if): classes come from VISUAL_LANGUAGE["surgery"]. Dimming
      // lowers fills and lines but keeps labels readable (text-opacity, not opacity).
      { selector: "node" + sel("surgery", "bystander"), style: {
        "background-opacity": 0.22, "border-opacity": 0.35, "underlay-opacity": 0,
        "text-opacity": DIM_TEXT_OPACITY
      } },
      { selector: "edge" + sel("surgery", "bystander"), style: {
        "line-opacity": 0.18, "target-arrow-color": "#4a4448", "text-opacity": DIM_TEXT_OPACITY
      } },
      { selector: "node" + sel("surgery", "removed"), style: {
        "border-style": "dashed", "border-color": c.boneDim, "border-opacity": 0.8,
        "background-opacity": 0.1, "underlay-opacity": 0, color: c.boneDim
      } },
      { selector: "edge" + sel("surgery", "removed"), style: {
        "line-opacity": 0.3, "line-style": "dashed", "target-arrow-color": "#4a4448"
      } },
      { selector: "node" + sel("surgery", "impacted"), style: {
        "border-color": c.blood, "border-width": 9,
        "underlay-color": c.blood, "underlay-opacity": 0.5, "underlay-padding": 22, "z-index": 20
      } },
      { selector: "node" + sel("surgery", "orphaned"), style: {
        "border-color": c.amber, "border-style": "dashed", "border-width": 7
      } },
      { selector: "edge" + sel("surgery", "severed"), style: {
        width: 6, "line-color": c.blood, "target-arrow-color": c.blood, "line-opacity": 1,
        "line-style": "dashed", "line-dash-pattern": [6, 9], "z-index": 15
      } },
      // after-state overlay (R7.7): classes come from VISUAL_LANGUAGE["after"]. The
      // pale cyan of "survives"; labels in --calm keep 4.5:1 on the stage.
      { selector: "node" + sel("after", "changed"), style: {
        "border-color": c.calm, "border-width": 7, "border-style": "solid", "border-opacity": 1,
        color: c.calm, "underlay-color": c.calm, "underlay-opacity": 0.25, "underlay-padding": 14
      } },
      // R7.8: an organ showing its after state has lost its uploaded status classes, so
      // its fill and halo come only from these rules: no red unless its conflict is
      // still open, an infection halo only when OSV lists findings for the version pip
      // picked, fog when that lookup is Unknown. The cyan outline stays.
      { selector: "node" + sel("after", "closed"), style: {
        "border-color": c.calm, "border-width": 6, "border-style": "solid", "border-opacity": 1,
        color: c.calm, "underlay-opacity": 0, "underlay-padding": 0
      } },
      { selector: "node" + sel("after", "clean"), style: {
        shape: "ellipse", "background-color": "#1d2a2d", "underlay-opacity": 0, "underlay-padding": 0
      } },
      { selector: "node" + sel("after", "findings"), style: {
        shape: "hexagon", "background-color": "#23361b",
        "underlay-color": c.ichor, "underlay-opacity": 0.35, "underlay-padding": 16
      } },
      { selector: "node" + sel("after", "osv-unknown"), style: {
        shape: "round-rectangle", "background-color": c.fog, "background-opacity": 0.18,
        "underlay-color": c.fog, "underlay-opacity": 0.22, "underlay-padding": 20
      } },
      { selector: "node" + sel("after", "open"), style: {
        shape: "diamond", "background-color": "#3e1016",
        "underlay-color": c.blood, "underlay-opacity": 0.3, "underlay-padding": 16
      } },
      // Same version as uploaded: the status stays, the organ fades back. Labels keep
      // full opacity, so their contrast is unchanged.
      { selector: "node" + sel("after", "calm"), style: {
        "background-opacity": 0.45, "border-opacity": 0.45, "underlay-opacity": 0.08
      } },
      { selector: "node" + sel("after", "removed"), style: {
        "border-style": "dashed", "border-color": c.boneDim, "border-opacity": 0.8,
        "background-opacity": 0.1, "underlay-opacity": 0, color: c.boneDim
      } },
      { selector: "edge" + sel("after", "removed"), style: {
        "line-opacity": 0.3, "line-style": "dashed", "target-arrow-color": "#4a4448"
      } },
      { selector: "edge" + sel("after", "healed"), style: {
        width: 5, "line-color": c.calm, "line-opacity": 1, "line-style": "solid",
        "target-arrow-color": c.calm, color: c.calm, "text-border-color": c.calm
      } },
      { selector: "." + HIGHLIGHT, style: {
        "overlay-color": c.focus, "overlay-opacity": 0.16, "overlay-padding": 12
      } },
      { selector: "node:selected", style: {
        "border-color": c.focus, "border-width": 7,
        "overlay-color": c.focus, "overlay-opacity": 0.12, "overlay-padding": 12
      } },
      { selector: "edge:selected", style: {
        "line-opacity": 1, "overlay-color": c.focus, "overlay-opacity": 0.18, "overlay-padding": 6
      } }
    ];
  }

  // ---------- layout and fit (geometry from layout.js) ----------

  function measure(text, px) {
    if (measureCtx === null) measureCtx = document.createElement("canvas").getContext("2d");
    measureCtx.font = "600 " + px + "px " + fontFamily;
    return measureCtx.measureText(text).width;
  }

  // The what-if banner and the after-state banner are never shown together.
  function bannerInset() {
    var inset = 0;
    ["surgery-banner", "after-banner"].forEach(function (id) {
      var banner = $(id);
      if (banner && !banner.hidden) inset = Math.max(inset, banner.offsetHeight + BANNER_GAP);
    });
    return inset;
  }

  function relayout() {
    if (!cy) return;
    stopShake();
    cy.resize();
    var nodes = cy.nodes().map(function (n) { return { id: n.id(), lines: n.data("label").split("\n") }; });
    var edges = cy.edges().map(function (e) {
      var label = e.data("label");
      return { id: e.id(), source: e.data("source"), target: e.data("target"), label: label ? label.split("\n") : null };
    });
    plan = L.plan({
      nodes: nodes,
      edges: edges,
      measure: measure,
      viewport: { width: cy.width(), height: cy.height(), topInset: bannerInset() },
      options: { nodeSize: NODE_SIZE, baseNodeFont: NODE_FONT, baseEdgeFont: EDGE_FONT }
    });
    cy.batch(function () {
      cy.nodes().forEach(function (n) {
        n.position(plan.positions[n.id()]);
        n.data("labelMax", Math.ceil(plan.labelWidths[n.id()]) + 12);
        n.style({ "font-size": plan.nodeFont, "text-margin-y": plan.labelOffset });
      });
      cy.edges().forEach(function (e) {
        var m = plan.edgeMargins[e.id()];
        e.data({ lmx: m ? m.dx : 0, lmy: m ? m.dy : 0 });
        e.style({ "font-size": plan.edgeFont });
      });
    });
    cy.viewport({ zoom: plan.view.zoom, pan: plan.view.pan });
  }

  function zoomBy(factor) {
    if (!cy) return;
    cy.zoom({ level: cy.zoom() * factor, renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 } });
  }

  function bringIntoView(node) {
    var p = node.renderedPosition();
    var margin = 60;
    var top = bannerInset() + margin;
    if (p.x > margin && p.y > top && p.x < cy.width() - margin && p.y < cy.height() - margin) return;
    if (PM.reducedMotion()) cy.center(node);
    else cy.animate({ center: { eles: node } }, { duration: 350 });
  }

  // ---------- organ list (keyboard and screen reader mirror of the graph) ----------

  function renderList(byId, vulns) {
    var list = $("organ-list");
    list.replaceChildren();
    buttons = Object.create(null);
    notes = Object.create(null);
    rows = Object.create(null);
    order = Object.keys(byId).sort(function (a, b) {
      var ka = KIND_ORDER.indexOf(V.nodeKind(byId[a], vulns));
      var kb = KIND_ORDER.indexOf(V.nodeKind(byId[b], vulns));
      return ka - kb || (a < b ? -1 : a > b ? 1 : 0);
    });
    order.forEach(function (id) {
      var n = byId[id];
      var kind = V.nodeKind(n, vulns);
      var marker = V.nodeMarker(n, vulns);

      var button = document.createElement("button");
      button.type = "button";
      button.className = "organ";
      button.setAttribute("data-kind", kind);
      if (marker !== null) button.setAttribute("data-marker", marker);
      if (V.nodeAssumed(n)) button.setAttribute("data-assumed", "true");
      button.setAttribute("aria-pressed", "false");
      button.dataset.organ = id;

      var glyph = document.createElement("span");
      glyph.className = "organ-glyph";
      glyph.setAttribute("aria-hidden", "true");
      glyph.textContent = VL.nodes[kind].glyph;
      var name = document.createElement("span");
      name.className = "organ-name";
      name.textContent = id;
      var version = document.createElement("span");
      version.className = "organ-version";
      version.textContent = !n.version ? "unpinned" : V.nodeAssumed(n) ? "assumed " + n.version : n.version;
      var status = document.createElement("span");
      status.className = "organ-status";
      status.textContent = statusText(n, vulns);
      var note = document.createElement("span");
      note.className = "organ-surgery";
      note.hidden = true;
      button.append(glyph, name, version, status, note);

      button.addEventListener("click", function () { selectFromList(id); });
      button.addEventListener("mouseenter", function () { highlight(id, true); });
      button.addEventListener("mouseleave", function () { highlight(id, false); });
      button.addEventListener("focus", function () { highlight(id, true); });
      button.addEventListener("blur", function () { highlight(id, false); });

      var item = document.createElement("li");
      item.append(button);
      list.append(item);
      buttons[id] = button;
      notes[id] = note;
      rows[id] = { glyph: glyph, status: status, text: status.textContent, glyphText: glyph.textContent };
    });
    $("organ-count").textContent = "(" + order.length + ")";
  }

  // Arrow keys, Home and End move between organ buttons (Tab still works too).
  function onListKey(e) {
    var keys = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 };
    var b = e.target && e.target.closest ? e.target.closest("button.organ") : null;
    var at = b ? order.indexOf(b.dataset.organ) : -1;
    if (at === -1 || order.length === 0) return;
    var next = null;
    if (Object.prototype.hasOwnProperty.call(keys, e.key)) next = Math.min(order.length - 1, Math.max(0, at + keys[e.key]));
    else if (e.key === "Home") next = 0;
    else if (e.key === "End") next = order.length - 1;
    if (next === null) return;
    e.preventDefault();
    buttons[order[next]].focus();
  }

  function syncList(selectedId, scroll) {
    Object.keys(buttons).forEach(function (id) {
      buttons[id].setAttribute("aria-pressed", id === selectedId ? "true" : "false");
    });
    if (scroll && selectedId && buttons[selectedId]) buttons[selectedId].scrollIntoView({ block: "nearest" });
  }

  function highlight(id, on) {
    if (!cy) return;
    var node = cy.getElementById(id);
    if (node.empty()) return;
    if (on) node.addClass(HIGHLIGHT);
    else node.removeClass(HIGHLIGHT);
  }

  function openOrgan(id, section) {
    document.dispatchEvent(new CustomEvent("postmortem:organ-open", {
      detail: { id: id, opener: buttons[id] || null, section: section || null }
    }));
  }

  function selectFromList(id) {
    if (cy) {
      var node = cy.getElementById(id);
      if (node.nonempty()) {
        if (!node.selected()) {
          cy.elements().unselect();
          node.select();
        }
        bringIntoView(node);
      }
    } else {
      syncList(id, false);
    }
    openOrgan(id);
  }

  // ---------- motion ----------

  function frame(t) {
    raf = window.requestAnimationFrame(frame);
    if (document.hidden || t - lastFrame < FRAME_MS) return;
    lastFrame = t;
    cy.batch(function () {
      breathing.forEach(function (n) {
        if (stilled(n)) return;
        var size = NODE_SIZE * (1 + n.data("depth") * Math.sin((t / n.data("breath")) * 2 * Math.PI + n.data("phase")));
        n.style({ width: size, height: size });
      });
      fogged.forEach(function (n) {
        if (stilled(n)) return;
        var k = 0.5 + 0.5 * Math.sin((t / FOG_PERIOD_MS) * 2 * Math.PI + n.data("phase"));
        n.style({ "underlay-opacity": 0.12 + 0.2 * k, "underlay-padding": 22 + 18 * k });
      });
      var beat = 0.5 + 0.5 * Math.sin((t / ARTERY_PERIOD_MS) * 2 * Math.PI);
      arteries.forEach(function (e) {
        if (stilled(e)) return;
        e.style({ width: 5 + 3.5 * beat, "line-dash-offset": -((t / 35) % 46) });
      });
    });
  }

  function stopMotion() {
    if (raf !== null) window.cancelAnimationFrame(raf);
    raf = null;
    if (!cy) return;
    cy.batch(function () {
      cy.nodes().removeStyle("width height underlay-opacity underlay-padding");
      cy.edges().removeStyle("width line-dash-offset");
    });
  }

  function startMotion() {
    stopMotion();
    if (!cy || PM.reducedMotion()) return;
    if (breathing.empty() && fogged.empty() && arteries.empty()) return;
    raf = window.requestAnimationFrame(frame);
  }

  // A short shake that always ends at the exact original positions. Skipped under
  // reduced motion: the thick red outline of the impacted class says the same thing.
  function shake(nodes) {
    stopShake();
    if (!cy || nodes.empty() || PM.reducedMotion()) return;
    shakeOrigin = nodes.map(function (n) { return { node: n, x: n.position("x"), y: n.position("y") }; });
    var start = null;
    function step(t) {
      if (start === null) start = t;
      var k = (t - start) / SHAKE_MS;
      if (k >= 1 || !cy) {
        stopShake();
        return;
      }
      var amp = SHAKE_PX * (1 - k);
      cy.batch(function () {
        shakeOrigin.forEach(function (o, i) {
          o.node.position({ x: o.x + amp * Math.sin(t / 24 + i), y: o.y + amp * 0.35 * Math.cos(t / 33 + i) });
        });
      });
      shakeRaf = window.requestAnimationFrame(step);
    }
    shakeRaf = window.requestAnimationFrame(step);
  }

  function stopShake() {
    if (shakeRaf !== null) window.cancelAnimationFrame(shakeRaf);
    shakeRaf = null;
    if (shakeOrigin && cy) {
      cy.batch(function () {
        shakeOrigin.forEach(function (o) { o.node.position({ x: o.x, y: o.y }); });
      });
    }
    shakeOrigin = null;
  }

  // ---------- force remove (what-if) ----------

  function clearMarks() {
    stopShake();
    if (cy) cy.elements().removeClass(SURGERY_CLASSES);
    Object.keys(buttons).forEach(function (id) {
      buttons[id].removeAttribute("data-surgery");
      notes[id].textContent = "";
      notes[id].hidden = true;
    });
  }

  // Call after the banner is visible, so the fit leaves room under it.
  function applySurgery(result) {
    hideAfter();   // a force remove is another surgery: the after-state overlay goes
    clearMarks();
    if (!current || !result || typeof result.package !== "string") return;
    if (cy) {
      cy.batch(function () {
        cy.nodes().forEach(function (n) {
          n.addClass(V.surgeryNodeClasses(VL, n.id(), result).join(" "));
        });
        cy.edges().forEach(function (e) {
          var edge = { source: e.data("source"), target: e.data("target") };
          e.addClass(V.surgeryEdgeClasses(VL, edge, result).join(" "));
        });
        // Drop the motion bypass styles so the dimmed / cut-out stylesheet rules apply.
        cy.nodes().filter(stilled).removeStyle("width height underlay-opacity underlay-padding");
        cy.edges().filter(stilled).removeStyle("width line-dash-offset");
      });
      relayout();
      shake(cy.nodes().filter(function (n) { return V.surgeryNodeKind(n.id(), result) === "impacted"; }));
    }
    Object.keys(buttons).forEach(function (id) {
      var kind = V.surgeryNodeKind(id, result);
      buttons[id].setAttribute("data-surgery", kind);
      notes[id].textContent = VL.surgery[kind].label;
      notes[id].hidden = kind === "bystander";
    });
  }

  // Call after the banner is hidden.
  function clearSurgery() {
    clearMarks();
    relayout();
  }

  // ---------- after-state overlay (R7.7) ----------
  // After an Operate that passed the resolver: organs whose version pip picked
  // differently get a pale cyan outline and "-> version" in their label, organs pip
  // would not install are ghosted, and torn arteries between two installed packages
  // are drawn healed. Which element gets what comes from visual.js (afterNodeKind,
  // afterEdgeKind) on the server's resolution.resolved only. A labelled banner says it
  // is a simulation.
  // R7.8: an organ whose version changed, or whose conflict the pass closed, shows its
  // after state instead of the uploaded status, on the canvas and in the organ list
  // (visual.js afterStatusLines, afterOverlayClasses, from osv_after of the same
  // response): "Conflict closed (simulation)" and the known OSV findings for the
  // version pip picked. Organs pip kept at the same version keep their status, faded.
  // The evidence drawer still describes the uploaded patient.

  function afterNote(kind, node, version, lines) {
    if (kind === "changed") return "After the surgery (simulation): " + (node.version || "unpinned") + " \u2192 " + version;
    if (kind === "removed") return "After the surgery (simulation): not installed";
    if (lines !== null) return "After the surgery (simulation): same version";
    return "";
  }

  // First line: name, uploaded version and "-> version pip picked". The status lines
  // are replaced by `lines` when the organ shows its after state, else kept.
  function afterLabel(base, kind, version, lines) {
    var old = String(base || "").split("\n");
    var first = old[0];
    if (kind === "changed") first += " \u2192 " + version;
    else if (kind === "removed") first += " \u2192 not installed";
    return [first].concat(lines !== null ? lines : old.slice(1)).join("\n");
  }

  function afterSummary(title, counts) {
    var parts = [plural(counts.changed, "organ changes version", "organs change version")];
    if (counts.healed) parts.push(plural(counts.healed, "torn artery closed", "torn arteries closed"));
    if (counts.removed) parts.push(plural(counts.removed, "organ not installed", "organs not installed"));
    return title + ": " + parts.join(", ") + ". Pale cyan marks the after state: \u2192 the version pip " +
      "picked, with its known OSV findings, and conflicts the pass closed. Faded organs keep their " +
      "version and status. The evidence drawer still shows the uploaded patient.";
  }

  function clearAfterMarks() {
    if (cy) {
      cy.batch(function () {
        cy.elements().removeClass(AFTER_CLASSES);
        cy.elements().forEach(function (e) { e.data("label", e.data("base")); });
        // Status classes an after state replaced come back exactly as uploaded.
        cy.nodes().forEach(function (n) { n.addClass(n.data("baseClasses")); });
      });
    }
    Object.keys(buttons).forEach(function (id) {
      var b = buttons[id];
      if (rows[id]) {
        rows[id].status.textContent = rows[id].text;
        rows[id].glyph.textContent = rows[id].glyphText;
      }
      ["data-after-osv", "data-after-conflict"].forEach(function (a) { b.removeAttribute(a); });
      if (b.getAttribute("data-after") === null) return;
      b.removeAttribute("data-after");
      notes[id].textContent = "";
      notes[id].hidden = true;
    });
  }

  // Hides the overlay and its banner; the caller re-fits the graph.
  function hideAfter() {
    var shown = after !== null;
    after = null;
    clearAfterMarks();
    var banner = $("after-banner");
    if (banner) banner.hidden = true;
    return shown;
  }

  function clearAfter() {
    if (hideAfter()) relayout();
  }

  // response: the POST /operations body. Returns true when an overlay is shown.
  function showAfter(response, title) {
    var had = hideAfter();
    var byId = current ? current.byId : null;
    var ids = byId ? Object.keys(byId) : [];
    var kinds = Object.create(null);
    ids.forEach(function (id) { kinds[id] = V.afterNodeKind(byId[id], response); });
    if (!ids.length || ids.some(function (id) { return kinds[id] === null; })) {
      if (had) relayout();
      return false;   // failed, inconclusive or no resolved set: no overlay
    }
    // A force remove what-if (drawer.js) is put back before the overlay goes on.
    document.dispatchEvent(new CustomEvent("postmortem:after-shown", { detail: {} }));
    after = { title: title };
    var counts = { changed: 0, removed: 0, healed: 0 };
    ids.forEach(function (id) { if (kinds[id] in counts) counts[kinds[id]] += 1; });
    (Array.isArray(current.payload.edges) ? current.payload.edges : []).forEach(function (e) {
      if (e && V.own(byId, e.source) && V.own(byId, e.target) && V.afterEdgeKind(e, response) === "healed") counts.healed += 1;
    });
    $("after-text").textContent = afterSummary(title, counts);
    $("after-banner").hidden = false;
    var edges = Array.isArray(current.payload.edges) ? current.payload.edges : [];
    var lines = Object.create(null);
    ids.forEach(function (id) { lines[id] = V.afterStatusLines(VL, byId[id], edges, response); });
    if (cy) {
      cy.batch(function () {
        cy.nodes().forEach(function (n) {
          var node = byId[n.id()];
          var version = V.afterVersion(n.id(), response);
          var nodeClasses = V.afterOverlayClasses(VL, node, edges, response);
          // R7.8: the uploaded status classes go while the after state is shown.
          if (lines[n.id()] !== null) n.removeClass(n.data("baseClasses"));
          if (nodeClasses.length) n.addClass(nodeClasses.join(" "));
          n.data("label", afterLabel(n.data("base"), kinds[n.id()], version, lines[n.id()]));
        });
        cy.edges().forEach(function (e) {
          var edge = { source: e.data("source"), target: e.data("target"), conflict: e.data("conflict") };
          var kind = V.afterEdgeKind(edge, response);
          var edgeClasses = V.afterEdgeClasses(VL, edge, response);
          if (edgeClasses.length) e.addClass(edgeClasses.join(" "));
          if (kind === "healed") e.data("label", "closed (simulation)");
        });
        // Drop the motion bypass styles so the ghosted / healed stylesheet rules apply.
        cy.nodes().filter(stilled).removeStyle("width height underlay-opacity underlay-padding");
        cy.edges().filter(stilled).removeStyle("width line-dash-offset");
      });
    }
    ids.forEach(function (id) {
      if (!buttons[id]) return;
      if (lines[id] !== null && rows[id]) {
        // The organ list says the same as the canvas label (R7.8).
        var osvKind = V.afterOsvKind(V.afterOsvEntry(id, response));
        var conflict = V.afterConflictState(byId[id], edges, response);
        rows[id].status.textContent = lines[id].join(". ");
        rows[id].glyph.textContent = VL.after[conflict === "open" ? "open" : osvKind].glyph;
        buttons[id].setAttribute("data-after-osv", osvKind);
        if (conflict !== null) buttons[id].setAttribute("data-after-conflict", conflict);
      }
      if (kinds[id] === "unchanged" && lines[id] === null) return;
      buttons[id].setAttribute("data-after", kinds[id]);
      notes[id].textContent = afterNote(kinds[id], byId[id], V.afterVersion(id, response), lines[id]);
      notes[id].hidden = false;
    });
    relayout();
    return true;
  }

  // ---------- lifecycle ----------

  function destroy() {
    hideAfter();
    stopShake();
    stopMotion();
    if (cy) cy.destroy();
    cy = null;
    current = null;
    plan = null;
    breathing = fogged = arteries = null;
    $("organ-list").replaceChildren();
    $("organ-count").textContent = "";
    buttons = Object.create(null);
    notes = Object.create(null);
    rows = Object.create(null);
    order = [];
  }

  function draw(detail) {
    destroy();
    var payload = detail.payload;
    var byId = indexNodes(payload);
    var vulns = payload.vulnerabilities || {};
    current = { payload: payload, byId: byId };
    renderList(byId, vulns);

    var container = $("graph");
    container.setAttribute("aria-label", graphName(payload, byId, vulns));

    if (typeof window.cytoscape !== "function" || !L) {
      var note = document.createElement("p");
      note.className = "graph-fallback";
      note.textContent = "The graph library did not load, so the slab cannot draw the organs. " +
        "Use the organ list to explore this patient, or reload the page to try again.";
      container.replaceChildren(note);
      return;
    }
    fontFamily = cssVar("--font-body", "Georgia, serif");
    container.replaceChildren();
    cy = window.cytoscape({
      container: container,
      elements: elementsFor(payload, byId),
      style: stylesheet(),
      layout: { name: "preset" },
      minZoom: 0.08,
      maxZoom: 3,
      boxSelectionEnabled: false,
      selectionType: "single"
    });
    breathing = cy.nodes().filter(function (n) { return n.data("breath") > 0; });
    fogged = cy.nodes().filter(function (n) { return n.data("fog") === true; });
    arteries = cy.edges().filter(function (e) { return e.data("pulse") === true; });

    cy.on("select", "node", function (evt) { syncList(evt.target.id(), true); });
    cy.on("unselect", "node", function () {
      var selected = cy.nodes(":selected");
      syncList(selected.nonempty() ? selected[0].id() : null, false);
    });
    cy.on("tap", "node", function (evt) { openOrgan(evt.target.id()); });
    cy.on("tap", "edge", function (evt) {
      if (evt.target.data("torn") === true) openOrgan(evt.target.data("source"), "conflict");
    });
    cy.on("select", "edge", function (evt) {
      syncList(null, false);
      PM.announce("Selected vessel: " + evt.target.data("text") + ".");
    });
    cy.on("tap", function (evt) { if (evt.target === cy) cy.elements().unselect(); });
    cy.on("mouseover", "node", function (evt) { evt.target.addClass(HIGHLIGHT); });
    cy.on("mouseout", "node", function (evt) { evt.target.removeClass(HIGHLIGHT); });

    relayout();
    startMotion();
    // The patient screen may still be settling (fonts, scrollbars): fit once more.
    window.requestAnimationFrame(relayout);
  }

  // ---------- wiring ----------

  var resizeTimer = null;
  window.addEventListener("resize", function () {
    if (!cy) return;
    window.clearTimeout(resizeTimer);
    resizeTimer = window.setTimeout(relayout, 150);
  });

  var motionQuery = window.matchMedia ? window.matchMedia("(prefers-reduced-motion: reduce)") : null;
  if (motionQuery && motionQuery.addEventListener) {
    motionQuery.addEventListener("change", function () {
      stopShake();
      startMotion();
    });
  }

  $("zoom-in").addEventListener("click", function () { zoomBy(1.25); });
  $("zoom-out").addEventListener("click", function () { zoomBy(0.8); });
  $("zoom-fit").addEventListener("click", relayout);
  $("after-hide").addEventListener("click", function () {
    clearAfter();
    PM.announce("The slab shows the patient as uploaded again. The rehearsed result stays in the operating theatre.");
  });
  $("organ-list").addEventListener("keydown", onListKey);

  document.addEventListener("postmortem:patient-loaded", function (evt) {
    var ready = document.fonts && document.fonts.ready ? document.fonts.ready : Promise.resolve();
    ready.then(function () { draw(evt.detail); });
  });
  document.addEventListener("postmortem:patient-cleared", destroy);

  PM.graph = {
    applySurgery: applySurgery,
    clearSurgery: clearSurgery,
    showAfter: showAfter,
    clearAfter: clearAfter,
    fit: relayout,
    focusOrgan: function (id) {
      if (buttons[id]) buttons[id].focus();
    }
  };
})();