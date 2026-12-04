/*
 * Mirror of the rules in app/visual.py: node_kind, node_marker, node_assumed, node_no_wheel, node_classes,
 * worst_severity, severity_text, node_breath_ms, node_urgent,
 * edge_kind, edge_classes, ecg_state, the force-remove (surgery) helpers and the
 * after-state overlay helpers (after_version, after_node_kind, after_edge_kind, R7.7)
 * and the after-surgery state of an organ (after_conflict_state, after_osv_kind,
 * after_osv_text, after_status_lines, after_overlay_classes, R7.8).
 * Rules only. Class names and labels always
 * come from the VISUAL_LANGUAGE table passed in (embedded in the page as
 * #visual-language), never typed here.
 *
 * No DOM access, so tests/unit/test_visual_js_parity.py runs this file under Node
 * and checks it gives the same answers as the Python helpers on the same payloads.
 * Lookups by package name use own properties only, so a package called
 * "constructor" cannot reach Object.prototype.
 */
(function (root) {
  "use strict";

  var SEVERITY_UNKNOWN = "severity unknown";
  var DIRECT_KINDS = ["healthy", "unpinned-ok", "conflict", "unknown"];
  var ASSUMED_SOURCE = "assumed-latest";

  function own(obj, key) {
    if (obj === null || typeof obj !== "object") return undefined;
    return Object.prototype.hasOwnProperty.call(obj, key) ? obj[key] : undefined;
  }

  function severityLabels(node, vulnerabilities) {
    var entry = own(vulnerabilities, node.id) || {};
    return (entry.findings || []).map(function (f) { return f.severity_label; });
  }

  function hasKnownSeverity(node, vulnerabilities) {
    return severityLabels(node, vulnerabilities).some(function (label) {
      return Boolean(label) && label !== SEVERITY_UNKNOWN;
    });
  }

  function hasFindings(node) {
    var count = node.finding_count;
    return node.vulnerable === true || (Number.isInteger(count) && count > 0);
  }

  function nodeKind(node, vulnerabilities) {
    var status = node.status;
    if (status === "vulnerable") {
      return hasKnownSeverity(node, vulnerabilities) ? "vulnerable" : "vulnerable-unknown-severity";
    }
    if (DIRECT_KINDS.indexOf(status) !== -1) return status;
    return "unknown";
  }

  function nodeMarker(node, vulnerabilities) {
    var kind = nodeKind(node, vulnerabilities);
    if (kind !== "conflict" && kind !== "unknown") return null;
    if (!hasFindings(node)) return null;
    return hasKnownSeverity(node, vulnerabilities) ? "has-findings" : "has-findings-unknown-severity";
  }

  // Assumed version (R10.2): dashed border on any kind, on top of the findings marker.
  function nodeAssumed(node) {
    return Boolean(node) && node.version_source === ASSUMED_SOURCE;
  }

  // R2.13: the pinned version has no wheel for the target (target_wheel exactly false).
  function nodeNoWheel(node) {
    return Boolean(node) && node.target_wheel === false;
  }

  // The no-wheel marker's table entry (label, glyph), so other scripts never spell its key.
  function noWheelMarker(table) { return table.markers["no-wheel"]; }

  function nodeClasses(table, node, vulnerabilities) {
    var classes = table.nodes[nodeKind(node, vulnerabilities)].classes.slice();
    var marker = nodeMarker(node, vulnerabilities);
    if (marker !== null) classes = classes.concat(table.markers[marker].classes);
    if (nodeAssumed(node)) classes = classes.concat(table.markers.assumed.classes);
    if (nodeNoWheel(node)) classes = classes.concat(noWheelMarker(table).classes);
    return classes;
  }

  function edgeKind(edge, nodesById) {
    if (edge.conflict === true) return "conflict";
    var target = own(nodesById, edge.target);
    if (target !== undefined && target !== null && nodeKind(target) === "unknown") return "unknown";
    return "normal";
  }

  function edgeClasses(table, edge, nodesById) {
    return table.edges[edgeKind(edge, nodesById)].classes.slice();
  }

  function ecgState(payload) {
    if (!payload || typeof payload !== "object" || Object.keys(payload).length === 0) return "idle";
    var nodes = Array.isArray(payload.nodes) ? payload.nodes : [];
    var conflicts = Array.isArray(payload.conflicts) ? payload.conflicts : [];
    if (conflicts.length > 0 || nodes.some(function (n) { return n.status === "conflict"; })) return "arrhythmia";
    if (nodes.some(function (n) { return hasFindings(n) || n.status === "vulnerable"; })) return "infected";
    if (nodes.length === 0 || nodes.some(function (n) { return n.status !== "healthy"; })) return "weak";
    return "steady";
  }

  // ---------- breathing and visual hierarchy ----------

  var SEVERITY_ORDER = ["CRITICAL", "HIGH", "MODERATE", "MEDIUM", "LOW"];   // worst first
  var URGENT_SEVERITIES = ["CRITICAL", "HIGH"];

  function worstSeverity(node, vulnerabilities) {
    var labels = severityLabels(node, vulnerabilities);
    for (var i = 0; i < SEVERITY_ORDER.length; i += 1) {
      if (labels.indexOf(SEVERITY_ORDER[i]) !== -1) return SEVERITY_ORDER[i];
    }
    return null;
  }

  // Worst known severity as text for labels (R9.4): "HIGH", or "severity unknown" when
  // the node has findings but none gives a known severity, or null without findings.
  function severityText(node, vulnerabilities) {
    var worst = worstSeverity(node, vulnerabilities);
    if (worst !== null) return worst;
    if (hasFindings(node) || node.status === "vulnerable") return SEVERITY_UNKNOWN;
    return null;
  }

  function nodeBreathMs(table, node, vulnerabilities) {
    var kind = nodeKind(node, vulnerabilities);
    var base = table.nodes[kind].breath_ms;
    var severity = worstSeverity(node, vulnerabilities);
    var period = severity === null ? undefined : own(table.nodes.vulnerable.breath_by_severity, severity);
    if (kind === "vulnerable" && period !== undefined) return period;
    if (kind === "conflict" && period !== undefined) return Math.min(base, period);
    return base;
  }

  function nodeUrgent(node, vulnerabilities) {
    var kind = nodeKind(node, vulnerabilities);
    if (kind === "conflict") return true;
    return kind === "vulnerable" && URGENT_SEVERITIES.indexOf(worstSeverity(node, vulnerabilities)) !== -1;
  }

  // ---------- force remove (what-if) ----------

  function removedPackage(result) {
    if (!result || typeof result !== "object") return null;
    return typeof result.package === "string" ? result.package : null;
  }

  function impactedIds(result) {
    if (!Array.isArray(result.impacted)) return [];
    return result.impacted
      .filter(function (d) { return d !== null && typeof d === "object" && typeof d.package === "string"; })
      .map(function (d) { return d.package; });
  }

  function surgeryNodeKind(nodeId, result) {
    var removed = removedPackage(result);
    if (removed === null) return null;
    if (nodeId === removed) return "removed";
    if (impactedIds(result).indexOf(nodeId) !== -1) return "impacted";
    if (Array.isArray(result.orphaned) && result.orphaned.indexOf(nodeId) !== -1) return "orphaned";
    return "bystander";
  }

  function surgeryNodeClasses(table, nodeId, result) {
    var kind = surgeryNodeKind(nodeId, result);
    return kind === null ? [] : table.surgery[kind].classes.slice();
  }

  function surgeryEdgeKind(edge, result) {
    var removed = removedPackage(result);
    if (removed === null) return null;
    if (edge.source === removed) return "removed";
    if (edge.target === removed) return "severed";
    return "bystander";
  }

  function surgeryEdgeClasses(table, edge, result) {
    var kind = surgeryEdgeKind(edge, result);
    return kind === null ? [] : table.surgery[kind].classes.slice();
  }

  // ---------- after-state overlay (R7.7) ----------
  // From resolution.resolved of a POST /operations response that passed; nothing else.

  function afterResolved(response) {
    var resolution = own(response, "resolution");
    if (resolution === null || typeof resolution !== "object" || resolution.ok !== true) return null;
    var resolved = own(resolution, "resolved");
    if (resolved === null || typeof resolved !== "object" || Array.isArray(resolved)) return null;
    return Object.keys(resolved).length ? resolved : null;
  }

  function afterVersion(nodeId, response) {
    var resolved = afterResolved(response);
    if (resolved === null || typeof nodeId !== "string") return null;
    var version = own(resolved, nodeId);
    return typeof version === "string" ? version : null;
  }

  function afterNodeKind(node, response) {
    if (afterResolved(response) === null) return null;
    var version = afterVersion(node.id, response);
    if (version === null) return "removed";
    return version !== node.version ? "changed" : "unchanged";
  }

  function afterClasses(table, kind) {
    var entry = kind === null ? undefined : own(table.after, kind);
    return entry ? entry.classes.slice() : [];
  }

  function afterNodeClasses(table, node, response) { return afterClasses(table, afterNodeKind(node, response)); }

  function afterEdgeKind(edge, response) {
    if (afterResolved(response) === null) return null;
    if (afterVersion(edge.source, response) === null || afterVersion(edge.target, response) === null) return "removed";
    return edge.conflict === true ? "healed" : "unchanged";
  }

  function afterEdgeClasses(table, edge, response) { return afterClasses(table, afterEdgeKind(edge, response)); }

  // ---------- after-surgery state of an organ (R7.8) ----------

  function afterConflictState(node, edges, response) {
    if (nodeKind(node) !== "conflict" || afterVersion(node.id, response) === null) return null;
    var torn = (Array.isArray(edges) ? edges : []).filter(function (e) {
      return e !== null && typeof e === "object" && e.conflict === true &&
        (e.source === node.id || e.target === node.id);
    });
    if (torn.length && torn.every(function (e) { return afterEdgeKind(e, response) === "healed"; })) return "closed";
    return "open";
  }

  function afterOsvEntry(nodeId, response) {
    if (typeof nodeId !== "string") return null;
    var osvAfter = own(response, "osv_after");
    if (osvAfter === null || typeof osvAfter !== "object" || Array.isArray(osvAfter)) return null;
    var entry = own(osvAfter, nodeId);
    return entry !== null && typeof entry === "object" && !Array.isArray(entry) ? entry : null;
  }

  function afterCount(entry) {
    if (entry === null || entry.is_unknown === true) return null;
    var count = entry.dedup_count;
    return Number.isInteger(count) && count >= 0 ? count : null;
  }

  function afterOsvKind(entry) {
    var count = afterCount(entry);
    if (count === null) return "osv-unknown";
    return count > 0 ? "findings" : "clean";
  }

  function afterOsvText(table, entry) {
    var kind = afterOsvKind(entry);
    var e = table.after[kind];
    if (kind !== "findings") return e.glyph + " " + e.text;
    var count = afterCount(entry);
    var text = e.glyph + " " + count + " " + (count === 1 ? e.text : e.text_many);
    var worst = entry.worst_severity;
    if (SEVERITY_ORDER.indexOf(worst) !== -1) text += ": " + worst;
    else if (Object.prototype.hasOwnProperty.call(entry, "worst_severity") && worst === null) text += ": " + SEVERITY_UNKNOWN;
    return text;
  }

  function afterStatusLines(table, node, edges, response) {
    var kind = afterNodeKind(node, response);
    if (kind !== "changed" && kind !== "unchanged") return null;
    var conflict = afterConflictState(node, edges, response);
    if (kind === "unchanged" && conflict !== "closed") return null;
    var lines = [];
    if (conflict === "closed") lines.push(table.after.closed.label);
    else if (conflict === "open") lines.push(table.after.open.glyph + " " + table.after.open.label);
    lines.push(afterOsvText(table, afterOsvEntry(node.id, response)));
    return lines;
  }

  function afterOverlayClasses(table, node, edges, response) {
    var kind = afterNodeKind(node, response);
    if (kind === null) return [];
    if (kind === "removed") return table.after.removed.classes.slice();
    var conflict = afterConflictState(node, edges, response);
    if (afterStatusLines(table, node, edges, response) === null) {
      return conflict === "open" ? [] : table.after.calm.classes.slice();
    }
    var classes = kind === "changed" ? table.after.changed.classes.slice() : [];
    if (conflict !== null) classes = classes.concat(table.after[conflict].classes);
    return classes.concat(table.after[afterOsvKind(afterOsvEntry(node.id, response))].classes);
  }

  var api = {
    SEVERITY_UNKNOWN: SEVERITY_UNKNOWN,
    own: own,
    hasFindings: hasFindings,
    nodeKind: nodeKind,
    nodeMarker: nodeMarker,
    nodeAssumed: nodeAssumed,
    nodeNoWheel: nodeNoWheel,
    noWheelMarker: noWheelMarker,
    nodeClasses: nodeClasses,
    worstSeverity: worstSeverity,
    severityText: severityText,
    nodeBreathMs: nodeBreathMs,
    nodeUrgent: nodeUrgent,
    edgeKind: edgeKind,
    edgeClasses: edgeClasses,
    ecgState: ecgState,
    surgeryNodeKind: surgeryNodeKind,
    surgeryNodeClasses: surgeryNodeClasses,
    surgeryEdgeKind: surgeryEdgeKind,
    surgeryEdgeClasses: surgeryEdgeClasses,
    afterVersion: afterVersion,
    afterNodeKind: afterNodeKind,
    afterNodeClasses: afterNodeClasses,
    afterEdgeKind: afterEdgeKind,
    afterEdgeClasses: afterEdgeClasses,
    afterConflictState: afterConflictState,
    afterOsvEntry: afterOsvEntry,
    afterOsvKind: afterOsvKind,
    afterOsvText: afterOsvText,
    afterStatusLines: afterStatusLines,
    afterOverlayClasses: afterOverlayClasses
  };

  if (typeof module === "object" && module.exports) module.exports = api;
  else root.PostMortemVisual = api;
})(typeof window !== "undefined" ? window : this);