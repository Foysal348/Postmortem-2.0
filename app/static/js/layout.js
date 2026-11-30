/*
 * Layered layout and fit for the organ map. Pure functions, no DOM, so
 * tests/unit/test_layout_js.py runs this file under Node and checks the geometry:
 * no organ, organ label or vessel label overlaps another, and after fit every box is
 * inside the canvas.
 *
 * How it works:
 * - Layers: requirers above the packages they require. Back edges of cycles are
 *   ignored for layering (DFS), then each node goes one layer below its deepest parent.
 * - Rows: a wide layer wraps into several rows so the drawing matches the canvas
 *   shape. Targets of labelled (conflict) vessels go in the first row of their layer,
 *   so a torn artery spans a single gap.
 * - Spacing: column width comes from the widest measured label; row height leaves a
 *   free band between rows, and each vessel label is moved into the band just below
 *   its upper end (returned as text margins relative to the edge midpoint).
 * - Fonts: label sizes are chosen so they render at least minNodePx / minEdgePx at
 *   the fitted zoom; plan() iterates layout and fit until the zoom settles.
 * - Fit: the viewport is computed from the boxes (organ + halo + label, vessel
 *   labels), with an optional top inset for an overlay such as the what-if banner.
 *
 * Box sizes include the largest animated halo (fog, breathing) and outline, so
 * motion never pushes anything past the canvas edge.
 */
(function (root) {
  "use strict";

  var DEFAULTS = {
    nodeSize: 88,          // organ width/height in model units
    halo: 46,              // largest underlay (fog drift) plus breathing growth
    border: 9,             // thickest outline (impacted organ)
    baseNodeFont: 17,
    baseEdgeFont: 14,
    minNodePx: 13,         // rendered size floor at fit
    minEdgePx: 12,
    maxLabelScale: 3.2,    // fonts never grow past base * this
    lineHeight: 1.25,
    edgeLabelPad: 4,       // matches text-background-padding in graph.js
    padding: 28,           // screen pixels kept free around the drawing
    maxZoom: 1.25,
    minZoom: 0.1,
    iterations: 14,
    overshoot: 1.06      // aim a little above the floor so the loop settles above it
  };

  function merge(options) {
    var o = {};
    Object.keys(DEFAULTS).forEach(function (k) { o[k] = DEFAULTS[k]; });
    Object.keys(options || {}).forEach(function (k) { if (options[k] !== undefined) o[k] = options[k]; });
    return o;
  }

  function clamp(x, lo, hi) { return Math.min(hi, Math.max(lo, x)); }

  function widest(lines, px, measure) {
    return lines.reduce(function (w, line) { return Math.max(w, measure(line, px)); }, 0);
  }

  // ---------- layers ----------

  function computeLayers(ids, edges) {
    var index = Object.create(null);
    ids.forEach(function (id, i) { index[id] = i; });
    var out = ids.map(function () { return []; });
    var indeg = ids.map(function () { return 0; });
    edges.forEach(function (e) {
      var s = index[e.source];
      var t = index[e.target];
      if (s === undefined || t === undefined || s === t) return;
      out[s].push(t);
      indeg[t] += 1;
    });

    var state = ids.map(function () { return 0; });   // 0 new, 1 on stack, 2 done
    var parents = ids.map(function () { return []; });
    var finish = [];
    function visit(u) {
      state[u] = 1;
      out[u].forEach(function (v) {
        if (state[v] === 1) return;                     // back edge of a cycle
        parents[v].push(u);
        if (state[v] === 0) visit(v);
      });
      state[u] = 2;
      finish.push(u);
    }
    ids.forEach(function (_, i) { if (indeg[i] === 0 && state[i] === 0) visit(i); });
    ids.forEach(function (_, i) { if (state[i] === 0) visit(i); });

    var layer = ids.map(function () { return 0; });
    for (var k = finish.length - 1; k >= 0; k -= 1) {
      var u = finish[k];
      out[u].forEach(function (v) {
        if (parents[v].indexOf(u) !== -1 && layer[v] < layer[u] + 1) layer[v] = layer[u] + 1;
      });
    }
    return { layer: layer, parents: parents };
  }

  // ---------- one layout for given fonts ----------

  function layout(input, nf, ef, o) {
    var measure = input.measure;
    var nodes = input.nodes || [];
    var edges = (input.edges || []).filter(function (e) { return e && e.source !== undefined && e.target !== undefined; });
    var ids = nodes.map(function (n) { return n.id; });
    var n = ids.length;
    var vp = input.viewport || { width: 800, height: 600 };

    var r = o.nodeSize / 2;
    var reach = r * 1.05 + o.halo;
    var margin = Math.round(nf * 0.6);
    var labelTop = r * 1.05 + o.border + margin;

    var geo = nodes.map(function (node) {
      var lines = node.lines && node.lines.length ? node.lines : [String(node.id)];
      var w = widest(lines, nf, measure);
      var h = lines.length * nf * o.lineHeight;
      return {
        labelW: w,
        labelH: h,
        halfW: Math.max(reach, w / 2 + 6),
        top: reach,
        bottom: Math.max(reach, labelTop + h + 6)
      };
    });

    var labelled = edges.filter(function (e) { return e.label && e.label.length; });
    var edgeGeo = Object.create(null);
    var bandLabel = 0;
    labelled.forEach(function (e) {
      var w = widest(e.label, ef, measure) + 2 * o.edgeLabelPad + 6;
      var h = e.label.length * ef * o.lineHeight + 2 * o.edgeLabelPad;
      edgeGeo[e.id] = { w: w, h: h };
      bandLabel = Math.max(bandLabel, h);
    });

    // Each organ gets a slot as wide as its own label (or halo), plus a gap.
    var gap = Math.max(nf * 1.2, 20);
    var avgW = n ? geo.reduce(function (s, g) { return s + 2 * g.halfW; }, 0) / n + gap : 2 * reach + gap;
    var topMax = geo.reduce(function (m, g) { return Math.max(m, g.top); }, reach);
    var bottomMax = geo.reduce(function (m, g) { return Math.max(m, g.bottom); }, reach);
    var band = bandLabel + Math.max(nf * 1.2, 24);
    var rowH = bottomMax + band + topMax;

    var availW = Math.max(40, vp.width - 2 * o.padding);
    var availH = Math.max(40, vp.height - (vp.topInset || 0) - 2 * o.padding);
    var perRow = clamp(Math.ceil(Math.sqrt(n * (availW / availH) * rowH / avgW)), 2, Math.max(2, n));

    var lay = computeLayers(ids, edges);
    var index = Object.create(null);
    ids.forEach(function (id, i) { index[id] = i; });
    var labelledIn = ids.map(function () { return false; });
    labelled.forEach(function (e) {
      var t = index[e.target];
      if (t !== undefined && e.source !== e.target) labelledIn[t] = true;
    });

    var byLayer = [];
    ids.forEach(function (_, i) {
      var L = lay.layer[i];
      if (!byLayer[L]) byLayer[L] = [];
      byLayer[L].push(i);
    });

    var x = ids.map(function () { return 0; });
    var y = ids.map(function () { return 0; });
    var row = 0;
    byLayer.forEach(function (members, L) {
      if (!members) return;
      var bary = Object.create(null);
      members.forEach(function (v) {
        var ps = lay.parents[v].filter(function (u) { return lay.layer[u] < L; });
        bary[v] = ps.length ? ps.reduce(function (s, u) { return s + x[u]; }, 0) / ps.length : v;
      });
      function byBary(a, b) { return bary[a] - bary[b] || a - b; }
      var sorted = members.slice().sort(byBary);
      var priority = sorted.slice().sort(function (a, b) {
        return (labelledIn[b] ? 1 : 0) - (labelledIn[a] ? 1 : 0);
      });
      var prevCount = -1;
      for (var s = 0; s < priority.length; s += perRow) {
        var chunk = priority.slice(s, s + perRow).sort(byBary);
        var count = chunk.length;
        var total = chunk.reduce(function (sum, v) { return sum + 2 * geo[v].halfW; }, 0) + gap * (count - 1);
        // Wrapped rows are offset by half a slot so vessels pass between organs.
        var shift = s > 0 && count % 2 === prevCount % 2 ? avgW / 2 : 0;
        var cursor = -total / 2 + shift;
        chunk.forEach(function (v) {
          x[v] = cursor + geo[v].halfW;
          y[v] = row * rowH;
          cursor += 2 * geo[v].halfW + gap;
        });
        prevCount = count;
        row += 1;
      }
    });

    var positions = Object.create(null);
    var labelWidths = Object.create(null);
    var boxes = [];
    ids.forEach(function (id, i) {
      var g = geo[i];
      positions[id] = { x: x[i], y: y[i] };
      labelWidths[id] = g.labelW;
      boxes.push({ kind: "node", id: id, x1: x[i] - g.halfW, x2: x[i] + g.halfW, y1: y[i] - g.top, y2: y[i] + g.bottom });
      boxes.push({
        kind: "label", id: id,
        x1: x[i] - g.labelW / 2, x2: x[i] + g.labelW / 2,
        y1: y[i] + labelTop, y2: y[i] + labelTop + g.labelH
      });
      boxes.push({ kind: "organ", id: id, x1: x[i] - reach, x2: x[i] + reach, y1: y[i] - reach, y2: y[i] + reach });
    });

    var edgeMargins = Object.create(null);
    labelled.forEach(function (e) {
      var s = index[e.source];
      var t = index[e.target];
      if (s === undefined || t === undefined) return;
      var mx = (x[s] + x[t]) / 2;
      var my = (y[s] + y[t]) / 2;
      var upper = y[s] <= y[t] ? s : t;
      var lower = upper === s ? t : s;
      var ly = y[upper] + bottomMax + band / 2;
      var lx = y[lower] === y[upper]
        ? mx
        : x[upper] + (ly - y[upper]) / (y[lower] - y[upper]) * (x[lower] - x[upper]);
      edgeMargins[e.id] = { dx: lx - mx, dy: ly - my };
      var g = edgeGeo[e.id];
      boxes.push({ kind: "edge-label", id: e.id, x1: lx - g.w / 2, x2: lx + g.w / 2, y1: ly - g.h / 2, y2: ly + g.h / 2 });
    });

    return {
      positions: positions,
      edgeMargins: edgeMargins,
      labelWidths: labelWidths,
      nodeFont: nf,
      edgeFont: ef,
      labelMargin: margin,
      labelOffset: labelTop - r,   // text-margin-y for organ labels (below the node edge)
      boxes: boxes,
      slotW: avgW,
      rowH: rowH,
      perRow: perRow,
      rows: row
    };
  }

  // ---------- fit ----------

  function fit(boxes, viewport, options) {
    var o = merge(options);
    var inset = viewport.topInset || 0;
    var availW = Math.max(40, viewport.width - 2 * o.padding);
    var availH = Math.max(40, viewport.height - inset - 2 * o.padding);
    var used = boxes.filter(function (b) { return b.kind !== "label" && b.kind !== "organ"; });
    if (used.length === 0) {
      return { zoom: 1, pan: { x: viewport.width / 2, y: inset + (viewport.height - inset) / 2 } };
    }
    var bb = used.reduce(function (a, b) {
      return { x1: Math.min(a.x1, b.x1), x2: Math.max(a.x2, b.x2), y1: Math.min(a.y1, b.y1), y2: Math.max(a.y2, b.y2) };
    }, { x1: Infinity, x2: -Infinity, y1: Infinity, y2: -Infinity });
    var bw = Math.max(1, bb.x2 - bb.x1);
    var bh = Math.max(1, bb.y2 - bb.y1);
    var zoom = clamp(Math.min(availW / bw, availH / bh), o.minZoom, o.maxZoom);
    return {
      zoom: zoom,
      pan: {
        x: o.padding + (availW - bw * zoom) / 2 - bb.x1 * zoom,
        y: inset + o.padding + (availH - bh * zoom) / 2 - bb.y1 * zoom
      }
    };
  }

  // ---------- plan: fonts, layout and fit together ----------

  // Raise label sizes until they render at the floor at fit. When a big or deep graph
  // cannot reach the floor, bigger fonts only make the drawing larger and the zoom
  // smaller, so keep whichever try rendered the largest labels without hitting the
  // minimum zoom.
  function plan(input) {
    var o = merge(input.options);
    var z = 1;
    var best = null;
    var bestScore = -Infinity;
    for (var k = 0; k < o.iterations; k += 1) {
      var aim = k === 0 ? 1 : o.overshoot;
      var nf = clamp(aim * o.minNodePx / z, o.baseNodeFont, o.baseNodeFont * o.maxLabelScale);
      var ef = clamp(aim * o.minEdgePx / z, o.baseEdgeFont, o.baseEdgeFont * o.maxLabelScale);
      var result = layout(input, nf, ef, o);
      result.view = fit(result.boxes, input.viewport, o);
      var zoom = result.view.zoom;
      var rendered = Math.min(nf * zoom, o.minNodePx) + Math.min(ef * zoom, o.minEdgePx);
      var score = zoom <= o.minZoom ? -1 / nf : rendered + zoom * 1e-3;
      if (best === null || score > bestScore + 0.05) {
        best = result;
        bestScore = score;
      }
      if (nf * zoom >= o.minNodePx - 0.01 && ef * zoom >= o.minEdgePx - 0.01) break;
      if (Math.abs(zoom - z) < 0.002) break;
      z = zoom;
    }
    return best;
  }

  var api = { DEFAULTS: DEFAULTS, computeLayers: computeLayers, layout: layout, fit: fit, plan: plan };
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.PostMortemLayout = api;
})(typeof window !== "undefined" ? window : this);