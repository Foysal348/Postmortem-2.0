/*
 * PostMortem 2.0 - autopsy table shell (task 12.2 part 1). Vanilla JS, no build step.
 *
 * Security: every string from the API, PyPI, OSV or an uploaded file is untrusted.
 * This file writes text only with textContent and builds elements with
 * createElement; it never parses strings as HTML.
 *
 * The visual language comes from app/visual.py, embedded in the page as JSON
 * (#visual-language). The rules (node kind, heart monitor state) come from
 * static/js/visual.js, which mirrors visual.py; class names are always read from
 * that table, never typed here.
 *
 * Hook for part 2 (graph + drawer): when a patient's graph payload has loaded, this
 * file sets window.PostMortem.current and dispatches on document:
 *   "postmortem:patient-loaded"  detail = {patientId, patientName, payload,
 *                                          requirements, errors}
 * and "postmortem:patient-cleared" when the user goes back to the cold slab.
 * window.PostMortem.announce(text) speaks through the page's aria-live region.
 * window.PostMortem.goToTheatre() scrolls to the operating theatre and focuses its
 * title (the call to action under the graph and the drawer both use it).
 * The POST /api/patients response (requirements, errors) is also kept in
 * sessionStorage under "postmortem:patient:<id>".
 */
(function () {
  "use strict";

  var MAX_BYTES = 64 * 1024;
  var GRAPH_TIMEOUT_MS = 150000;
  var DEMO_NAME = "Demo patient \u00b7 legacy_flask_requests.txt";
  var STATUS_ORDER = ["conflict", "vulnerable", "unknown", "unpinned-ok", "healthy"];
  var ZERO_CHIPS = ["conflict", "unknown"];   // statuses whose chip still shows at 0
  var LOADING_LINES = [
    "Exhuming metadata from PyPI\u2026",
    "Reading wheel METADATA by candlelight\u2026",
    "Asking OSV which wounds are already on record\u2026",
    "Tracing arteries for torn constraints\u2026",
    "Checking every organ against the target named at the top\u2026"
  ];

  var VL = JSON.parse(document.getElementById("visual-language").textContent);

  var motionQuery = window.matchMedia ? window.matchMedia("(prefers-reduced-motion: reduce)") : null;
  function reducedMotion() { return Boolean(motionQuery && motionQuery.matches); }
  function syncMotionClass() { document.documentElement.classList.toggle("reduce-motion", reducedMotion()); }
  syncMotionClass();
  if (motionQuery && motionQuery.addEventListener) motionQuery.addEventListener("change", syncMotionClass);

  var state = { patientId: null, patientName: null, requirements: [], errors: [], payload: null };

  function $(id) { return document.getElementById(id); }
  function setText(node, text) { node.textContent = text == null ? "" : String(text); }
  function plural(n, one, many) { return n + " " + (n === 1 ? one : many); }
  function quoted(label) { return "\u201c" + label + "\u201d"; }

  // ---------- rules from app/visual.py (mirrored in static/js/visual.js) ----------

  var V = window.PostMortemVisual;
  var hasFindings = V.hasFindings;
  var ecgStateFor = V.ecgState;

  // ---------- heart monitor ----------

  var BASELINE = 30;
  var BEAT = [[0, 0], [0.10, 0], [0.16, -0.10], [0.22, 0], [0.32, 0], [0.35, 0.15], [0.39, -1],
              [0.43, 0.32], [0.47, 0], [0.60, 0], [0.68, -0.18], [0.76, 0], [1, 0]];

  function beats(widths, amp) {
    var pts = [];
    var x = 0;
    widths.forEach(function (w) {
      BEAT.forEach(function (p) { pts.push([x + p[0] * w, BASELINE + p[1] * amp]); });
      x += w;
    });
    return pts;
  }

  function seeded(seed) {
    var s = seed;
    return function () { s = (s * 1103515245 + 12345) % 2147483648; return s / 2147483648; };
  }

  // One 400-unit segment per state; drawn twice so the scroll loops seamlessly.
  function segment(stateKey) {
    if (stateKey === "steady" || stateKey === "survives") return beats([100, 100, 100, 100], 22);
    if (stateKey === "infected") return beats([58, 66, 54, 72, 60, 90], 19);
    if (stateKey === "weak") return beats([400 / 3, 400 / 3, 400 / 3], 7);
    if (stateKey === "arrhythmia") {
      var rnd = seeded(7);
      var spikes = { 72: -26, 80: 11, 176: -7, 296: -19, 304: 14, 344: -5 };
      var pts = [];
      for (var x = 0; x <= 400; x += 8) {
        var y = BASELINE + (rnd() - 0.5) * 3;
        if (spikes[x] !== undefined) y = BASELINE + spikes[x];
        pts.push([x, y]);
      }
      pts[0][1] = BASELINE;
      pts[pts.length - 1][1] = BASELINE;
      return pts;
    }
    return [[0, BASELINE], [400, BASELINE]];
  }

  function ecgPath(stateKey) {
    var seg = segment(stateKey);
    var all = seg.concat(seg.map(function (p) { return [p[0] + 400, p[1]]; }));
    return "M" + all.map(function (p) { return p[0].toFixed(1) + " " + p[1].toFixed(1); }).join(" L");
  }

  function ecgDetail(stateKey, payload) {
    if (!payload) return "";
    var nodes = Array.isArray(payload.nodes) ? payload.nodes : [];
    if (stateKey === "arrhythmia") {
      var c = Array.isArray(payload.conflicts) ? payload.conflicts.length : 0;
      return plural(c, "torn artery", "torn arteries");
    }
    if (stateKey === "infected") {
      return plural(nodes.filter(hasFindings).length, "organ", "organs") + " with known OSV findings";
    }
    if (stateKey === "weak") {
      // Unpinned-ok organs weaken the signal like Unknown ones, but they are not fog.
      var assumed = nodes.filter(function (n) { return n.status === "unpinned-ok"; }).length;
      var fog = nodes.filter(function (n) { return n.status !== "healthy" && n.status !== "unpinned-ok"; }).length;
      var parts = [];
      if (fog > 0 || assumed === 0) parts.push(plural(fog, "organ", "organs") + " in the fog");
      if (assumed > 0) parts.push(plural(assumed, "organ", "organs") + " on an assumed version, not pinned");
      return parts.join(", ");
    }
    if (stateKey === "steady") return plural(nodes.length, "organ", "organs") + ", not a guarantee";
    return "";
  }

  function setEcg(stateKey, payload) {
    var monitor = $("monitor");
    Object.keys(VL.ecg).forEach(function (key) {
      VL.ecg[key].classes.forEach(function (c) { monitor.classList.remove(c); });
    });
    VL.ecg[stateKey].classes.forEach(function (c) { monitor.classList.add(c); });
    $("ecg-trace").setAttribute("d", ecgPath(stateKey));
    var detail = typeof payload === "string" ? payload : ecgDetail(stateKey, payload);
    setText($("ecg-label"), detail ? VL.ecg[stateKey].label + " \u2014 " + detail : VL.ecg[stateKey].label);
  }

  // ---------- top bar ----------

  // A zero chip is shown only where zero answers a question the user asks first
  // (P2-01): "0 Conflict" (no torn artery in the declared graph) and "0 Unknown"
  // (every organ has evidence). "0 Vulnerable", "0 Healthy" and "0 Unpinned, assumed
  // OK" are hidden: they are noise, and "0 Vulnerable" could read as a clean bill.
  // Organs with known OSV findings whose status is not "vulnerable" (a conflict or an
  // Unknown organ that is also infected), counted per status in chip order, so the
  // chips and the sentences under the graph use one definition (task 19.1).
  function alsoInfected(payload) {
    var nodes = payload && Array.isArray(payload.nodes) ? payload.nodes : [];
    var by = {};
    nodes.forEach(function (n) {
      if (n && hasFindings(n) && n.status !== "vulnerable") by[n.status] = (by[n.status] || 0) + 1;
    });
    return STATUS_ORDER.filter(function (s) { return by[s]; }).map(function (s) {
      return { status: s, count: by[s], label: VL.nodes[s].label };
    });
  }

  // "7 organs with known OSV findings (5 Vulnerable; also infected: 2 Conflict)": the
  // breakdown appears only when the total differs from the Vulnerable chip.
  function findingsBreakdown(payload, infected) {
    var also = alsoInfected(payload);
    if (!also.length) return "";
    var vulnerable = infected - also.reduce(function (sum, a) { return sum + a.count; }, 0);
    return " (" + (vulnerable ? vulnerable + " " + VL.nodes.vulnerable.label + "; " : "") + "also infected: " +
      also.map(function (a) { return a.count + " " + a.label; }).join(", ") + ")";
  }

  // The Conflict chip counts organs whose status is Conflict; the monitor counts torn
  // arteries (conflict records between two organs). The hint says why they differ.
  function conflictHint(n, payload) {
    var m = payload && Array.isArray(payload.conflicts) ? payload.conflicts.length : 0;
    if (n === 0 && m === 0) return null;
    return plural(n, "organ", "organs") + " in conflict, " + plural(m, "torn artery", "torn arteries") +
      ": each torn artery joins two organs (the one that requires and the one required), and one organ " +
      "can be in several, so the two counts can differ.";
  }

  function chipTitle(status, n, payload) {
    if (status === "conflict") return conflictHint(n, payload);
    if (status !== "vulnerable") return null;
    var also = alsoInfected(payload);
    var text = plural(n, "organ", "organs") + " whose status is " + VL.nodes.vulnerable.label + ".";
    also.forEach(function (a) {
      text += " " + plural(a.count, a.label + " organ also has", a.label + " organs also have") +
        " known OSV findings and " + (a.count === 1 ? "is" : "are") + " counted under " + a.label + ".";
    });
    return text;
  }

  function renderChips(payload) {
    var list = $("status-chips");
    list.replaceChildren();
    if (!payload) return;
    var counts = (payload.summary && payload.summary.status_counts) || {};
    STATUS_ORDER.forEach(function (status) {
      var entry = VL.nodes[status];
      var n = Number(counts[status] || 0);
      if (n === 0 && ZERO_CHIPS.indexOf(status) === -1) return;
      var li = document.createElement("li");
      li.className = "chip chip-" + status;
      var title = chipTitle(status, n, payload);
      if (title) li.setAttribute("title", title);
      var glyph = document.createElement("span");
      glyph.className = "chip-glyph";
      glyph.setAttribute("aria-hidden", "true");
      glyph.textContent = entry.glyph;
      var num = document.createElement("strong");
      num.textContent = String(n);
      var word = document.createElement("span");
      word.textContent = entry.label;
      li.append(glyph, num, word);
      if (status === "conflict" && title) {
        // The tooltip is not read by every screen reader; the same sentence, hidden.
        var hint = document.createElement("span");
        hint.className = "visually-hidden";
        hint.textContent = " (" + title + ")";
        li.append(hint);
      }
      list.append(li);
    });
    syncAsUploaded();
  }

  // While the after-surgery overlay is on (#after-banner shown by graph.js), the chips
  // still count the patient as uploaded: say so beside them and in the list's name.
  // Every path that shows or hides the overlay toggles the banner's hidden attribute.
  function syncAsUploaded() {
    var banner = $("after-banner");
    var on = Boolean(state.payload) && Boolean(banner) && !banner.hidden;
    $("chips-as-uploaded").hidden = !on;
    $("status-chips").setAttribute("aria-label", on ? "Organs by status, as uploaded" : "Organs by status");
  }

  // ---------- legend ----------

  // The legend starts folded on every screen (task 19.1, review round 3): its one-line
  // key names the colour code, so the cold slab keeps one call to action and the graph
  // gets the width (P1-07). Only the user opens or closes it; the page never does.
  function syncLegendClass() {
    document.body.classList.toggle("legend-collapsed", !$("legend-details").open);
  }

  // ---------- the next step after a load (P1-05) ----------

  // Scrolls to the operating theatre and focuses its title; no smooth scroll under
  // reduced motion.
  function goToTheatre() {
    var target = $("theatre-title");
    if (target.scrollIntoView) target.scrollIntoView({ behavior: reducedMotion() ? "auto" : "smooth", block: "start" });
    target.focus({ preventScroll: true });
  }

  // A call to action from the payload: a button to the theatre only when there is a
  // torn artery or a known OSV finding; otherwise a calm line that is not a clean bill.
  function renderNextStep(payload) {
    var box = $("journey-next");
    if (!payload) { box.hidden = true; return; }
    var conflicts = Array.isArray(payload.conflicts) ? payload.conflicts : [];
    var nodes = Array.isArray(payload.nodes) ? payload.nodes : [];
    var infected = nodes.filter(hasFindings).length;
    var fog = Number((payload.summary && payload.summary.unknown_count) || 0);
    var text;
    if (conflicts.length) {
      var c = conflicts[0] || {};
      text = plural(conflicts.length, "torn artery", "torn arteries") +
        (conflicts.length === 1 ? " (" + c.requirer + " \u2192 " + c.required + ")" : "") +
        (infected ? " and " + plural(infected, "organ", "organs") + " with known OSV findings" +
          findingsBreakdown(payload, infected) : "") +
        ". Next: open a torn artery\u2019s organ to read the evidence, then plan a cure in the operating theatre below.";
    } else if (infected) {
      text = plural(infected, "organ has", "organs have") + " known OSV findings" +
        findingsBreakdown(payload, infected) + ". Next: open an infected organ " +
        "to read its records, then rehearse an upgrade in the operating theatre below.";
    } else {
      text = "No torn artery and no known OSV finding in the declared graph" +
        (fog ? "; " + plural(fog, "organ is", "organs are") + " in the fog and cannot be judged" : "") +
        ". That is not a guarantee. The operating theatre below can still rehearse a change.";
    }
    setText($("journey-next-text"), text);
    $("go-theatre").hidden = !(conflicts.length || infected);
    box.hidden = false;
  }

  // ---------- screens and messages ----------

  function show(screen, moveFocus) {
    ["landing", "loading", "patient"].forEach(function (id) { $(id).hidden = id !== screen; });
    $("slab").classList.toggle("is-loading", screen === "loading");
    document.body.classList.toggle("no-patient", screen !== "patient");
    if (moveFocus !== false) {
      var heading = $(screen + "-title");
      if (heading) heading.focus({ preventScroll: true });
    }
  }

  function announce(text) {
    var region = $("announcer");
    region.textContent = "";
    window.setTimeout(function () { region.textContent = text; }, 80);
  }

  function errorLine(e) {
    if (!e || typeof e !== "object") return String(e);
    var msg = e.message || e.reason || "unreadable line";
    return e.line_number === null || e.line_number === undefined ? msg : "Line " + e.line_number + ": " + msg;
  }

  function fillList(list, errors) {
    list.replaceChildren();
    errors.forEach(function (e) {
      var li = document.createElement("li");
      li.textContent = errorLine(e);
      list.append(li);
    });
  }

  function showLandingMessage(text, errors, next) {
    $("landing-message").hidden = false;
    setText($("landing-message-text"), text);
    fillList($("landing-error-list"), errors || []);
    setText($("landing-message-next"), next);
    // role="alert" on the message announces it; no second copy in the live region.
  }

  function hideLandingMessage() { $("landing-message").hidden = true; }

  function setBusy(busy) {
    $("summon").disabled = busy;
    $("choose-file").disabled = busy;
    $("landing").setAttribute("aria-busy", busy ? "true" : "false");
    setText($("summon"), busy ? "Summoning\u2026" : "Summon the demo patient");
  }

  var AGAIN = "drop the file again, or click " + quoted("Summon the demo patient") + ".";

  async function readJson(res) {
    try { return await res.json(); } catch (err) { return null; }
  }

  function remember() {
    try {
      window.sessionStorage.setItem("postmortem:patient:" + state.patientId, JSON.stringify({
        name: state.patientName, requirements: state.requirements, errors: state.errors
      }));
    } catch (err) { /* storage full or disabled: the in-memory copy is enough */ }
  }

  // ---------- creating a patient ----------

  async function startPatient(request, name) {
    hideLandingMessage();
    setBusy(true);
    var res;
    try {
      res = await request();
    } catch (err) {
      setBusy(false);
      showLandingMessage("The s\u00e9ance was interrupted: the server did not answer.",
        [], "Check that the server is running, then " + AGAIN);
      return;
    }
    var body = await readJson(res);
    setBusy(false);
    if (!res.ok || !body || typeof body.patient_id !== "string") {
      showRejection(res.status, body);
      return;
    }
    state.patientId = body.patient_id;
    state.patientName = name;
    state.requirements = Array.isArray(body.requirements) ? body.requirements : [];
    state.errors = Array.isArray(body.errors) ? body.errors : [];
    remember();
    setText($("patient-name"), name);
    loadPatient();
  }

  function showRejection(status, body) {
    var errors = body && Array.isArray(body.errors) ? body.errors : [];
    var text;
    if (status === 429) {
      // Rate limit (R11.3): the server's own sentence says how long to wait.
      text = body && typeof body.detail === "string" ? body.detail
        : "Too many patients from your address in the last minute. Wait a minute, then try again.";
      showLandingMessage(text, [], "Wait, then " + AGAIN);
      return;
    }
    if (status === 413) text = "That patient is too heavy for the slab: the server refuses files over 64 KB.";
    else if (status === 400) text = "The ghosts refused this manifest as a whole.";
    else if (status === 422) text = "No line in this manifest could be examined.";
    else text = "The server answered with HTTP " + status + " instead of a patient.";
    var next = errors.length
      ? "Fix the lines listed above, then " + AGAIN
      : "Choose a different requirements.txt, or click " + quoted("Summon the demo patient") + ".";
    showLandingMessage(text, errors, next);
  }

  function handleFile(file) {
    if (file.size > MAX_BYTES) {
      showLandingMessage("That patient is too heavy for the slab: " + Math.ceil(file.size / 1024) +
        " KB, and the limit is 64 KB.", [], "Trim the file, then " + AGAIN);
      return;
    }
    if (file.size === 0) {
      showLandingMessage("This file is empty, so there is nothing to examine.", [],
        "Choose a requirements.txt with at least one pinned line, or click " + quoted("Summon the demo patient") + ".");
      return;
    }
    var form = new FormData();
    form.append("file", file, file.name);
    startPatient(function () { return fetch("/api/patients", { method: "POST", body: form }); }, file.name);
  }

  // ---------- the autopsy (GET /api/patients/{id}) ----------

  async function loadPatient() {
    show("loading");
    $("loading-failed").hidden = true;
    setText($("elapsed"), "0");
    setText($("loading-message"), LOADING_LINES[0]);
    announce("The autopsy is underway. This can take up to a minute.");

    var started = Date.now();
    var line = 0;
    var tick = window.setInterval(function () {
      var s = Math.floor((Date.now() - started) / 1000);
      setText($("elapsed"), String(s));
      if (s > 0 && s % 5 === 0) {
        line = (line + 1) % LOADING_LINES.length;
        setText($("loading-message"), LOADING_LINES[line]);
      }
    }, 1000);
    var controller = new AbortController();
    var timer = window.setTimeout(function () { controller.abort(); }, GRAPH_TIMEOUT_MS);

    var res;
    var payload;
    try {
      res = await fetch("/api/patients/" + encodeURIComponent(state.patientId), {
        headers: { Accept: "application/json" }, signal: controller.signal
      });
      payload = await readJson(res);
    } catch (err) {
      window.clearInterval(tick);
      window.clearTimeout(timer);
      failLoading(err && err.name === "AbortError"
        ? "The autopsy ran past 150 seconds. PyPI or OSV may be slow, or the server is still waking up."
        : "The lamp went out: the server stopped answering.", true);
      return;
    }
    window.clearInterval(tick);
    window.clearTimeout(timer);

    if (res.status === 404) {
      failLoading("This patient is no longer on the slab. The server forgets patients when it restarts.", false);
      return;
    }
    if (res.status === 429) {
      // All analysis slots are busy (R11.3); retrying in a few seconds is the cure.
      failLoading(payload && typeof payload.detail === "string" ? payload.detail
        : "Other autopsies are already underway; try again in a few seconds.", true);
      return;
    }
    if (!res.ok || !payload || !Array.isArray(payload.nodes)) {
      failLoading("The server answered with HTTP " + res.status + " instead of an autopsy.", true);
      return;
    }
    renderPatient(payload);
  }

  function failLoading(text, canRetry) {
    $("loading-failed").hidden = false;
    $("retry").hidden = !canRetry;
    var next = canRetry
      ? " Click " + quoted("Try the autopsy again") + ", or " + quoted("Back to the cold slab") + " to start over."
      : " Click " + quoted("Back to the cold slab") + " and summon the patient again.";
    setText($("loading-error"), text + next);
    // role="alert" on the message announces it; no second copy in the live region.
    (canRetry ? $("retry") : $("back-from-loading")).focus();
  }

  function renderPatient(payload) {
    state.payload = payload;
    var summary = payload.summary || {};
    var counts = summary.status_counts || {};
    var ecg = ecgStateFor(payload);

    renderChips(payload);
    setEcg(ecg, payload);
    renderNextStep(payload);
    setText($("graph-label"), payload.graph_label || "");
    setText($("patient-summary"),
      plural(Number(summary.node_count || 0), "organ", "organs") + " and " +
      plural(Number(summary.edge_count || 0), "vessel", "vessels") + ", analysed for the target: " +
      plural(Number(summary.conflict_count || 0), "torn artery", "torn arteries") + ", " +
      Number(summary.unknown_count || 0) + " in the fog, " +
      Number(counts["unpinned-ok"] || 0) + " on an assumed version (not pinned).");

    var refused = $("refused");
    refused.hidden = state.errors.length === 0;
    if (state.errors.length) {
      setText($("refused-title"), plural(state.errors.length, "line was", "lines were") +
        " refused at the door and are not on the slab. Open to see which.");
      fillList($("refused-list"), state.errors);
    }

    show("patient");
    announce("Autopsy complete for " + state.patientName + ". " +
      STATUS_ORDER.map(function (s) { return Number(counts[s] || 0) + " " + VL.nodes[s].label.toLowerCase(); }).join(", ") +
      ". Heart monitor: " + VL.ecg[ecg].label + ". Declared graph, not a resolver result.");

    var detail = {
      patientId: state.patientId,
      patientName: state.patientName,
      payload: payload,
      requirements: state.requirements,
      errors: state.errors
    };
    window.PostMortem.current = detail;
    document.dispatchEvent(new CustomEvent("postmortem:patient-loaded", { detail: detail }));
  }

  function reset() {
    state = { patientId: null, patientName: null, requirements: [], errors: [], payload: null };
    window.PostMortem.current = null;
    document.dispatchEvent(new CustomEvent("postmortem:patient-cleared"));
    renderChips(null);
    renderNextStep(null);
    setEcg("idle", null);
    setText($("patient-name"), "No patient on the slab");
    hideLandingMessage();
    show("landing");
    announce("The slab is cold again. Click " + quoted("Summon the demo patient") + " or drop a requirements.txt.");
  }

  // ---------- wiring ----------

  function wire() {
    $("summon").addEventListener("click", function () {
      startPatient(function () { return fetch("/api/patients/sample", { method: "POST" }); }, DEMO_NAME);
    });
    $("choose-file").addEventListener("click", function () { $("file-input").click(); });
    $("file-input").addEventListener("change", function (e) {
      var file = e.target.files && e.target.files[0];
      e.target.value = "";
      if (file) handleFile(file);
    });

    var landing = $("landing");
    var dropzone = $("dropzone");
    var depth = 0;
    landing.addEventListener("dragenter", function (e) {
      e.preventDefault();
      depth += 1;
      dropzone.classList.add("is-dragover");
    });
    landing.addEventListener("dragover", function (e) {
      e.preventDefault();
      if (e.dataTransfer) e.dataTransfer.dropEffect = "copy";
    });
    landing.addEventListener("dragleave", function () {
      depth = Math.max(0, depth - 1);
      if (depth === 0) dropzone.classList.remove("is-dragover");
    });
    landing.addEventListener("drop", function (e) {
      e.preventDefault();
      depth = 0;
      dropzone.classList.remove("is-dragover");
      var files = e.dataTransfer && e.dataTransfer.files;
      if (!files || files.length === 0) {
        showLandingMessage("Nothing arrived on the slab.", [], "Drop a requirements.txt file, or click " + quoted("Choose a file") + ".");
        return;
      }
      if ($("summon").disabled) return;
      handleFile(files[0]);
    });
    // A file dropped anywhere else must not make the browser navigate away.
    window.addEventListener("dragover", function (e) { e.preventDefault(); });
    window.addEventListener("drop", function (e) { e.preventDefault(); });

    $("legend-details").addEventListener("toggle", syncLegendClass);
    syncLegendClass();

    // Show, "Show the patient as uploaded", Clear the tray, a new surgery, a force
    // remove and a new patient all go through the banner's hidden attribute.
    if (window.MutationObserver) {
      new MutationObserver(syncAsUploaded).observe($("after-banner"), { attributes: true, attributeFilter: ["hidden"] });
    }

    $("go-theatre").addEventListener("click", goToTheatre);
    $("retry").addEventListener("click", function () { loadPatient(); });
    $("back-from-loading").addEventListener("click", reset);
    $("new-patient").addEventListener("click", reset);
  }

  window.PostMortem = {
    visualLanguage: VL,
    nodeKind: V.nodeKind,
    ecgStateFor: ecgStateFor,
    reducedMotion: reducedMotion,
    announce: announce,
    goToTheatre: goToTheatre,
    // The operating theatre shows its own result on the monitor, then hands it back.
    setMonitor: function (stateKey, detail) { setEcg(stateKey, detail || ""); },
    restoreMonitor: function () { setEcg(state.payload ? ecgStateFor(state.payload) : "idle", state.payload); },
    current: null
  };

  setEcg("idle", null);
  wire();
})();