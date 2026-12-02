/*
 * Mirror of the rules in app/visual.py: node_kind, node_marker, node_assumed, node_classes,
 * worst_severity, node_breath_ms, node_urgent,
 * edge_kind, edge_classes, ecg_state and the force-remove (surgery) helpers.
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

  function nodeClasses(table, node, vulnerabilities) {
    var classes = table.nodes[nodeKind(node, vulnerabilities)].classes.slice();
    var marker = nodeMarker(node, vulnerabilities);
    if (marker !== null) classes = classes.concat(table.markers[marker].classes);
    if (nodeAssumed(node)) classes = classes.concat(table.markers.assumed.classes);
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

  var api = {
    SEVERITY_UNKNOWN: SEVERITY_UNKNOWN,
    own: own,
    hasFindings: hasFindings,
    nodeKind: nodeKind,
    nodeMarker: nodeMarker,
    nodeAssumed: nodeAssumed,
    nodeClasses: nodeClasses,
    worstSeverity: worstSeverity,
    nodeBreathMs: nodeBreathMs,
    nodeUrgent: nodeUrgent,
    edgeKind: edgeKind,
    edgeClasses: edgeClasses,
    ecgState: ecgState,
    surgeryNodeKind: surgeryNodeKind,
    surgeryNodeClasses: surgeryNodeClasses,
    surgeryEdgeKind: surgeryEdgeKind,
    surgeryEdgeClasses: surgeryEdgeClasses
  };

  if (typeof module === "object" && module.exports) module.exports = api;
  else root.PostMortemVisual = api;
})(typeof window !== "undefined" ? window : this);