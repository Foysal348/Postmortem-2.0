/*
 * PostMortem 2.0 - evidence drawer and force remove (task 12.2 part 2b). Vanilla JS.
 *
 * Opens on "postmortem:organ-open" (graph.js: click an organ, or activate its button
 * in the organ list). Shows the evidence behind one package straight from the GET
 * /api/patients/{id} payload: version, requested spec, status, Unknown reason,
 * conflicts with their source, OSV findings with severity and osv.dev links, and the
 * metadata evidence (source, url, fetched_at). An organ with an Assumed version
 * (R10.2) shows "Assumed: newest version allowed by <specifier>, not pinned" with the
 * PyPI Simple API evidence, and a conflict on an Assumed version says pip may pick
 * another version.
 *
 * Evidence comes first (status, conflicts, OSV records, edges, metadata) and the
 * actions (Force remove, Prepare an operation, Go to the operating theatre) last. For
 * a conflict the lede points to the cure (Set pin here, or Suggest a cure in the
 * theatre); Force remove is a what-if for the blast radius, not a cure.
 *
 * On wide screens the drawer is a non-modal dialog. Below 900 px it covers the page,
 * so it becomes modal (P2-13): aria-modal="true", the rest of the page is inert, and
 * Tab stays inside it. Either way focus moves to its title on open, and Esc or the
 * close button closes it and returns focus to the button that opened it.
 *
 * "Force remove (hypothetical)" calls POST /api/patients/{id}/force-remove and hands
 * the response to window.PostMortem.graph.applySurgery. Nothing changes on the server
 * or in the manifest; "Restore" clears the what-if view, and so does the after-state
 * overlay of a rehearsed surgery ("postmortem:after-shown" from graph.js).
 *
 * Security: every string here is untrusted (upload, PyPI, OSV). Text goes in with
 * textContent / Element.append(string) only. Only https: URLs become links, and
 * links open with rel="noopener noreferrer".
 */
(function () {
  "use strict";

  var V = window.PostMortemVisual;
  var PM = window.PostMortem;
  var VL = PM.visualLanguage;

  var NO_RECORD = "No known OSV records found \u2014 no OSV record does not mean safe";
  var NOT_PROOF = "Known OSV finding \u2014 not proof of exploitability";
  var UNKNOWN_NO_EVIDENCE = "Unknown: no evidence";
  var FORCE_LABEL = "Force remove (hypothetical)";
  var OSV_ID = /^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$/;
  var SEVERITY_RANK = ["CRITICAL", "HIGH", "MODERATE", "LOW"];
  var SEVERITY_SOURCE_TEXT = {
    "database_specific.severity": "from the record's database_specific.severity",
    "cvss": "computed from its CVSS v3 vector",
    "none": "the record gives no usable severity"
  };
  var LEDE = {
    "conflict": "A torn artery runs through this organ. Read the evidence below; to cure it, choose " +
      "Set pin at the end of this drawer, or Suggest a cure in the operating theatre.",
    "vulnerable": "Infected: known OSV records match this exact version. Read them below; a known " +
      "finding is not proof of exploitability.",
    "vulnerable-unknown-severity": "Infected, but the records give no severity, so it is never ranked " +
      "as critical. Read them below before you judge.",
    "unknown": "Fog. The evidence is missing, so this organ cannot be judged healthy or sick. " +
      "The reason is below.",
    "unpinned-ok": "Dashed and dim: your manifest does not pin it, so the slab examined an assumed " +
      "version. No conflict and no known OSV record for that version, which is not healthy and not " +
      "a guarantee: pip may pick another version.",
    "healthy": "Pale and quiet: no conflict and no known OSV record, which is not a guarantee. " +
      "Click \u201c" + FORCE_LABEL + "\u201d to see who leans on it."
  };
  var ASSUMED_NOTE = "Your manifest does not pin this package, so the slab examined the newest release " +
    "on PyPI that satisfies the declared specifier, is not yanked and has a wheel for the target. " +
    "An assumption, not pip's resolution: pip may pick another version.";
  var GLIBC_NOTE = "On newer Linux (glibc 2.28+), pip may pick a newer release with different findings.";

  var openId = null;
  var opener = null;
  var surgery = null;
  var busy = false;
  var forceSeq = 0;          // bumps on every new request and every cancel: stale answers are ignored
  var forceAbort = null;
  var FORCE_TIMEOUT_MS = 60000;

  // Below 900 px the drawer covers the page and becomes modal (P2-13).
  var narrowQuery = window.matchMedia ? window.matchMedia("(max-width: 899.98px)") : null;
  var FOCUSABLE = "a[href], button:not([disabled]), select:not([disabled]), input:not([disabled]), " +
    "textarea:not([disabled]), [tabindex]:not([tabindex=\"-1\"])";
  var modal = false;
  var inerted = [];

  function $(id) { return document.getElementById(id); }
  function quoted(label) { return "\u201c" + label + "\u201d"; }
  function plural(n, one, many) { return n + " " + (n === 1 ? one : many); }

  function el(tag, className, text) {
    var e = document.createElement(tag);
    if (className) e.className = className;
    if (text !== undefined && text !== null) e.textContent = String(text);
    return e;
  }

  // A paragraph from strings and nodes; strings become text nodes, never HTML.
  function line(className) {
    var p = el("p", className);
    for (var i = 1; i < arguments.length; i += 1) {
      var part = arguments[i];
      if (part === null || part === undefined) continue;
      p.append(part instanceof Node ? part : String(part));
    }
    return p;
  }

  function section(title) {
    var s = el("section", "drawer-section");
    s.append(el("h3", null, title));
    return s;
  }

  function httpsLink(url, text) {
    var parsed = null;
    if (typeof url === "string" && url) {
      try { parsed = new URL(url); } catch (err) { parsed = null; }
    }
    if (parsed && parsed.protocol === "https:") {
      var a = el("a", "ev-link", text || parsed.href);
      a.href = parsed.href;
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      return a;
    }
    return el("span", "ev-url", url ? String(url) : "no URL recorded");
  }

  function osvLink(id) {
    if (typeof id === "string" && OSV_ID.test(id)) {
      return httpsLink("https://osv.dev/vulnerability/" + encodeURIComponent(id), id);
    }
    return el("span", "ev-url", String(id));
  }

  // ---------- readable UTC times (task 19.1) ----------
  // "2026-12-03 07:15 UTC" from an ISO 8601 time that carries a zone (R2.12; tech.md:
  // label shown times as UTC). The exact value sent stays in the title, and a valid
  // HTML datetime (UTC, milliseconds) in the datetime attribute. A value without a zone,
  // or one that does not parse, is shown as sent: it is never guessed to be UTC.
  var ISO_TIME = /^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.(\d+))?)?(Z|[+-]\d{2}:?\d{2})$/i;

  function pad2(n) { return (n < 10 ? "0" : "") + n; }

  function utcDate(iso) {
    var m = ISO_TIME.exec(typeof iso === "string" ? iso.trim() : "");
    if (!m) return null;
    var month = Number(m[2]);
    var day = Number(m[3]);
    if (month < 1 || month > 12 || day < 1 || day > 31 || Number(m[4]) > 23 || Number(m[5]) > 59 || Number(m[6] || 0) > 59) {
      return null;
    }
    var offset = 0;
    if (m[8].toUpperCase() !== "Z") {
      var digits = m[8].slice(1).replace(":", "");
      offset = (m[8].charAt(0) === "-" ? -1 : 1) * (Number(digits.slice(0, 2)) * 60 + Number(digits.slice(2)));
    }
    var ms = Date.UTC(Number(m[1]), month - 1, day, Number(m[4]), Number(m[5]), Number(m[6] || 0),
      Number(((m[7] || "") + "000").slice(0, 3))) - offset * 60000;
    return isNaN(ms) ? null : new Date(ms);
  }

  function utcText(date) {
    return date.getUTCFullYear() + "-" + pad2(date.getUTCMonth() + 1) + "-" + pad2(date.getUTCDate()) + " " +
      pad2(date.getUTCHours()) + ":" + pad2(date.getUTCMinutes()) + " UTC";
  }

  function timeNode(iso) {
    var date = utcDate(iso);
    if (!date) return el("span", "ev-time", String(iso));
    var t = el("time", "ev-time", utcText(date));
    t.setAttribute("datetime", date.toISOString());
    t.setAttribute("title", String(iso));
    return t;
  }

  function rows(pairs) {
    var dl = el("dl", "ev");
    pairs.forEach(function (pair) {
      dl.append(el("dt", null, pair[0]));
      var dd = el("dd");
      dd.append(pair[1] instanceof Node ? pair[1] : String(pair[1]));
      dl.append(dd);
    });
    return dl;
  }

  function evidenceRows(ev) {
    if (!ev || typeof ev !== "object") return rows([["Evidence", "none recorded"]]);
    return rows([
      ["Source", ev.source || "unknown"],
      ["URL", ev.url ? httpsLink(ev.url) : "none recorded"],
      ["Fetched at", ev.fetched_at ? timeNode(ev.fetched_at) : "not recorded"]
    ]);
  }

  function findNode(payload, id) {
    var nodes = Array.isArray(payload.nodes) ? payload.nodes : [];
    for (var i = 0; i < nodes.length; i += 1) if (nodes[i] && nodes[i].id === id) return nodes[i];
    return null;
  }

  function specText(spec) { return spec ? spec : "(any version)"; }

  // R10.2: "Assumed: newest version allowed by <specifier>, not pinned".
  function assumedLabel(node) {
    return "Assumed: newest version allowed by " + (node.assumed_spec ? node.assumed_spec : "any version") +
      ", not pinned";
  }

  function versionText(node) {
    if (!node.version) return "unpinned (no exact == pin)";
    return V.nodeAssumed(node) ? node.version + " (assumed, not pinned)" : node.version;
  }

  // ---------- drawer sections ----------

  function requestedText(node, requirements) {
    var req = (requirements || []).filter(function (r) { return r && r.canonical_name === node.id; })[0];
    if (req) {
      var extras = Array.isArray(req.extras) && req.extras.length ? "[" + req.extras.join(",") + "]" : "";
      var text = node.id + extras + (req.specifier || "");
      if (req.marker) text += "; " + req.marker;
      return text + " (listed in your manifest)";
    }
    if (node.is_root) return node.id + (node.requested_spec || "") + " (listed in your manifest)";
    return "Not in your manifest. Another package declares it" +
      (node.requested_spec ? " as " + node.id + " " + node.requested_spec : "") + ".";
  }

  function statusLine(node, vulns) {
    var kind = V.nodeKind(node, vulns);
    var marker = V.nodeMarker(node, vulns);
    var text = VL.nodes[kind].glyph + " " + (kind === "unknown" ? UNKNOWN_NO_EVIDENCE : VL.nodes[kind].label);
    if (marker !== null) text += " \u00b7 " + VL.markers[marker].label;
    if (V.nodeAssumed(node) && kind !== "unpinned-ok") text += " \u00b7 " + VL.markers.assumed.label;
    if (V.nodeNoWheel(node)) text += " \u00b7 " + V.noWheelMarker(VL).glyph + " " + V.noWheelMarker(VL).label;
    return text;
  }

  // R2.13: the pinned version has files on PyPI but no wheel for the target.
  function noWheelSection(node) {
    var marker = V.noWheelMarker(VL);
    var s = section(marker.label);
    s.append(line("ev-warn", marker.label + ": pip cannot install " + node.id +
      (node.version ? " " + node.version : "") + " there."));
    s.append(line("ev-note", "Read from the file names PyPI lists for this release: none is a wheel " +
      "tagged for the target (or pure Python) whose Requires-Python allows 3.12, and no setup.py is " +
      "ever run here. The status above is unchanged. Set pin to a release with a wheel for the target, " +
      "or try Suggest a cure in the theatre."));
    s.append(line("ev-note", "Where the file list came from:"));
    s.append(evidenceRows(node.target_wheel_evidence));
    return s;
  }

  function assumedSection(node) {
    var s = section("Assumed version");
    s.append(line("ev-assumed", assumedLabel(node) + "."));
    s.append(line("ev-note", ASSUMED_NOTE));
    s.append(line("ev-note", GLIBC_NOTE));
    s.append(line("ev-note", "Where the release list came from:"));
    s.append(evidenceRows(node.version_evidence));
    return s;
  }

  function chartSection(node, vulns, requirements) {
    var s = section("The chart");
    var meta = node.metadata || {};
    s.append(rows([
      ["Version", versionText(node)],
      ["Requested", requestedText(node, requirements)],
      ["Status", statusLine(node, vulns)],
      ["Metadata", meta.status === "recovered" ? "recovered" :
        "not recovered" + (meta.reason ? ": " + meta.reason : "")]
    ]));
    return s;
  }

  function fogSection(node) {
    var s = section("Fog report");
    s.append(line("ev-warn", UNKNOWN_NO_EVIDENCE + "."));
    s.append(line(null, "Reason: ", node.unknown_reason || "no reason was recorded."));
    s.append(line("ev-note", "An Unknown organ is never counted as healthy. Its own requirements " +
      "may be missing from the graph."));
    return s;
  }

  // R4.3: which side of the conflict is at an assumed version, in words. Records from
  // before assumed_side existed carry only assumed=true, which meant the required side.
  function assumedSide(c) {
    if (c.assumed_side === "required" || c.assumed_side === "requirer" || c.assumed_side === "both") {
      return c.assumed_side;
    }
    return c.assumed === true ? "required" : null;
  }

  function conflictLines(c) {
    var side = assumedSide(c);
    var out = [];
    if (side === "required" || side === "both") {
      out.push([null, "The assumed version of " + c.required + " is " + c.pinned_version +
        " (not pinned), which that specifier excludes."]);
    } else {
      out.push([null, "The manifest pins " + c.required + " " + c.pinned_version +
        ", which that specifier excludes."]);
    }
    if (side === "requirer" || side === "both") {
      out.push(["ev-assumed", "The requirer is at an assumed version (" + c.requirer +
        (c.requirer_version ? " " + c.requirer_version : "") + ", not pinned): pip may pick an older " +
        c.requirer + " that accepts " + c.required + " " + c.pinned_version + ", so this conflict may not " +
        "exist for pip."]);
    }
    if (side === "required" || side === "both") {
      out.push(["ev-assumed", "This conflict is on an assumed version: pip may pick another " +
        "version of " + c.required + "."]);
    }
    return out;
  }

  function conflictSection(conflicts, id) {
    var s = section("Torn arteries");
    conflicts.forEach(function (c) {
      var card = el("div", "ev-card");
      card.append(line("ev-strong", c.requirer + " requires " + c.required + " " + specText(c.specifier)));
      conflictLines(c).forEach(function (l) { card.append(line(l[0], l[1])); });
      card.append(evidenceRows(c.evidence));
      s.append(card);
    });
    s.append(line("ev-note", id === conflicts[0].required
      ? "Next: Set pin below to a version inside the range, or raise the requirer, then Operate in the theatre."
      : "Next: Set pin below to a release of this package that accepts the pin, or move the pin it " +
        "disagrees with, then Operate in the theatre."));
    return s;
  }

  function rankOf(label) {
    var i = SEVERITY_RANK.indexOf(label);
    return i === -1 ? SEVERITY_RANK.length : i;
  }

  function badge(label) {
    var known = SEVERITY_RANK.indexOf(label) !== -1;
    return el("span", "badge badge-" + (known ? label.toLowerCase() : "unknown"), label || "severity unknown");
  }

  function osvSection(node, vulns) {
    var s = section("OSV records");
    var entry = V.own(vulns, node.id);
    if (!entry || entry.is_unknown) {
      var reason = (entry && entry.unknown_reason) || (node.osv && node.osv.reason) || "no reason recorded";
      s.append(line("ev-warn", "OSV could not be checked for this organ: " + reason + "."));
      s.append(line(null, UNKNOWN_NO_EVIDENCE + " about known vulnerabilities. This is not the same as " +
        "having no record."));
      return s;
    }
    var findings = Array.isArray(entry.findings) ? entry.findings.slice() : [];
    if (findings.length === 0) {
      s.append(line("ev-calm", NO_RECORD + "."));
      if (entry.evidence) s.append(evidenceRows(entry.evidence));
      return s;
    }
    s.append(line(null, plural(Number(entry.raw_count || 0), "OSV record matches", "OSV records match") +
      " this exact version; " + plural(Number(entry.dedup_count || findings.length), "finding", "findings") +
      " after merging aliases (one vulnerability can appear as GHSA, PYSEC and CVE ids)."));
    s.append(line("ev-note", NOT_PROOF + "."));

    findings.sort(function (a, b) { return rankOf(a.severity_label) - rankOf(b.severity_label); });
    var list = el("ol", "findings");
    findings.forEach(function (f) {
      var li = el("li", "finding");
      li.append(line("finding-head", badge(f.severity_label), " ",
        SEVERITY_SOURCE_TEXT[f.severity_source] || "source not recorded"));
      var ids = line("finding-ids", "Ids: ");
      (Array.isArray(f.ids) ? f.ids : []).forEach(function (id, i) {
        if (i > 0) ids.append(", ");
        ids.append(osvLink(id));
      });
      li.append(ids);
      (Array.isArray(f.advisories) ? f.advisories : []).forEach(function (a) {
        var ev = a.evidence || {};
        li.append(line("finding-record", "Record ", osvLink(a.id),
          a.modified_at ? ", modified " : null, a.modified_at ? timeNode(a.modified_at) : null,
          ". Fetched from ", httpsLink(ev.url, "the OSV API"),
          ev.fetched_at ? " at " : null, ev.fetched_at ? timeNode(ev.fetched_at) : null, "."));
      });
      list.append(li);
    });
    s.append(list);
    return s;
  }

  function edgeSection(title, edges, describe, empty) {
    var s = section(title);
    if (edges.length === 0) {
      s.append(line("ev-note", empty));
      return s;
    }
    var list = el("ul", "ev-edges");
    edges.forEach(function (e) {
      var li = el("li", null, describe(e) + (e.marker ? " (only when " + e.marker + ")" : ""));
      if (e.conflict === true) li.className = "ev-torn";
      list.append(li);
    });
    s.append(list);
    return s;
  }

  function evidenceSection(node) {
    var s = section("Metadata evidence");
    s.append(line("ev-note", "Where this organ's requirements came from."));
    s.append(evidenceRows(node.evidence));
    return s;
  }

  // ---------- modal on narrow screens ----------

  function isNarrow() { return Boolean(narrowQuery && narrowQuery.matches); }

  // Modal: aria-modal="true" and every other child of <body> inert (the live region
  // stays live so announcements still reach screen readers). Non-modal undoes it.
  function setModal(on) {
    var drawer = $("drawer");
    modal = on;
    drawer.setAttribute("aria-modal", on ? "true" : "false");
    inerted.forEach(function (n) { n.removeAttribute("inert"); });
    inerted = [];
    if (!on || !document.body || !document.body.children) return;
    Array.prototype.forEach.call(document.body.children, function (n) {
      if (n === drawer || n.id === "announcer" || n.getAttribute("inert") !== null) return;
      n.setAttribute("inert", "");
      inerted.push(n);
    });
  }

  function focusables() {
    var drawer = $("drawer");
    if (!drawer.querySelectorAll) return [];
    return Array.prototype.filter.call(drawer.querySelectorAll(FOCUSABLE), function (n) {
      return !n.hidden && !n.disabled && (!n.getClientRects || n.getClientRects().length > 0);
    });
  }

  // Tab and Shift+Tab wrap inside the drawer (for browsers without inert, too).
  function trapTab(e) {
    var list = focusables();
    var drawer = $("drawer");
    var active = document.activeElement;
    var inside = Boolean(active && drawer.contains(active));
    if (!list.length) { e.preventDefault(); $("drawer-title").focus(); return; }
    var first = list[0];
    var last = list[list.length - 1];
    if (e.shiftKey && (!inside || active === first || active === $("drawer-title"))) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && (!inside || active === last)) {
      e.preventDefault();
      first.focus();
    }
  }

  // ---------- open / close ----------

  function render(node, cur, section) {
    var payload = cur.payload;
    var vulns = payload.vulnerabilities || {};
    var kind = V.nodeKind(node, vulns);
    var edges = Array.isArray(payload.edges) ? payload.edges : [];
    var conflicts = (Array.isArray(payload.conflicts) ? payload.conflicts : []).filter(function (c) {
      return c && (c.requirer === node.id || c.required === node.id);
    });

    $("drawer").setAttribute("data-kind", kind);
    $("drawer-title").textContent = node.id + (node.version ? " " + node.version : "") +
      (V.nodeAssumed(node) ? " (assumed)" : "");
    $("drawer-status").textContent = statusLine(node, vulns);
    $("drawer-lede").textContent = LEDE[kind];

    var body = $("drawer-body");
    body.replaceChildren();
    // Opened from a torn artery: the conflict comes first.
    var conflictFirst = section === "conflict" && conflicts.length > 0;
    if (conflictFirst) body.append(conflictSection(conflicts, node.id));
    body.append(chartSection(node, vulns, cur.requirements));
    if (V.nodeNoWheel(node)) body.append(noWheelSection(node));
    if (V.nodeAssumed(node)) body.append(assumedSection(node));
    if (kind === "unknown") body.append(fogSection(node));
    if (conflicts.length && !conflictFirst) body.append(conflictSection(conflicts, node.id));
    body.append(osvSection(node, vulns));
    body.append(edgeSection("Declared by",
      edges.filter(function (e) { return e && e.target === node.id; }),
      function (e) { return e.source + " needs " + node.id + " " + specText(e.specifier); },
      "No package in this graph declares it. It is listed in your manifest directly."));
    body.append(edgeSection("Declares",
      edges.filter(function (e) { return e && e.source === node.id; }),
      function (e) { return "needs " + e.target + " " + specText(e.specifier); },
      kind === "unknown"
        ? "Nothing is known: its metadata could not be recovered."
        : "No requirements apply to " + (payload.target_environment_label || "the target environment") + "."));
    body.append(evidenceSection(node));
  }

  function resetForceButton() {
    busy = false;
    $("force-remove").disabled = false;
    $("force-remove").textContent = FORCE_LABEL;
    $("force-remove-error").hidden = true;
  }

  // Forget any force remove still in flight; its answer will be ignored.
  function cancelForce() {
    forceSeq += 1;
    if (forceAbort) forceAbort.abort();
    forceAbort = null;
    busy = false;
  }

  function openDrawer(id, from, section) {
    var cur = PM.current;
    if (!cur) return;
    var node = findNode(cur.payload, id);
    if (!node) return;
    openId = id;
    opener = from || opener;
    cancelForce();
    render(node, cur, section);
    resetForceButton();
    $("drawer").hidden = false;
    $("drawer").scrollTop = 0;
    setModal(isNarrow());
    $("drawer-title").focus();
  }

  function closeDrawer(returnFocus) {
    var drawer = $("drawer");
    if (drawer.hidden) return;
    drawer.hidden = true;
    setModal(false);   // before focus moves back: an inert opener cannot take focus
    var target = opener;
    opener = null;
    openId = null;
    if (returnFocus !== false && target && target.isConnected) target.focus();
  }

  // ---------- force remove ----------

  function failForce(text) {
    busy = false;
    $("force-remove").disabled = false;
    $("force-remove").textContent = FORCE_LABEL;
    $("force-remove-error").hidden = false;
    $("force-remove-error").textContent = text;
  }

  async function forceRemove() {
    var cur = PM.current;
    if (busy || !openId || !cur) return;
    var target = openId;
    var patientId = cur.patientId;
    var mine = ++forceSeq;
    var ctrl = new AbortController();
    forceAbort = ctrl;
    var timer = setTimeout(function () { ctrl.abort(); }, FORCE_TIMEOUT_MS);
    function stale() {
      return mine !== forceSeq || !PM.current || PM.current.patientId !== patientId;
    }
    busy = true;
    $("force-remove").disabled = true;
    $("force-remove").textContent = "Sharpening the scalpel\u2026";
    $("force-remove-error").hidden = true;

    var res;
    var body = null;
    try {
      res = await fetch("/api/patients/" + encodeURIComponent(cur.patientId) + "/force-remove", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({ package: target }),
        signal: ctrl.signal
      });
      try { body = await res.json(); } catch (err) { body = null; }
    } catch (err) {
      clearTimeout(timer);
      if (stale()) return;
      failForce(err && err.name === "AbortError"
        ? "The scalpel froze: no answer within 60 seconds. Click " + quoted(FORCE_LABEL) + " to try again."
        : "The scalpel slipped: the server did not answer. Check that it is running, then click " +
          quoted(FORCE_LABEL) + " again.");
      return;
    }
    clearTimeout(timer);
    // A newer request, another organ, or another patient: this answer is stale.
    if (stale()) return;
    forceAbort = null;
    if (res.status === 404) {
      failForce("The server no longer knows this patient (it may have restarted). Click " +
        quoted("Bring a different patient") + " and summon it again.");
      return;
    }
    if (!res.ok || !body || typeof body.package !== "string") {
      failForce("The server answered with HTTP " + res.status + " instead of a surgery plan. Click " +
        quoted(FORCE_LABEL) + " to try again.");
      return;
    }
    resetForceButton();
    applySurgery(body);
  }

  function names(list) { return list.length ? list.join(", ") : ""; }

  function applySurgery(result) {
    surgery = result;

    var p = result.package;
    var impacted = Array.isArray(result.impacted) ? result.impacted : [];
    var orphaned = Array.isArray(result.orphaned) ? result.orphaned : [];
    var retained = Array.isArray(result.retained_shared) ? result.retained_shared : [];
    var unknown = Array.isArray(result.unknown_involved) ? result.unknown_involved : [];

    $("surgery-text").textContent = impacted.length === 0
      ? p + " is cut out on paper. No package in this graph declares it, so no dependent bleeds."
      : p + " is cut out on paper. " + (impacted.length === 1 ? "1 dependent declares" : impacted.length +
        " dependents declare") + " it and would bleed:";
    var list = $("surgery-impacted");
    list.replaceChildren();
    impacted.forEach(function (d) {
      list.append(el("li", null, d.package + " needs " + p + " " + specText(d.specifier)));
    });

    var extra = [];
    if (orphaned.length) extra.push("Orphaned (no other listed package reaches them): " + names(orphaned) + ".");
    if (retained.length) extra.push("Still held by other packages: " + names(retained) + ".");
    $("surgery-extra").textContent = extra.join(" ");
    $("surgery-extra").hidden = extra.length === 0;

    var incomplete = $("surgery-incomplete");
    incomplete.hidden = result.incomplete !== true;
    incomplete.textContent = result.incomplete === true
      ? "Impact incomplete \u2014 unknown fog in: " + (names(unknown) || "unlisted organs") +
        ". Their own requirements are not known, so the real impact may be larger."
      : "";

    $("surgery-next").textContent = "Click " + quoted("Restore") + " to stitch " + p +
      " back in, or open another organ to examine it.";
    $("surgery-banner").hidden = false;
    // The banner is an overlay on the graph: show it first so the graph fits below it.
    PM.graph.applySurgery(result);

    closeDrawer(false);
    $("surgery-title").focus();
    PM.announce("Hypothetical removal of " + p + ": " + plural(impacted.length, "dependent", "dependents") +
      " would bleed" + (result.incomplete === true ? ", impact incomplete" : "") +
      ". Not a resolver run. Click Restore to undo.");
  }

  function restore(quiet) {
    if (!surgery) return;
    var p = surgery.package;
    surgery = null;
    $("surgery-banner").hidden = true;
    PM.graph.clearSurgery();
    if (quiet === true) return;
    PM.announce(p + " is stitched back in. The patient is as it was; nothing changed on the server.");
    PM.graph.focusOrgan(p);
  }

  // ---------- wiring ----------

  $("drawer-close").addEventListener("click", function () { closeDrawer(); });
  $("force-remove").addEventListener("click", forceRemove);
  $("surgery-restore").addEventListener("click", function () { restore(); });
  // The cure lives in the theatre: close the drawer, then take the user there.
  $("drawer-go-theatre").addEventListener("click", function () {
    closeDrawer(false);
    if (PM.goToTheatre) PM.goToTheatre();
  });

  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && !$("drawer").hidden) {
      e.preventDefault();
      closeDrawer();
    } else if (e.key === "Tab" && modal && !$("drawer").hidden) {
      trapTab(e);
    }
  });
  // Without inert support, focus that lands behind a modal drawer is pulled back in.
  document.addEventListener("focusin", function (e) {
    if (modal && !$("drawer").hidden && e.target && !$("drawer").contains(e.target)) $("drawer-title").focus();
  });
  // Rotating a phone or resizing across 900 px switches the mode of an open drawer.
  if (narrowQuery && narrowQuery.addEventListener) {
    narrowQuery.addEventListener("change", function () { if (!$("drawer").hidden) setModal(isNarrow()); });
  }

  document.addEventListener("postmortem:organ-open", function (evt) {
    var d = evt.detail || {};
    if (typeof d.id === "string") openDrawer(d.id, d.opener || null, d.section || null);
  });

  // A new or cleared patient never starts in the what-if view.
  function forget() {
    cancelForce();
    restore(true);
    surgery = null;
    $("surgery-banner").hidden = true;
    closeDrawer(false);
  }
  document.addEventListener("postmortem:patient-loaded", forget);
  document.addEventListener("postmortem:patient-cleared", forget);
  // The after-state overlay of a rehearsed surgery (graph.js, R7.7) replaces any
  // what-if view: the two banners and their marks are never shown together.
  document.addEventListener("postmortem:after-shown", function () { restore(true); });
})();