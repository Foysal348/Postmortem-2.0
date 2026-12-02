/*
 * PostMortem 2.0 - the operating theatre (P1, R7.1-R7.5). Vanilla JS.
 *
 * Plan a surgery, let pip rehearse it, read the result:
 * - The evidence drawer gets "Prepare an operation": a Set pin version list (PyPI
 *   versions, marked by whether each has a wheel for the target) and Remove pin.
 *   Both add an operation to the surgery tray. One operation per package; a newer one
 *   replaces the older.
 * - "Suggest a cure" fills the tray from POST /api/patients/{id}/suggest.
 * - "Operate" sends the tray to POST /api/patients/{id}/operations (pip dry-run).
 * - The demo patient gets two rehearsed plans; "Compare A vs B" runs both, one after
 *   the other (the server runs one resolver at a time), and shows them side by side.
 *
 * Every verdict ("The patient survives" / "The patient dies on the table") is shown
 * with the honesty line from the server ("... - runtime not tested"). On a pass the
 * heart monitor shows the pale cyan "survives" trace; it goes back to the patient's
 * own rhythm when the tray is cleared or a new patient arrives.
 * - "Download the autopsy report" links (R8) point at GET /report.md and /report.json
 *   for the loaded patient; after a surgery a link under the results says the report
 *   now includes it.
 *
 * Security: all text goes in with textContent or Element.append(string). Answers for
 * a previous request or another patient are ignored (a request counter).
 */
(function () {
  "use strict";

  var PM = window.PostMortem;
  var MAX_TRAY = 10;
  var TIMEOUT_MS = 150000;

  var tray = [];
  var reasons = Object.create(null);
  var plans = [];
  var drawerPkg = null;
  var versionsLoaded = Object.create(null);
  var seq = 0;
  var busy = false;

  function $(id) { return document.getElementById(id); }
  function el(tag, className, text) {
    var e = document.createElement(tag);
    if (className) e.className = className;
    if (text !== undefined && text !== null) e.textContent = String(text);
    return e;
  }
  function plural(n, one, many) { return n + " " + (n === 1 ? one : many); }
  function quoted(label) { return "\u201c" + label + "\u201d"; }
  function patientId() { return PM.current ? PM.current.patientId : null; }
  function payload() { return PM.current ? PM.current.payload : null; }

  function opText(op) {
    if (op.kind === "set_pin") return "Set " + op.package + op.new_spec;
    if (op.kind === "remove_pin") return "Remove the pin on " + op.package;
    return "Force remove " + op.package + " (graph only)";
  }

  function status(text) {
    $("theatre-status").textContent = text;
    PM.announce(text);
  }

  async function api(path, init) {
    var ctrl = new AbortController();
    var timer = setTimeout(function () { ctrl.abort(); }, TIMEOUT_MS);
    var opts = Object.assign({ headers: { Accept: "application/json" }, signal: ctrl.signal }, init || {});
    if (opts.body) opts.headers = { Accept: "application/json", "Content-Type": "application/json" };
    try {
      var res = await fetch("/api/patients/" + encodeURIComponent(patientId()) + path, opts);
      var body = null;
      try { body = await res.json(); } catch (err) { body = null; }
      return { status: res.status, ok: res.ok, body: body };
    } catch (err) {
      return { status: 0, ok: false, body: null, aborted: err && err.name === "AbortError" };
    } finally {
      clearTimeout(timer);
    }
  }

  function failureText(r, what) {
    if (r.status === 429 && r.body && r.body.detail) return r.body.detail;
    if (r.status === 404) return "The server no longer knows this patient (it may have restarted). Click " +
      quoted("Bring a different patient") + " and summon it again.";
    if (r.aborted) return what + " took longer than 150 seconds. PyPI may be slow; try again in a minute.";
    if (r.status === 0) return "The lamp went out: the server did not answer. Check that it is running, then try again.";
    var detail = r.body && typeof r.body.detail === "string" ? " " + r.body.detail : "";
    return what + " failed with HTTP " + r.status + "." + detail;
  }

  // ---------- the tray ----------

  function setBusy(on) {
    busy = on;
    $("theatre").setAttribute("aria-busy", on ? "true" : "false");
    renderTray();
  }

  function renderTray() {
    var list = $("tray-list");
    list.replaceChildren();
    tray.forEach(function (op, i) {
      var li = el("li", "tray-item");
      li.append(el("span", "tray-op", opText(op)));
      var remove = el("button", "btn btn-bone btn-small tray-remove", "Remove");
      remove.type = "button";
      remove.setAttribute("aria-label", "Remove " + quoted(opText(op)) + " from the tray");
      remove.disabled = busy;
      remove.addEventListener("click", function () {
        var gone = tray.splice(i, 1)[0];
        delete reasons[gone.package];
        renderTray();
        status(quoted(opText(gone)) + " left the tray.");
      });
      li.append(remove);
      if (reasons[op.package]) li.append(el("p", "tray-reason", reasons[op.package]));
      list.append(li);
    });
    $("tray-count").textContent = tray.length ? "(" + tray.length + ")" : "";
    $("tray-empty").hidden = tray.length > 0;
    $("operate").disabled = busy || tray.length === 0;
    $("clear-tray").disabled = busy || tray.length === 0;
    $("suggest").disabled = busy;
    $("compare").disabled = busy;
    $("add-set-pin").disabled = busy || !drawerPkg || !$("pin-version").value;
  }

  function add(op) {
    tray = tray.filter(function (o) { return o.package !== op.package; });
    if (tray.length >= MAX_TRAY) {
      status("The tray holds at most " + MAX_TRAY + " operations. Remove one, then add again.");
      return;
    }
    delete reasons[op.package];
    tray.push(op);
    renderTray();
    status("Added " + quoted(opText(op)) + " to the surgery tray. Click " + quoted("Operate") + " when ready.");
  }

  function setTray(ops, why) {
    tray = ops.slice(0, MAX_TRAY);
    reasons = Object.create(null);
    (why || []).forEach(function (r) { if (r && r.package) reasons[r.package] = r.reason; });
    renderTray();
  }

  // ---------- drawer: Prepare an operation ----------

  function findNode(id) {
    var p = payload();
    var nodes = p && Array.isArray(p.nodes) ? p.nodes : [];
    for (var i = 0; i < nodes.length; i += 1) if (nodes[i] && nodes[i].id === id) return nodes[i];
    return null;
  }

  function optionText(v, current, assumed) {
    var text = v.version;
    if (v.target_wheel) text += " \u2014 wheel for the target";
    else if (v.sdist_only) text += " \u2014 sdist only, the resolver will refuse it";
    else text += " \u2014 no wheel for the target";
    if (v.prerelease) text += ", prerelease";
    if (v.yanked) text += ", yanked";
    // An Assumed version (R10.2) is the slab's guess, never called a pin.
    if (current && v.version === current) text += assumed ? " (assumed, not pinned)" : " (current pin)";
    return text;
  }

  async function prepareDrawer(id) {
    drawerPkg = id;
    var node = findNode(id);
    var select = $("pin-version");
    var note = $("pin-note");
    select.disabled = true;
    select.replaceChildren(el("option", null, "Listing versions from PyPI\u2026"));
    select.value = "";
    var removable = Boolean(node && node.is_root);
    $("add-remove-pin").disabled = busy || !removable;
    note.textContent = removable ? "" : "Not listed in your manifest, so there is no pin to remove. Set pin adds one.";
    renderTray();

    var mine = id + "|" + patientId();
    var r = versionsLoaded[mine] || (versionsLoaded[mine] = api("/versions/" + encodeURIComponent(id)));
    r = await r;
    if (drawerPkg !== id || mine !== id + "|" + patientId()) return;  // another organ or patient now
    if (!r.ok || !r.body || !Array.isArray(r.body.versions)) {
      delete versionsLoaded[mine];
      select.replaceChildren(el("option", null, "Versions could not be listed"));
      note.textContent = failureText(r, "Listing versions");
      return;
    }
    var current = node && node.version;
    var assumed = Boolean(node && node.version_source === "assumed-latest");
    var preferred = null;
    select.replaceChildren();
    r.body.versions.forEach(function (v) {
      var option = el("option", null, optionText(v, current, assumed));
      option.value = v.version;
      if (preferred === null && v.target_wheel && !v.prerelease && !v.yanked) preferred = v.version;
      select.append(option);
    });
    select.disabled = r.body.versions.length === 0;
    select.value = preferred || (r.body.versions[0] && r.body.versions[0].version) || "";
    note.textContent = (note.textContent ? note.textContent + " " : "") +
      "\u201cWheel for the target\u201d is read from PyPI file names and Requires-Python; Operate has the last word.";
    renderTray();
  }

  // ---------- results ----------

  function sumFindings(map) {
    var total = 0;
    var unknown = 0;
    Object.keys(map || {}).forEach(function (k) {
      var v = map[k];
      if (!v || v.is_unknown || typeof v.dedup_count !== "number") unknown += 1;
      else total += v.dedup_count;
    });
    return { total: total, unknown: unknown };
  }

  function manifestPins() {
    var pins = Object.create(null);
    var reqs = PM.current && Array.isArray(PM.current.requirements) ? PM.current.requirements : [];
    reqs.forEach(function (r) {
      if (r && typeof r.specifier === "string" && r.specifier.indexOf("==") === 0) pins[r.canonical_name] = r.specifier.slice(2);
      else if (r) pins[r.canonical_name] = null;
    });
    return pins;
  }

  function diffSection(b) {
    var s = el("section", "result-section");
    var changed = (b.diff || []).filter(function (d) { return d.type !== "unchanged"; });
    var removed = changed.filter(function (d) { return d.type === "removed"; }).length;
    var added = changed.length - removed;
    var count = Math.max(removed, added);
    s.append(el("h5", null, count === 0 ? "No line changed" : plural(count, "line changed", "lines changed")));
    var list = el("ul", "diff");
    changed.forEach(function (d) {
      var li = el("li", "diff-line diff-" + d.type);
      var mark = el(d.type === "removed" ? "del" : "ins");
      mark.append((d.type === "removed" ? "\u2212 " : "+ ") + "line " + d.line + ": " + d.text);
      li.append(mark);
      list.append(li);
    });
    if (changed.length) s.append(list);
    return s;
  }

  function osvSection(b) {
    var s = el("section", "result-section");
    s.append(el("h5", null, "Known OSV findings (after alias dedup)"));
    var before = sumFindings(b.osv_before);
    if (!b.osv_after) {
      s.append(el("p", null, "Before: " + before.total + ". After: not computed, because there is no installable set."));
      return s;
    }
    var after = sumFindings(b.osv_after);
    s.append(el("p", "osv-totals", before.total + " before \u2192 " + after.total + " after" +
      (after.unknown ? " (" + plural(after.unknown, "package", "packages") + " could not be checked)" : "")));
    var list = el("ul", "osv-changes");
    Object.keys(b.osv_after).sort().forEach(function (name) {
      var a = b.osv_after[name];
      var o = (b.osv_before || {})[name];
      var bc = o && typeof o.dedup_count === "number" ? o.dedup_count : null;
      var ac = a && typeof a.dedup_count === "number" ? a.dedup_count : null;
      if (bc === ac && o && a && o.version === a.version) return;
      list.append(el("li", null, name + ": " + (bc === null ? "\u2013" : bc) + " \u2192 " + (ac === null ? "unknown" : ac) +
        (a && a.version ? " (" + a.version + ")" : "")));
    });
    if (list.children.length) s.append(list);
    s.append(el("p", "hint", "A known OSV finding is not proof of exploitability; no OSV record does not mean safe."));
    return s;
  }

  function resolvedSection(b) {
    var s = el("section", "result-section");
    var resolved = b.resolution && b.resolution.resolved;
    if (!resolved) return null;
    var pins = manifestPins();
    var names = Object.keys(resolved).sort();
    var same = 0;
    var list = el("ul", "resolved");
    names.forEach(function (name) {
      var v = resolved[name];
      var listed = Object.prototype.hasOwnProperty.call(pins, name);
      if (listed && pins[name] === v) { same += 1; return; }
      var how = !listed ? "brought in by a requirement" : pins[name] === null ? "chosen for an unpinned line" : "was " + pins[name];
      list.append(el("li", null, name + "==" + v + " (" + how + ")"));
    });
    s.append(el("h5", null, "Resolved versions (" + names.length + ")"));
    s.append(el("p", null, plural(same, "package stays", "packages stay") + " as pinned." +
      (list.children.length ? " Different from the manifest:" : "")));
    if (list.children.length) s.append(list);
    return s;
  }

  function card(title, r) {
    var article = el("article", "result-card");
    var heading = el("h4", "result-title", title);
    heading.tabIndex = -1;
    article.append(heading);
    if (!r.ok || !r.body || !r.body.resolution) {
      article.className = "result-card result-error";
      article.append(el("p", "verdict", "The surgery could not run"));
      article.append(el("p", null, failureText(r, "The surgery")));
      return { node: article, survives: false, heading: heading };
    }
    var b = r.body;
    var survives = b.resolution.ok === true;
    article.className = "result-card " + (survives ? "result-survives" : "result-dies");
    article.append(el("p", "verdict", (survives ? "\u2665 " : "\u2620 ") + b.verdict));
    article.append(el("p", "honesty", b.honesty || b.resolution.label));
    (b.operations || []).length && article.append(el("p", "result-ops", "Operations: " + b.operations.map(opText).join("; ") + "."));
    if (!survives && b.resolution.error) {
      article.append(el("p", "coroner-title", "Coroner\u2019s note (pip says):"));
      article.append(el("pre", "coroner", b.resolution.error));
    }
    article.append(diffSection(b));
    article.append(osvSection(b));
    var res = resolvedSection(b);
    if (res) article.append(res);
    if ((b.notes || []).length) {
      var notes = el("ul", "result-notes");
      b.notes.forEach(function (n) { notes.append(el("li", null, n)); });
      article.append(notes);
    }
    return { node: article, survives: survives, heading: heading };
  }

  function show(cards, compare) {
    var box = $("theatre-results");
    box.className = "theatre-results" + (compare ? " compare" : "");
    box.replaceChildren();
    cards.forEach(function (c) { box.append(c.node); });
    if (cards[0]) cards[0].heading.focus();
  }

  // ---------- surgical report downloads (R8) ----------
  // The server keeps the last successful surgery (HTTP 200, whatever the verdict) and
  // puts it in GET /report.md and /report.json. Hrefs are same-origin relative paths.

  var REPORT_HINT = "Includes the declared graph, conflicts with evidence, known OSV findings, unknowns and the last rehearsed surgery.";

  function reportPath(ext) {
    return "/api/patients/" + encodeURIComponent(patientId()) + "/report." + ext;
  }

  function showReport() {
    if (!patientId()) { hideReport(); return; }
    $("report-md").setAttribute("href", reportPath("md"));
    $("report-json").setAttribute("href", reportPath("json"));
    $("report-hint").textContent = REPORT_HINT;
    $("report").hidden = false;
  }

  function hideReport() {
    $("report").hidden = true;
    $("report-md").setAttribute("href", "#");
    $("report-json").setAttribute("href", "#");
    $("report-hint").textContent = REPORT_HINT;
  }

  // Adds the link inside the card of the surgery the server stored last.
  function reportAfterSurgery(title, c) {
    if (!patientId()) return;
    var p = el("p", "result-report");
    var a = el("a", "btn btn-bone btn-small", "Download the autopsy report (includes this surgery)");
    a.setAttribute("href", reportPath("md"));
    a.setAttribute("download", "");
    p.append(a);
    c.node.append(p);
    $("report-hint").textContent = "Includes the declared graph, conflicts with evidence, known OSV findings, " +
      "unknowns and the last rehearsed surgery (" + title + "): its diff, the resolver verdict and OSV before vs after.";
  }

  function monitor(cards, title) {
    if (cards.length && cards.every(function (c) { return c.survives; })) {
      PM.setMonitor("survives", title + ": constraints satisfied, runtime not tested");
    } else {
      PM.restoreMonitor();
    }
  }

  async function operate(title, ops) {
    var mine = ++seq;
    setBusy(true);
    status("In surgery: pip rehearses " + plural(ops.length, "operation", "operations") + " for CPython 3.12, Linux x86_64 (manylinux2014 / glibc 2.17)\u2026");
    var r = await api("/operations", { method: "POST", body: JSON.stringify({ operations: ops }) });
    if (mine !== seq) return null;
    setBusy(false);
    return r;
  }

  async function runTray() {
    if (busy || !tray.length) return;
    var r = await operate("Your plan", tray);
    if (!r) return;
    var c = card("Your plan", r);
    if (r.ok) reportAfterSurgery("Your plan", c);
    show([c], false);
    monitor([c], "Your plan");
    status(c.survives ? "The patient survives: constraints satisfied, runtime not tested." :
      r.ok ? "The patient dies on the table. Read the coroner\u2019s note, change the tray, then click Operate again." :
      failureText(r, "The surgery"));
  }

  async function compare() {
    if (busy || plans.length < 2) return;
    var cards = [];
    var lastStored = -1;
    for (var i = 0; i < 2; i += 1) {
      var r = await operate(plans[i].title, plans[i].operations);
      if (!r) return;
      cards.push(card(plans[i].title, r));
      if (r.ok) lastStored = i;
      if (r.status === 429) break;
    }
    if (lastStored >= 0) reportAfterSurgery(plans[lastStored].title, cards[lastStored]);
    show(cards, true);
    monitor(cards, "Plans A and B");
    var verdicts = cards.map(function (c, i) { return "Plan " + plans[i].id + (c.survives ? " survives" : " does not survive"); });
    status(verdicts.join("; ") + ". Constraint pass only; runtime not tested. Each card shows its diff and OSV counts.");
  }

  async function suggest() {
    if (busy) return;
    var mine = ++seq;
    setBusy(true);
    status("Reading PyPI\u2019s file lists to suggest a cure\u2026");
    var r = await api("/suggest", { method: "POST", body: "{}" });
    if (mine !== seq) return;
    setBusy(false);
    if (!r.ok || !r.body || !Array.isArray(r.body.operations)) {
      status(failureText(r, "Suggest a cure"));
      return;
    }
    setTray(r.body.operations, r.body.reasons);
    var label = $("tray-label");
    label.textContent = r.body.label || "";
    label.hidden = !r.body.label;
    var notes = $("tray-notes");
    notes.replaceChildren();
    (r.body.notes || []).forEach(function (n) { notes.append(el("li", null, n)); });
    status(r.body.operations.length
      ? plural(r.body.operations.length, "operation is", "operations are") + " suggested and on the tray. Click " + quoted("Operate") + " to rehearse them."
      : "No cure suggested: nothing to change by these rules. Add operations from an organ\u2019s drawer instead.");
  }

  // ---------- plans and lifecycle ----------

  function renderPlans() {
    var list = $("plan-list");
    list.replaceChildren();
    plans.forEach(function (plan) {
      var li = el("li", "plan");
      li.append(el("p", "plan-title", plan.title));
      li.append(el("p", "hint", plan.description));
      var load = el("button", "btn btn-bone btn-small", "Load Plan " + plan.id + " into the tray");
      load.type = "button";
      load.addEventListener("click", function () {
        setTray(plan.operations, []);
        $("tray-label").hidden = true;
        status("Plan " + plan.id + " is on the tray. Click " + quoted("Operate") + " to rehearse it.");
      });
      li.append(load);
      list.append(li);
    });
    $("plans").hidden = plans.length < 2;
  }

  function reset() {
    seq += 1;
    busy = false;
    tray = [];
    reasons = Object.create(null);
    plans = [];
    drawerPkg = null;
    versionsLoaded = Object.create(null);
    $("theatre-results").replaceChildren();
    $("theatre-results").className = "theatre-results";
    $("theatre-status").textContent = "";
    $("tray-label").hidden = true;
    $("tray-notes").replaceChildren();
    renderPlans();
    setBusy(false);
  }

  async function loadPlans() {
    var id = patientId();
    var r = await api("/plans");
    if (id !== patientId() || !r.ok || !r.body || !Array.isArray(r.body.plans)) return;
    plans = r.body.plans;
    renderPlans();
  }

  $("operate").addEventListener("click", runTray);
  $("suggest").addEventListener("click", suggest);
  $("compare").addEventListener("click", compare);
  $("clear-tray").addEventListener("click", function () {
    setTray([], []);
    $("tray-label").hidden = true;
    $("tray-notes").replaceChildren();
    PM.restoreMonitor();
    status("The tray is empty again. The monitor shows the patient as uploaded.");
  });
  $("pin-version").addEventListener("change", renderTray);
  $("add-set-pin").addEventListener("click", function () {
    if (drawerPkg && $("pin-version").value) add({ kind: "set_pin", package: drawerPkg, new_spec: "==" + $("pin-version").value });
  });
  $("add-remove-pin").addEventListener("click", function () {
    if (drawerPkg) add({ kind: "remove_pin", package: drawerPkg });
  });

  document.addEventListener("postmortem:organ-open", function (evt) {
    var d = evt.detail || {};
    if (typeof d.id === "string") prepareDrawer(d.id);
  });
  document.addEventListener("postmortem:patient-loaded", function () { reset(); showReport(); loadPlans(); });
  document.addEventListener("postmortem:patient-cleared", function () { reset(); hideReport(); });

  PM.theatre = { add: add, tray: function () { return tray.slice(); } };
  renderTray();
})();