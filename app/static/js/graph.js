/*
 * PostMortem 2.0 - the organ map (task 12.2 part 2a). Vanilla JS + vendored Cytoscape.js.
 *
 * Listens for "postmortem:patient-loaded" (app.js) and draws the GET
 * /api/patients/{id} payload as a Cytoscape graph plus an accessible organ list.
 * Which classes an element gets comes from window.PostMortemVisual (the mirror of
 * app/visual.py) and the VISUAL_LANGUAGE table; this file only says how each class
 * looks. Text goes in with textContent only; Cytoscape draws labels on a canvas.
 *
 * Motion encodes data: breathing period per node kind comes from the table
 * (breath_ms), Unknown organs drift in fog, conflict edges pulse. All of it stops
 * under prefers-reduced-motion; the static styles carry the same information.
 *
 * Selecting a node (click, or a button in the organ list) only selects and
 * announces it for now; the evidence drawer is part 2b.
 */
(function () {
  "use strict";

  var V = window.PostMortemVisual;
  var PM = window.PostMortem;
  var VL = PM.visualLanguage;

  var KIND_ORDER = ["conflict", "vulnerable", "vulnerable-unknown-severity", "unknown", "healthy"];
  var NODE_SIZE = 44;
  var BREATH_DEPTH = 0.05;          // +-5 % size: a gentle breath, not a bounce
  var FOG_PERIOD_MS = 7000;
  var ARTERY_PERIOD_MS = 700;
  var FRAME_MS = 66;                // ~15 fps is plenty for slow motion
  var BREADTHFIRST_MAX_NODES = 30;  // beyond this a force layout stays more readable
  var MAX_FIT_ZOOM = 1.5;           // small patients should not fill the slab with giant organs
  var HIGHLIGHT = "is-highlighted"; // hover/focus from the organ list (not a data class)

  var cy = null;
  var current = null;
  var buttons = Object.create(null);
  var breathing = null;
  var fogged = null;
  var arteries = null;
  var raf = null;
  var lastFrame = 0;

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

  // ---------- text for nodes and edges ----------

  function statusText(node, vulns) {
    var kind = V.nodeKind(node, vulns);
    var text = kind === "unknown" ? "Unknown: no evidence" : VL.nodes[kind].label;
    var marker = V.nodeMarker(node, vulns);
    if (marker !== null) text += ", " + VL.markers[marker].label.toLowerCase();
    if (kind === "unknown" && node.unknown_reason) text += " (" + node.unknown_reason + ")";
    return text;
  }

  function nodeLabel(node, vulns) {
    var kind = V.nodeKind(node, vulns);
    var second = VL.nodes[kind].glyph + " " + VL.nodes[kind].label;
    if (V.nodeMarker(node, vulns) !== null) second += " + findings";
    return node.id + (node.version ? " " + node.version : "") + "\n" + second;
  }

  function edgeText(edge, nodesById) {
    var target = V.own(nodesById, edge.target);
    var spec = edge.specifier ? edge.specifier : "(any version)";
    var text = edge.source + " requires " + edge.target + " " + spec;
    if (V.edgeKind(edge, nodesById) === "conflict" && target && target.version) {
      text += ", but the manifest pins " + target.version;
    }
    return text;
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
    var els = [];
    Object.keys(byId).forEach(function (id) {
      var n = byId[id];
      var kind = V.nodeKind(n, vulns);
      els.push({
        group: "nodes",
        data: {
          id: id,
          label: nodeLabel(n, vulns),
          breath: VL.nodes[kind].breath_ms || 0,
          fog: kind === "unknown" && V.nodeMarker(n, vulns) === null,
          phase: phaseOf(id)
        },
        classes: V.nodeClasses(VL, n, vulns).join(" ")
      });
    });
    (Array.isArray(payload.edges) ? payload.edges : []).forEach(function (e, i) {
      if (!e || !V.own(byId, e.source) || !V.own(byId, e.target)) return;
      var kind = V.edgeKind(e, byId);
      var target = V.own(byId, e.target);
      els.push({
        group: "edges",
        data: {
          id: "e:" + i,   // ':' never appears in a canonical package name
          source: e.source,
          target: e.target,
          pulse: kind === "conflict",
          label: kind === "conflict"
            ? "torn: needs " + (e.specifier || "?") + (target.version ? " \u00b7 pinned " + target.version : "")
            : "",
          text: edgeText(e, byId)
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
      blood: cssVar("--blood", "#ff7a7a"),
      ichor: cssVar("--ichor", "#9be37a"),
      amber: cssVar("--amber", "#ffc05c"),
      ash: cssVar("--ash", "#bcb7b0"),
      fog: cssVar("--fog", "#a3acb6"),
      focus: cssVar("--focus", "#ffd98a"),
      font: cssVar("--font-body", "Georgia, serif")
    };
    return [
      { selector: "node", style: {
        width: NODE_SIZE, height: NODE_SIZE, shape: "ellipse",
        "background-color": "#3a343d", "border-width": 2, "border-color": c.boneDim,
        label: "data(label)", color: c.bone, "font-family": c.font, "font-size": 11,
        "text-wrap": "wrap", "text-max-width": 150, "text-valign": "bottom", "text-halign": "center",
        "text-margin-y": 7, "text-outline-color": c.bg, "text-outline-width": 3,
        "min-zoomed-font-size": 6,
        "underlay-shape": "ellipse", "underlay-color": c.bone, "underlay-opacity": 0, "underlay-padding": 0
      } },
      { selector: ".node-healthy", style: {
        "background-color": "#e9e1cf", "border-color": "#f7f1e4",
        "underlay-opacity": 0.1, "underlay-padding": 6
      } },
      { selector: ".node-vuln", style: {
        shape: "hexagon", "background-color": "#23361b", "border-color": c.ichor, "border-width": 3,
        "underlay-color": c.ichor, "underlay-opacity": 0.34, "underlay-padding": 11
      } },
      { selector: ".node-vuln.sev-unknown", style: {
        "background-color": "#2e2d2b", "border-color": c.ash, "underlay-color": c.ash
      } },
      { selector: ".node-conflict", style: {
        shape: "diamond", "background-color": "#3e1016", "border-color": c.blood, "border-width": 3,
        "underlay-color": c.blood, "underlay-opacity": 0.3, "underlay-padding": 9
      } },
      { selector: ".node-unknown", style: {
        shape: "round-rectangle", "background-color": c.fog, "background-opacity": 0.18,
        "border-style": "dashed", "border-color": c.fog, "color": c.fog,
        "underlay-color": c.fog, "underlay-opacity": 0.22, "underlay-padding": 16
      } },
      { selector: ".has-findings", style: {
        "underlay-color": c.ichor, "underlay-opacity": 0.4, "underlay-padding": 13
      } },
      { selector: ".has-findings.sev-unknown", style: { "underlay-color": c.ash } },
      { selector: "edge", style: {
        width: 1.6, "curve-style": "bezier",
        "line-color": c.boneDim, "line-opacity": 0.55,
        "target-arrow-shape": "triangle", "target-arrow-color": c.boneDim, "arrow-scale": 0.9,
        "font-family": c.font, "font-size": 10, color: c.blood,
        "text-background-color": c.bg, "text-background-opacity": 0.88,
        "text-background-padding": 3, "text-background-shape": "round-rectangle",
        "min-zoomed-font-size": 6
      } },
      { selector: ".edge-conflict", style: {
        width: 4, "line-color": c.blood, "line-opacity": 1,
        "line-style": "dashed", "line-dash-pattern": [12, 5],
        "target-arrow-color": c.blood, label: "data(label)", "z-index": 10
      } },
      { selector: ".edge-unknown", style: {
        width: 2, "line-color": c.amber, "line-opacity": 0.9,
        "line-style": "dotted", "target-arrow-color": c.amber
      } },
      { selector: "." + HIGHLIGHT, style: {
        "overlay-color": c.focus, "overlay-opacity": 0.16, "overlay-padding": 8
      } },
      { selector: "node:selected", style: {
        "border-color": c.focus, "border-width": 4,
        "overlay-color": c.focus, "overlay-opacity": 0.12, "overlay-padding": 7
      } },
      { selector: "edge:selected", style: {
        "line-opacity": 1, "overlay-color": c.focus, "overlay-opacity": 0.18, "overlay-padding": 4
      } }
    ];
  }

  // ---------- layout, zoom, pan ----------

  function runLayout() {
    var roots = cy.nodes().roots();
    var tree = cy.nodes().length <= BREADTHFIRST_MAX_NODES && roots.nonempty() && cy.edges().nonempty();
    var options = tree
      ? { name: "breadthfirst", directed: true, roots: roots, spacingFactor: 1.25, avoidOverlap: true,
          nodeDimensionsIncludeLabels: true, padding: 30, animate: false, fit: false }
      : { name: "cose", randomize: true, animate: false, nodeDimensionsIncludeLabels: true, padding: 30,
          idealEdgeLength: function () { return 110; }, nodeRepulsion: function () { return 14000; }, fit: false };
    cy.layout(options).run();
    fitToScreen();
  }

  function fitToScreen() {
    if (!cy) return;
    cy.resize();
    cy.fit(cy.elements(), 40);
    if (cy.zoom() > MAX_FIT_ZOOM) {
      cy.zoom(MAX_FIT_ZOOM);
      cy.center();
    }
  }

  function zoomBy(factor) {
    if (!cy) return;
    cy.zoom({ level: cy.zoom() * factor, renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 } });
  }

  function bringIntoView(node) {
    var p = node.renderedPosition();
    var margin = 40;
    if (p.x > margin && p.y > margin && p.x < cy.width() - margin && p.y < cy.height() - margin) return;
    if (PM.reducedMotion()) cy.center(node);
    else cy.animate({ center: { eles: node } }, { duration: 350 });
  }

  // ---------- organ list (keyboard and screen reader mirror of the graph) ----------

  function renderList(byId, vulns) {
    var list = $("organ-list");
    list.replaceChildren();
    buttons = Object.create(null);
    var ids = Object.keys(byId).sort(function (a, b) {
      var ka = KIND_ORDER.indexOf(V.nodeKind(byId[a], vulns));
      var kb = KIND_ORDER.indexOf(V.nodeKind(byId[b], vulns));
      return ka - kb || (a < b ? -1 : a > b ? 1 : 0);
    });
    ids.forEach(function (id) {
      var n = byId[id];
      var kind = V.nodeKind(n, vulns);
      var marker = V.nodeMarker(n, vulns);

      var button = document.createElement("button");
      button.type = "button";
      button.className = "organ";
      button.setAttribute("data-kind", kind);
      if (marker !== null) button.setAttribute("data-marker", marker);
      button.setAttribute("aria-pressed", "false");

      var glyph = document.createElement("span");
      glyph.className = "organ-glyph";
      glyph.setAttribute("aria-hidden", "true");
      glyph.textContent = VL.nodes[kind].glyph;
      var name = document.createElement("span");
      name.className = "organ-name";
      name.textContent = id;
      var version = document.createElement("span");
      version.className = "organ-version";
      version.textContent = n.version ? n.version : "unpinned";
      var status = document.createElement("span");
      status.className = "organ-status";
      status.textContent = statusText(n, vulns);
      button.append(glyph, name, version, status);

      button.addEventListener("click", function () { selectFromList(id); });
      button.addEventListener("mouseenter", function () { highlight(id, true); });
      button.addEventListener("mouseleave", function () { highlight(id, false); });
      button.addEventListener("focus", function () { highlight(id, true); });
      button.addEventListener("blur", function () { highlight(id, false); });

      var item = document.createElement("li");
      item.append(button);
      list.append(item);
      buttons[id] = button;
    });
    $("organ-count").textContent = "(" + ids.length + ")";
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

  function announceNode(id) {
    var n = current && V.own(current.byId, id);
    if (!n) return;
    PM.announce("Selected " + id + (n.version ? " " + n.version : "") + ": " +
      statusText(n, current.payload.vulnerabilities || {}) +
      ". The evidence drawer arrives in the next build.");
  }

  function selectFromList(id) {
    if (!cy) {
      syncList(id, false);
      announceNode(id);
      return;
    }
    var node = cy.getElementById(id);
    if (node.empty()) return;
    if (node.selected()) announceNode(id);
    else {
      cy.elements().unselect();
      node.select();
    }
    bringIntoView(node);
  }

  // ---------- motion ----------

  function frame(t) {
    raf = window.requestAnimationFrame(frame);
    if (document.hidden || t - lastFrame < FRAME_MS) return;
    lastFrame = t;
    cy.batch(function () {
      breathing.forEach(function (n) {
        var size = NODE_SIZE * (1 + BREATH_DEPTH * Math.sin((t / n.data("breath")) * 2 * Math.PI + n.data("phase")));
        n.style({ width: size, height: size });
      });
      fogged.forEach(function (n) {
        var k = 0.5 + 0.5 * Math.sin((t / FOG_PERIOD_MS) * 2 * Math.PI + n.data("phase"));
        n.style({ "underlay-opacity": 0.12 + 0.2 * k, "underlay-padding": 12 + 10 * k });
      });
      var beat = 0.5 + 0.5 * Math.sin((t / ARTERY_PERIOD_MS) * 2 * Math.PI);
      arteries.forEach(function (e) {
        e.style({ width: 3.2 + 2.4 * beat, "line-dash-offset": -((t / 35) % 34) });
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

  // ---------- lifecycle ----------

  function destroy() {
    stopMotion();
    if (cy) cy.destroy();
    cy = null;
    current = null;
    breathing = fogged = arteries = null;
    $("organ-list").replaceChildren();
    $("organ-count").textContent = "";
    buttons = Object.create(null);
  }

  function draw(detail) {
    destroy();
    var payload = detail.payload;
    var byId = indexNodes(payload);
    var vulns = payload.vulnerabilities || {};
    current = { payload: payload, byId: byId };
    renderList(byId, vulns);

    var container = $("graph");
    var nodeCount = Object.keys(byId).length;
    var edgeCount = Array.isArray(payload.edges) ? payload.edges.length : 0;
    container.setAttribute("aria-label", "Dependency graph of " + plural(nodeCount, "organ", "organs") +
      " and " + plural(edgeCount, "vessel", "vessels") + ". Use the organ list to explore it by keyboard.");

    if (typeof window.cytoscape !== "function") {
      var note = document.createElement("p");
      note.className = "graph-fallback";
      note.textContent = "The graph library did not load, so the slab cannot draw the organs. " +
        "Use the organ list to explore this patient, or reload the page to try again.";
      container.replaceChildren(note);
      return;
    }
    container.replaceChildren();
    cy = window.cytoscape({
      container: container,
      elements: elementsFor(payload, byId),
      style: stylesheet(),
      layout: { name: "preset" },
      minZoom: 0.15,
      maxZoom: 3,
      boxSelectionEnabled: false,
      selectionType: "single"
    });
    breathing = cy.nodes().filter(function (n) { return n.data("breath") > 0; });
    fogged = cy.nodes().filter(function (n) { return n.data("fog") === true; });
    arteries = cy.edges().filter(function (e) { return e.data("pulse") === true; });

    cy.on("select", "node", function (evt) {
      syncList(evt.target.id(), true);
      announceNode(evt.target.id());
    });
    cy.on("unselect", "node", function () {
      var selected = cy.nodes(":selected");
      syncList(selected.nonempty() ? selected[0].id() : null, false);
    });
    cy.on("select", "edge", function (evt) {
      syncList(null, false);
      PM.announce("Selected vessel: " + evt.target.data("text") + ".");
    });
    cy.on("tap", function (evt) { if (evt.target === cy) cy.elements().unselect(); });
    cy.on("mouseover", "node", function (evt) { evt.target.addClass(HIGHLIGHT); });
    cy.on("mouseout", "node", function (evt) { evt.target.removeClass(HIGHLIGHT); });

    runLayout();
    startMotion();
  }

  // ---------- wiring ----------

  var resizeTimer = null;
  window.addEventListener("resize", function () {
    if (!cy) return;
    window.clearTimeout(resizeTimer);
    resizeTimer = window.setTimeout(fitToScreen, 150);
  });

  var motionQuery = window.matchMedia ? window.matchMedia("(prefers-reduced-motion: reduce)") : null;
  if (motionQuery && motionQuery.addEventListener) {
    motionQuery.addEventListener("change", function () { startMotion(); });
  }

  $("zoom-in").addEventListener("click", function () { zoomBy(1.25); });
  $("zoom-out").addEventListener("click", function () { zoomBy(0.8); });
  $("zoom-fit").addEventListener("click", fitToScreen);

  document.addEventListener("postmortem:patient-loaded", function (evt) {
    var ready = document.fonts && document.fonts.ready ? document.fonts.ready : Promise.resolve();
    ready.then(function () { draw(evt.detail); });
  });
  document.addEventListener("postmortem:patient-cleared", destroy);
})();