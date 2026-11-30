/*
 * PostMortem 2.0 - the organ map (task 12.2 parts 2a and 2b). Vanilla JS + vendored Cytoscape.js.
 *
 * Listens for "postmortem:patient-loaded" (app.js) and draws the GET
 * /api/patients/{id} payload as a Cytoscape graph plus an accessible organ list.
 * Which classes an element gets comes from window.PostMortemVisual (the mirror of
 * app/visual.py) and the VISUAL_LANGUAGE table; this file only says how each class
 * looks. Text goes in with textContent only; Cytoscape draws labels on a canvas.
 *
 * Readability: organs are 88 model units wide, and labels are rescaled on every zoom
 * so they never render smaller than 13 px (edges 12 px) unless the user zooms far out.
 * The layout fills the whole canvas and is fitted to the screen on load.
 *
 * Motion encodes data: breathing period per node kind comes from the table
 * (breath_ms), Unknown organs drift in fog, conflict edges pulse, and after a force
 * remove the dependents that declare the removed package shake once. All of it stops
 * under prefers-reduced-motion; the static styles (shape, colour, thick outline,
 * text) carry the same information.
 *
 * Clicking an organ, or activating its button in the organ list, dispatches
 *   "postmortem:organ-open"  detail = {id, opener}
 * which drawer.js answers by opening the evidence drawer. drawer.js drives the
 * what-if view through window.PostMortem.graph (applySurgery, clearSurgery, focusOrgan).
 */
(function () {
  "use strict";

  var V = window.PostMortemVisual;
  var PM = window.PostMortem;
  var VL = PM.visualLanguage;

  var KIND_ORDER = ["conflict", "vulnerable", "vulnerable-unknown-severity", "unknown", "healthy"];
  var NODE_SIZE = 88;
  var NODE_FONT = 17;               // model units at zoom 1
  var EDGE_FONT = 14;
  var MIN_NODE_LABEL_PX = 13;       // rendered size floor for organ labels...
  var MIN_EDGE_LABEL_PX = 12;       // ...and vessel labels
  var MAX_LABEL_SCALE = 2.6;        // past this zoom-out, labels shrink with the graph again
  var BREATH_DEPTH = 0.05;          // +-5 % size: a gentle breath, not a bounce
  var FOG_PERIOD_MS = 7000;
  var ARTERY_PERIOD_MS = 700;
  var FRAME_MS = 66;                // ~15 fps is plenty for slow motion
  var BREADTHFIRST_MAX_NODES = 30;  // beyond this a force layout stays more readable
  var MAX_FIT_ZOOM = 1.25;          // small patients should not fill the slab with giant organs
  var FIT_PADDING = 28;
  var SHAKE_MS = 1100;
  var SHAKE_PX = 10;
  var HIGHLIGHT = "is-highlighted"; // hover/focus from the organ list (not a data class)

  var SURGERY_CLASSES = Object.keys(VL.surgery).reduce(function (all, kind) {
    return all.concat(VL.surgery[kind].classes);
  }, []).join(" ");
  var REMOVED_CLASS = VL.surgery.removed.classes[0];

  var cy = null;
  var current = null;
  var buttons = Object.create(null);
  var notes = Object.create(null);
  var breathing = null;
  var fogged = null;
  var arteries = null;
  var raf = null;
  var lastFrame = 0;
  var labelRaf = null;
  var shakeRaf = null;
  var shakeOrigin = null;

  function $(id) { return document.getElementById(id); }
  function cssVar(name, fallback) {
    var value = window.getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    return value || fallback;
  }
  function clamp(x, lo, hi) { return Math.min(hi, Math.max(lo, x)); }
  function phaseOf(id) {
    var h = 0;
    for (var i = 0; i < id.length; i += 1) h = (h * 31 + id.charCodeAt(i)) % 100003;
    return (h / 100003) * Math.PI * 2;
  }
  function plural(n, one, many) { return n + " " + (n === 1 ? one : many); }
  function sel(section, kind) { return "." + VL[section][kind].classes.join("."); }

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
        "background-color": "#3a343d", "border-width": 3, "border-color": c.boneDim,
        label: "data(label)", color: c.bone, "font-family": c.font, "font-size": NODE_FONT,
        "font-weight": 600, "text-wrap": "wrap", "text-max-width": 220,
        "text-valign": "bottom", "text-halign": "center", "text-margin-y": 10,
        "text-outline-color": c.bg, "text-outline-width": 4, "line-height": 1.25,
        "underlay-shape": "ellipse", "underlay-color": c.bone, "underlay-opacity": 0, "underlay-padding": 0
      } },
      { selector: ".node-healthy", style: {
        "background-color": "#e9e1cf", "border-color": "#f7f1e4",
        "underlay-opacity": 0.1, "underlay-padding": 10
      } },
      { selector: ".node-vuln", style: {
        shape: "hexagon", "background-color": "#23361b", "border-color": c.ichor, "border-width": 5,
        "underlay-color": c.ichor, "underlay-opacity": 0.34, "underlay-padding": 20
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
      { selector: "edge", style: {
        width: 2.4, "curve-style": "bezier",
        "line-color": c.boneDim, "line-opacity": 0.6,
        "target-arrow-shape": "triangle", "target-arrow-color": c.boneDim, "arrow-scale": 1.3,
        "font-family": c.font, "font-size": EDGE_FONT, "font-weight": 600, color: c.blood,
        "text-background-color": c.bg, "text-background-opacity": 0.9,
        "text-background-padding": 4, "text-background-shape": "round-rectangle"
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
      // force remove (what-if): classes come from VISUAL_LANGUAGE["surgery"]
      { selector: "node" + sel("surgery", "bystander"), style: { opacity: 0.3 } },
      { selector: "edge" + sel("surgery", "bystander"), style: { opacity: 0.15 } },
      { selector: "node" + sel("surgery", "removed"), style: {
        opacity: 0.45, "border-style": "dashed", "border-color": c.boneDim,
        "background-opacity": 0.12, "underlay-opacity": 0, color: c.boneDim
      } },
      { selector: "edge" + sel("surgery", "removed"), style: { opacity: 0.3, "line-style": "dashed" } },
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

  // ---------- labels stay readable at any fit ----------

  function scaleLabels() {
    labelRaf = null;
    if (!cy) return;
    var z = cy.zoom();
    var nodeFont = clamp(MIN_NODE_LABEL_PX / z, NODE_FONT, NODE_FONT * MAX_LABEL_SCALE);
    var edgeFont = clamp(MIN_EDGE_LABEL_PX / z, EDGE_FONT, EDGE_FONT * MAX_LABEL_SCALE);
    cy.batch(function () {
      cy.nodes().style({
        "font-size": nodeFont,
        "text-max-width": Math.round(nodeFont * 13),
        "text-margin-y": Math.round(nodeFont * 0.6)
      });
      cy.edges().style({ "font-size": edgeFont });
    });
  }

  function queueScaleLabels() {
    if (labelRaf === null) labelRaf = window.requestAnimationFrame(scaleLabels);
  }

  // ---------- layout, zoom, pan ----------

  function layoutOptions(first) {
    var box = { x1: 0, y1: 0, w: Math.max(cy.width(), 320), h: Math.max(cy.height(), 320) };
    var roots = cy.nodes().roots();
    var tree = cy.nodes().length <= BREADTHFIRST_MAX_NODES && roots.nonempty() && cy.edges().nonempty();
    if (tree) {
      return { name: "breadthfirst", directed: true, roots: roots, boundingBox: box, spacingFactor: 1.05,
               avoidOverlap: true, nodeDimensionsIncludeLabels: true, animate: false, fit: false };
    }
    return { name: "cose", randomize: first, animate: false, boundingBox: box, nodeDimensionsIncludeLabels: true,
             idealEdgeLength: function () { return 170; }, nodeRepulsion: function () { return 60000; },
             gravity: 0.6, fit: false };
  }

  // Two passes: the first fit decides how big labels must be, the second lays out
  // with those label sizes so they do not overlap.
  function runLayout() {
    cy.resize();
    cy.layout(layoutOptions(true)).run();
    fitToScreen();
    cy.layout(layoutOptions(false)).run();
    fitToScreen();
  }

  function fitToScreen() {
    if (!cy) return;
    cy.resize();
    cy.fit(cy.elements(), FIT_PADDING);
    if (cy.zoom() > MAX_FIT_ZOOM) {
      cy.zoom(MAX_FIT_ZOOM);
      cy.center();
    }
    scaleLabels();
  }

  function zoomBy(factor) {
    if (!cy) return;
    cy.zoom({ level: cy.zoom() * factor, renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 } });
  }

  function bringIntoView(node) {
    var p = node.renderedPosition();
    var margin = 60;
    if (p.x > margin && p.y > margin && p.x < cy.width() - margin && p.y < cy.height() - margin) return;
    if (PM.reducedMotion()) cy.center(node);
    else cy.animate({ center: { eles: node } }, { duration: 350 });
  }

  // ---------- organ list (keyboard and screen reader mirror of the graph) ----------

  function renderList(byId, vulns) {
    var list = $("organ-list");
    list.replaceChildren();
    buttons = Object.create(null);
    notes = Object.create(null);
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

  function openOrgan(id) {
    document.dispatchEvent(new CustomEvent("postmortem:organ-open", {
      detail: { id: id, opener: buttons[id] || null }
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
        if (n.hasClass(REMOVED_CLASS)) return;
        var size = NODE_SIZE * (1 + BREATH_DEPTH * Math.sin((t / n.data("breath")) * 2 * Math.PI + n.data("phase")));
        n.style({ width: size, height: size });
      });
      fogged.forEach(function (n) {
        var k = 0.5 + 0.5 * Math.sin((t / FOG_PERIOD_MS) * 2 * Math.PI + n.data("phase"));
        n.style({ "underlay-opacity": 0.12 + 0.2 * k, "underlay-padding": 22 + 18 * k });
      });
      var beat = 0.5 + 0.5 * Math.sin((t / ARTERY_PERIOD_MS) * 2 * Math.PI);
      arteries.forEach(function (e) {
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

  function clearSurgery() {
    stopShake();
    if (cy) cy.elements().removeClass(SURGERY_CLASSES);
    Object.keys(buttons).forEach(function (id) {
      buttons[id].removeAttribute("data-surgery");
      notes[id].textContent = "";
      notes[id].hidden = true;
    });
  }

  function applySurgery(result) {
    clearSurgery();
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
        cy.getElementById(result.package).removeStyle("width height");
      });
      shake(cy.nodes().filter(function (n) { return V.surgeryNodeKind(n.id(), result) === "impacted"; }));
    }
    Object.keys(buttons).forEach(function (id) {
      var kind = V.surgeryNodeKind(id, result);
      buttons[id].setAttribute("data-surgery", kind);
      notes[id].textContent = VL.surgery[kind].label;
      notes[id].hidden = kind === "bystander";
    });
  }

  // ---------- lifecycle ----------

  function destroy() {
    stopShake();
    stopMotion();
    if (labelRaf !== null) window.cancelAnimationFrame(labelRaf);
    labelRaf = null;
    if (cy) cy.destroy();
    cy = null;
    current = null;
    breathing = fogged = arteries = null;
    $("organ-list").replaceChildren();
    $("organ-count").textContent = "";
    buttons = Object.create(null);
    notes = Object.create(null);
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
      minZoom: 0.1,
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
    cy.on("select", "edge", function (evt) {
      syncList(null, false);
      PM.announce("Selected vessel: " + evt.target.data("text") + ".");
    });
    cy.on("tap", function (evt) { if (evt.target === cy) cy.elements().unselect(); });
    cy.on("mouseover", "node", function (evt) { evt.target.addClass(HIGHLIGHT); });
    cy.on("mouseout", "node", function (evt) { evt.target.removeClass(HIGHLIGHT); });
    cy.on("zoom", queueScaleLabels);

    runLayout();
    startMotion();
    window.requestAnimationFrame(fitToScreen);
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
    motionQuery.addEventListener("change", function () {
      stopShake();
      startMotion();
    });
  }

  $("zoom-in").addEventListener("click", function () { zoomBy(1.25); });
  $("zoom-out").addEventListener("click", function () { zoomBy(0.8); });
  $("zoom-fit").addEventListener("click", fitToScreen);

  document.addEventListener("postmortem:patient-loaded", function (evt) {
    var ready = document.fonts && document.fonts.ready ? document.fonts.ready : Promise.resolve();
    ready.then(function () { draw(evt.detail); });
  });
  document.addEventListener("postmortem:patient-cleared", destroy);

  PM.graph = {
    applySurgery: applySurgery,
    clearSurgery: clearSurgery,
    fit: fitToScreen,
    focusOrgan: function (id) {
      if (buttons[id]) buttons[id].focus();
    }
  };
})();