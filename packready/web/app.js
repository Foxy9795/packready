"use strict";

const byId = id => document.getElementById(id);
const live = document.body.dataset.mode === "live";
const compact = window.matchMedia("(max-width: 800px)");
const pageSize = 40;
const initial = JSON.parse(byId("data").textContent);
for (const glyph of document.querySelectorAll("i[data-icon]")) glyph.setAttribute("aria-hidden", "true");
const labels = {local: "Local", cloud: "Cloud only", link: "Filesystem link", unknown: "Unverified"};
const formatter = new Intl.NumberFormat();
const num = value => formatter.format(value);
const plural = (value, one, many = one + "s") => num(value) + " " + (value === 1 ? one : many);
let report = null;
let selected = null;
let view = "fixes";
let page = 0;
let filtered = [];
let revision = 0;
let token = "";
let polling = null;
let requested = "";
let toastTimeout;
let quitting = false;

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function icon(name) {
  const node = element("i");
  node.dataset.icon = name;
  node.setAttribute("aria-hidden", "true");
  return node;
}

function action(text, handler, symbol, className = "button primary") {
  const button = element("button", className);
  button.type = "button";
  if (symbol) button.append(icon(symbol));
  button.append(text);
  button.addEventListener("click", handler);
  return button;
}

function size(bytes) {
  if (bytes == null) return "Unknown size";
  if (bytes < 1024) return plural(bytes, "byte");
  const units = ["KiB", "MiB", "GiB", "TiB", "PiB"];
  let amount = bytes / 1024, unit = 0;
  while (amount >= 1024 && unit < units.length - 1) {
    amount /= 1024;
    unit++;
  }
  return amount.toLocaleString(undefined, {maximumFractionDigits: 1}) + " " + units[unit];
}

function fileIcon(name) {
  const ext = name.split(".").pop().toLowerCase();
  if (["png", "jpeg", "jpg", "svg", "webp", "gif", "tif", "exr"].includes(ext)) return "photo";
  if (["mp4", "mov", "mkv", "m3u8", "kdenlive"].includes(ext)) return "movie";
  if (["flac", "ogg", "aiff", "mp3", "wav", "m3u"].includes(ext)) return "file-music";
  if (ext === "pdf") return "file-type-pdf";
  if (["zip", "7z", "tar"].includes(ext)) return "file-zip";
  if (["js", "css", "json", "ipynb", "html", "tscn"].includes(ext)) return "file-code";
  if (["gltf", "blend", "glb"].includes(ext)) return "file-3d";
  return "file-text";
}

function toast(text) {
  clearTimeout(toastTimeout);
  byId("toast").textContent = text;
  byId("toast").hidden = false;
  toastTimeout = setTimeout(() => { byId("toast").hidden = true; }, 3500);
}

function errorMessage(message) {
  byId("error").textContent = message;
  byId("error").hidden = !message;
}

function modal(title, ...children) {
  byId("modal-title").textContent = title;
  byId("modal-content").replaceChildren(...children);
  byId("modal").showModal();
}

function confirmAction(title, body, label, handler) {
  modal(title, element("p", "", body), action(label, () => {
    byId("modal").close();
    handler();
  }));
}

function setTheme(theme) {
  document.documentElement.dataset.theme = theme;
  const light = theme === "light";
  const label = light ? "Switch to dark mode" : "Switch to light mode";
  byId("theme").replaceChildren(icon(light ? "moon" : "sun"));
  byId("theme").setAttribute("aria-label", label);
  byId("theme").title = label;
}

setTheme(window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
byId("theme").onclick = () => setTheme(document.documentElement.dataset.theme === "light" ? "dark" : "light");
byId("about").onclick = () => modal("How PackReady works",
  element("p", "", "Choose one project folder. PackReady lists its files and checks references in supported text formats. It never requests a linked web resource or follows a filesystem link."),
  element("p", "", "On Windows, the scan reads file attributes to identify offline items. Other systems only get the local inventory and reference checks. Sync providers vary, so test important work offline in its original app."),
  element("p", "", "Saved reports include filenames and reference locations. Review these before sharing a report. Files are read on your computer. No analytics or external services are used."),
  element("p", "", "Press / on Fix list or Files to focus the search box and select its current text."),
  element("p", "", "PackReady " + packreadyVersion + " · MIT license")
);
byId("close").onclick = () => byId("modal").close();

function metric(symbol, text) {
  const node = element("span", "metric");
  node.append(icon(symbol), text);
  return node;
}

function showSummary() {
  const s = report.summary;
  const titles = {
    blocked: plural(s.blockers, "blocker") + " to fix",
    review: plural(s.review, "item") + " to review",
    clear: s.sources ? "No blockers found" : "File inventory complete",
    empty: "No files to check"
  };
  let advice = "The checked references point to local files. Test the project in its original app before leaving.";
  if (report.status === "blocked") {
    advice = s.review ? plural(s.review, "more item") + (s.review === 1 ? " needs" : " need") + " a manual check. Select a file for the next step."
                      : "Resolve the missing or unavailable assets, then check this folder again.";
  } else if (report.status === "review") {
    advice = "Some dependencies could not be verified. Check these items before going offline.";
  } else if (report.status === "empty") {
    advice = "Choose a folder with project files or check which items were excluded.";
  } else if (!s.sources) {
    advice = "No supported sources were found. Dependencies inside these files have not been checked.";
  }
  if (report.coverage.limit_reached) advice = "This scan reached a limit. Scan smaller folders for complete results.";
  const symbol = {blocked: "alert-circle", review: "alert-triangle", clear: "circle-check", empty: "folder-x"};
  byId("ticket").dataset.state = report.status;
  byId("signal").replaceChildren(icon(symbol[report.status]));
  byId("verdict").textContent = titles[report.status];
  byId("advice").textContent = advice;
  const stats = [
    metric("folder", plural(s.local_files, "local file")),
    metric("database", size(s.local_bytes) + " local"),
    metric("file-search", plural(s.references, "reference"))
  ];
  if (s.cloud_files) stats.push(metric("cloud-download", size(s.cloud_bytes) + " cloud files"));
  byId("metrics").replaceChildren(...stats);
  byId("issue-count").textContent = num(report.findings.length);
  byId("file-count").textContent = num(s.files);
  const when = new Date(report.generated_at).toLocaleString(undefined, {dateStyle: "medium", timeStyle: "short"});
  byId("timestamp").textContent = "Scanned " + when + " · " + report.system;
  byId("announcement").textContent = report.project + ". " + titles[report.status] + ". " + advice;
}

function showComparison() {
  const box = byId("comparison");
  const result = report.comparison;
  box.hidden = !result;
  box.replaceChildren();
  if (!result) return;
  const heading = result.match ? "Copy matches the original" : "Differences in the copy";
  box.append(element("h3", "", heading));
  box.append(element("p", "", result.destination + " · " + num(result.matched) + " of " +
    plural(result.expected, "file") + " matched by SHA-256. This compares inventoried files only."));
  if (result.partial) box.append(element("p", "", "The destination scan was incomplete."));
  for (const key of ["changed", "missing", "extra", "unverified"]) {
    if (!result[key].length) continue;
    const group = element("details");
    group.append(element("summary", "", num(result[key].length) + " " + key));
    for (const name of result[key].slice(0, 100)) group.append(element("p", "", name));
    if (result[key].length > 100) group.append(element("p", "", "Export JSON to see the full list."));
    box.append(group);
  }
}

function showChanges(old) {
  byId("changes").hidden = true;
  if (report.bundle) {
    byId("changes").hidden = false;
    byId("changes").textContent = "Saved " + report.bundle.name + " (" + size(report.bundle.size) + "). " +
      plural(report.bundle.verified, "file") + " verified by SHA-256.";
    return;
  }
  if (!old || requested !== "rescan") return;
  const keys = data => new Set(data.findings.map(f => JSON.stringify([f.kind, f.target])));
  const before = keys(old), after = keys(report);
  const gone = [...before].filter(key => !after.has(key)).length;
  const added = [...after].filter(key => !before.has(key)).length;
  if (!gone && !added) {
    toast("Scan complete. No change in findings.");
    return;
  }
  byId("changes").hidden = false;
  byId("changes").textContent = "Since the previous scan, " + plural(gone, "finding") + " cleared and " + num(added) + " appeared.";
}

function showReport(data) {
  const old = report;
  const keepFilesState = Boolean(old && requested === "rescan" && view === "files");
  const savedSearch = keepFilesState ? byId("search").value : "";
  const savedFilter = keepFilesState ? byId("filter").value : "";
  const savedSort = keepFilesState ? byId("file-sort").value : "";
  report = data;
  byId("dashboard").hidden = !data;
  byId("welcome").hidden = Boolean(data);
  byId("change").hidden = !data;
  if (!data) return;
  byId("ticket-art").append(byId("luggage"));
  byId("project").textContent = data.project;
  document.title = data.project + " · PackReady";
  byId("sample-label").hidden = !data.sample;
  showSummary();
  showChanges(old);
  showComparison();
  if (keepFilesState) {
    setView("files");
    byId("search").value = savedSearch;
    const filterEl = byId("filter");
    filterEl.value = [...filterEl.options].some(opt => opt.value === savedFilter) ? savedFilter : "";
    if (savedSort) byId("file-sort").value = savedSort;
    applyFilters();
  } else {
    byId("file-sort").value = byId("file-sort").options[0]?.value || "status";
    setView("fixes");
  }
  if (old) byId("project").focus({preventScroll: true});
}

function tagFor(item) {
  if (item.kind) return element("span", "tag " + item.severity, item.title);
  const state = item.availability;
  const style = state === "local" ? "ok" : state === "cloud" ? "blocker" : "review";
  return element("span", "tag " + style, labels[state]);
}

function referenceLabel(ref, compactLine = false) {
  const part = ref.part ? " · " + ref.part : "";
  const suffix = ref.line ? (compactLine ? ":" + ref.line : " · line " + num(ref.line)) : "";
  return ref.file + part + suffix;
}

function referenceSummary(item) {
  const total = plural(item.occurrences, "reference") + " in total.";
  if (!item.sources_truncated) return total;
  return total + " Showing the first " + plural(item.sources.length, "location") + ".";
}

function detailsFor(item) {
  const details = element("div");
  details.id = "item-detail";
  const name = item.target || item.path;
  details.append(tagFor(item), element("h3", "item-title", name));
  if (item.kind) {
    details.append(element("p", "detail-copy", item.detail));
    if (item.hint) details.append(element("p", "detail-copy", item.hint));
    if (item.size != null) details.append(element("p", "detail-copy", "File size: " + size(item.size)));
    details.append(element("h3", "detail-head", "What to do"), element("p", "detail-copy", item.action));
    if (item.sources.length) {
      details.append(element("h3", "detail-head", "Referenced by"));
      for (const source of item.sources) {
        const location = element("div", "location");
        location.append(icon("file-text"), element("span", "", referenceLabel(source)));
        details.append(location);
      }
      if (item.occurrences > item.sources.length) {
        details.append(element("p", "detail-copy", referenceSummary(item)));
      }
    }
  } else {
    details.append(element("p", "detail-copy", size(item.size)));
    if (item.reader) {
      details.append(element("h3", "detail-head", "Source inspection"),
        element("p", "detail-copy", item.reader + " · " + plural(item.references, "reference")));
    } else {
      details.append(element("p", "detail-copy", "Inventory only. File contents were not parsed for references."));
    }
    const related = report.findings.filter(f => f.target === name || f.sources.some(s => s.file === name));
    if (related.length) {
      details.append(element("h3", "detail-head", "Related findings"));
      for (const f of related) {
        details.append(action(f.title + " · " + f.target, () => {
          byId("modal").close();
          setView("fixes", f);
          if (compact.matches) inspect(f);
        }, "arrow-up-right", "inline-link"));
      }
    }
    if (item.sha256) {
      details.append(element("h3", "detail-head", "SHA-256"), element("code", "", item.sha256));
    }
  }
  if (navigator.clipboard) {
    details.append(action(name.includes("…/") ? "Copy label" : "Copy path", async () => {
      try {
        await navigator.clipboard.writeText(name);
        toast("Copied to clipboard");
      } catch {
        toast("Select the path above and copy it manually.");
      }
    }, "copy", "inline-link"));
  }
  return details;
}

function inspect(item) {
  selected = item;
  for (const child of byId("results").children) {
    child.setAttribute("aria-current", String(filtered[Number(child.dataset.index)] === item));
  }
  if (compact.matches) {
    byId("inspector").replaceChildren();
    modal(item.kind ? "Finding" : "File details", detailsFor(item));
  } else {
    byId("inspector").replaceChildren(detailsFor(item));
  }
}

function resultRow(item, index) {
  const name = item.target || item.path;
  const title = name.split("/").pop() || name;
  const folder = name.slice(0, Math.max(0, name.lastIndexOf("/")));
  const row = element("button", "row");
  row.dataset.index = index;
  row.title = name;
  row.setAttribute("aria-current", String(item === selected));
  const tile = element("span", "file-icon");
  tile.append(icon(fileIcon(name)));
  const meta = element("span", "meta");
  const fields = [item.kind ? folder : name];
  if (!item.kind) row.classList.add("inventory-row");
  if (item.kind) {
    if (item.occurrences) fields.push(plural(item.occurrences, "reference"));
    else fields.push(item.size == null ? "Project check" : size(item.size));
  } else {
    fields.push(size(item.size));
  }
  meta.append(element("span", "file-name", title), element("span", "file-sub", fields.filter(Boolean).join(" · ")));
  row.append(tile, meta, tagFor(item), icon("chevron-right"));
  row.onclick = () => inspect(item);
  return row;
}

function renderResults() {
  const start = page * pageSize;
  const items = filtered.slice(start, start + pageSize);
  if (!items.includes(selected)) selected = items[0] || null;
  const none = !items.length;
  byId("inspector").hidden = none;
  byId("investigate").classList.toggle("single", none);
  byId("paging").hidden = filtered.length <= pageSize;
  byId("prev").disabled = page === 0;
  byId("next").disabled = start + items.length >= filtered.length;
  byId("page-number").textContent = num(start + 1) + "–" + num(start + items.length) + " of " + num(filtered.length);
  if (none) {
    const empty = element("div", "empty");
    const cleared = view === "fixes" && !report.findings.length;
    const inventoryEmpty = !report.files.length;
    if (inventoryEmpty && !report.findings.length) {
      empty.append(icon("folder-x"), element("h3", "", "No project files"), element("p", "", "Check your scan details or try a different folder."));
    } else if (cleared) {
      empty.append(icon("circle-check"), element("h3", "", "Your fix list is clear"),
        element("p", "", "Review scan details for coverage and exclusions before you travel."));
    } else {
      empty.append(icon("search"), element("h3", "", "No matching items"),
        action("Clear filters", () => setView(view), null, "inline-link"));
    }
    byId("results").replaceChildren(empty);
    byId("inspector").replaceChildren();
  } else {
    byId("results").replaceChildren(...items.map((item, i) => resultRow(item, start + i)));
    byId("inspector").replaceChildren(...(compact.matches ? [] : [detailsFor(selected)]));
  }
}

function fileSummary(files) {
  if (!files.length) return "No matching files";
  let bytes = 0, unknown = 0;
  for (const file of files) {
    if (file.size == null) unknown++;
    else bytes += file.size;
  }
  const total = plural(files.length, "file") + " / " + size(bytes);
  return unknown ? total + " known / " + plural(unknown, "unknown size") : total;
}

function compareFileSize(a, b) {
  if (a.size == null && b.size != null) return 1;
  if (a.size != null && b.size == null) return -1;
  const bySize = (b.size ?? 0) - (a.size ?? 0);
  const nameA = a.path.split("/").pop();
  const nameB = b.path.split("/").pop();
  return bySize || nameA.localeCompare(nameB) || a.path.localeCompare(b.path);
}

function applyFilters(preferred) {
  const search = byId("search");
  const query = search.value.trim().toLowerCase();
  byId("clear-search").hidden = !search.value;
  const filter = byId("filter").value;
  const all = view === "fixes" ? report.findings : report.files;
  filtered = all.filter(item => {
    if (filter && filter !== (item.kind || item.availability)) return false;
    if (!query) return true;
    if ((item.target || item.path).toLowerCase().includes(query)) return true;
    return item.sources?.some(location => referenceLabel(location).toLowerCase().includes(query));
  });
  if (view === "files" && byId("file-sort").value === "size") filtered.sort(compareFileSize);
  const fixes = byId("fix-summary");
  if (view !== "fixes") fixes.textContent = "";
  else if (!all.length) fixes.textContent = "Your fix list is clear";
  else if (!filtered.length) fixes.textContent = "No matching findings";
  else fixes.textContent = plural(filtered.length, "finding");
  const summary = byId("file-summary");
  summary.hidden = view !== "files";
  summary.textContent = summary.hidden ? "" : fileSummary(filtered);
  page = preferred ? Math.max(0, Math.floor(filtered.indexOf(preferred) / pageSize)) : 0;
  selected = preferred || null;
  renderResults();
}

function exclusionLabels(coverage) {
  return coverage.default_exclusions.concat(["*.packready.json", "*.packready.html"], coverage.exclude);
}

function showDetails() {
  const s = report.summary, coverage = report.coverage;
  const inventory = element("div"), readers = element("div");
  const row = (label, value) => {
    const node = element("div", "summary-line");
    node.append(element("span", "", label), element("strong", "", value));
    return node;
  };
  inventory.append(element("h3", "", "What was checked"),
    row("Files in scope", num(s.files)), row("Available locally", num(s.local_files)),
    row("Cloud-only files", num(s.cloud_files) + " · " + size(s.cloud_bytes)),
    row("Unlisted folders", num(s.unlisted_folders)), row("Excluded entries", num(s.excluded)),
    row("Resolved references", num(s.resolved) + " of " + num(s.references)),
    row("Web navigation links skipped", num(s.web_links_skipped)),
    row("SHA-256 checksums", coverage.hashed ? "Local files" : "Off"),
    row("Scan time", num(report.elapsed_ms) + " ms"));
  const exclusions = exclusionLabels(coverage);
  inventory.append(element("p", "", "Excluded names and patterns: " + exclusions.join(", ")));
  readers.append(element("h3", "", "Source formats"));
  if (!s.sources) readers.append(element("p", "", "No supported sources were parsed in this folder."));
  for (const [format, count] of Object.entries(coverage.formats)) readers.append(row(format, num(count)));
  readers.append(element("p", "", "Supported readers: " + coverage.supported.join(", ") + "."),
    element("p", "", "Static checks cover common file references. Scripts, installed apps, plugins and generated paths need a separate offline test."),
    element("p", "", report.system === "Windows"
      ? "Windows file attributes indicate offline content. Cloud file sizes are logical totals and may differ from download sizes."
      : "This system does not provide Windows placeholder checks. Confirm offline availability with your sync provider."));
  byId("scan-details").replaceChildren(inventory, readers);
}

function setView(name, preferred) {
  view = name;
  for (const tab of byId("tabs").querySelectorAll("button")) tab.setAttribute("aria-pressed", String(tab.dataset.tab === name));
  const details = name === "details";
  byId("tools").hidden = details;
  byId("investigate").hidden = details;
  byId("scan-details").hidden = !details;
  byId("file-sort").hidden = name !== "files";
  if (details) return showDetails();
  byId("search").value = "";
  const choices = new Map();
  for (const item of name === "fixes" ? report.findings : report.files) {
    const key = item.kind || item.availability;
    if (!choices.has(key)) choices.set(key, {title: item.title || labels[key], count: 0});
    choices.get(key).count++;
  }
  byId("filter").replaceChildren(new Option(name === "fixes" ? "All issues" : "All states", ""));
  for (const [key, option] of choices) {
    byId("filter").add(new Option(option.title + " (" + num(option.count) + ")", key));
  }
  applyFilters(preferred);
}

byId("search").oninput = () => applyFilters();
byId("clear-search").onclick = () => {
  const search = byId("search");
  search.value = "";
  search.focus();
  applyFilters();
};
byId("filter").onchange = () => applyFilters();
byId("file-sort").onchange = () => applyFilters();
byId("prev").onclick = () => { page--; renderResults(); byId("tabs").scrollIntoView(); };
byId("next").onclick = () => { page++; renderResults(); byId("tabs").scrollIntoView(); };
for (const button of byId("tabs").querySelectorAll("button")) button.onclick = () => setView(button.dataset.tab);
compact.addEventListener("change", () => {
  if (report && view !== "details") {
    if (byId("modal-content").querySelector("#item-detail")) byId("modal").close();
    // Only the inspector changes at this breakpoint. Replacing rows drops keyboard focus.
    byId("inspector").replaceChildren(...(compact.matches || !selected ? [] : [detailsFor(selected)]));
  }
});

function toggleMenu(open) {
  byId("export-choices").hidden = !open;
  byId("export").setAttribute("aria-expanded", String(open));
}
byId("export").onclick = () => toggleMenu(byId("export-choices").hidden);
document.addEventListener("click", event => {
  if (!event.target.closest("#export")) toggleMenu(false);
});
document.addEventListener("keydown", event => {
  if (event.key === "Escape" && !byId("export-choices").hidden) {
    toggleMenu(false);
    byId("export").focus();
  }
  if (event.key !== "/" || event.defaultPrevented || event.isComposing ||
      event.ctrlKey || event.metaKey || event.altKey || !report ||
      (view !== "fixes" && view !== "files") || document.querySelector("dialog[open]")) return;

  const target = event.target;
  if (target instanceof HTMLElement && (target.isContentEditable ||
      target.closest("input, textarea, select, [role='textbox']"))) return;

  const search = byId("search");
  if (!search.getClientRects().length) return;
  event.preventDefault();
  search.focus();
  search.select();
});

function download(content, extension, mimeType) {
  const url = URL.createObjectURL(new Blob([content], {type: mimeType}));
  const link = element("a");
  link.href = url;
  link.download = report.project.replace(/[^\p{L}\p{N}_.-]+/gu, "-").slice(0, 76) + ".packready." + extension;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 30000);
}

function saveJSON() {
  download(JSON.stringify(report, null, 2) + "\n", "json", "application/json");
}
byId("save-json").onclick = saveJSON;
byId("save-text").onclick = () => {
  const lines = [report.project + " — PackReady", byId("verdict").textContent, byId("timestamp").textContent, ""];
  for (const item of report.findings) {
    lines.push("[ ] " + item.title + " — " + item.target, "    " + item.action);
    if (item.hint) lines.push("    " + item.hint);
    for (const ref of item.sources) lines.push("    " + referenceLabel(ref, true));
    if (item.sources_truncated) lines.push("    " + referenceSummary(item));
    lines.push("");
  }
  const comparison = report.comparison;
  if (comparison) {
    lines.push("Copy comparison",
      num(comparison.matched) + " of " + plural(comparison.expected, "file") + " matched by SHA-256.");
    if (comparison.partial) lines.push("Warning: the destination scan was incomplete.");
    if (comparison.match && !comparison.partial) lines.push("Copy matches the original.");
    for (const key of ["changed", "missing", "extra", "unverified"]) {
      if (!comparison[key].length) continue;
      lines.push("", key[0].toUpperCase() + key.slice(1) + " (" + num(comparison[key].length) + ")");
      for (const name of comparison[key]) lines.push("  " + name);
    }
    lines.push("");
  }
  download(lines.join("\n"), "txt", "text/plain;charset=utf-8");
};
byId("print").onclick = () => window.print();
window.addEventListener("beforeprint", () => {
  if (!report) return;
  const {summary: s, coverage} = report;
  const scope = element("section");
  scope.append(element("h2", "", "Scan coverage"),
    element("p", "", "Sources parsed: " + num(s.sources)),
    element("p", "", "Resolved references: " + num(s.resolved) + " of " + num(s.references)),
    element("p", "", "Excluded entries: " + num(s.excluded)),
    element("p", "", "Excluded names and patterns: " + exclusionLabels(coverage).join(", ")));
  if (s.sources) {
    const formats = Object.entries(coverage.formats).map(([format, count]) => format + " (" + num(count) + ")");
    scope.append(element("p", "", "Formats parsed: " + formats.join(", ")));
  } else {
    scope.append(element("p", "", "Inventory only. Dependencies inside these files were not checked."));
  }
  const findings = element("section");
  findings.append(element("h2", "", "Findings"));
  const articles = report.findings.map(item => {
    const article = element("article");
    article.append(element("h3", "", item.title + " · " + item.target), element("p", "", item.action));
    if (item.hint) article.append(element("p", "", item.hint));
    if (item.sources_truncated) article.append(element("p", "", referenceSummary(item)));
    for (const ref of item.sources) article.append(element("p", "", referenceLabel(ref, true)));
    return article;
  });
  if (articles.length) findings.append(...articles);
  else findings.append(element("p", "", "No findings in this scan."));
  byId("print-view").replaceChildren(scope, findings);
});
window.addEventListener("afterprint", () => byId("print-view").replaceChildren());

async function api(method) {
  const response = await fetch("/api/" + method, {
    method: "POST", credentials: "omit", cache: "no-store", redirect: "error",
    headers: {"Authorization": "Bearer " + token}
  });
  if (response.status === 401) throw new Error("Open the complete link shown in the PackReady terminal.");
  if (response.status === 409) throw new Error((await response.json()).error);
  if (!response.ok) throw new Error("The dashboard could not complete this request.");
  return method === "html" ? response.blob() : response.json();
}

function disconnected(err) {
  byId("progress").close();
  requested = "";
  errorMessage(err instanceof TypeError ? "The local app is unavailable. Start PackReady again to reconnect." : err.message);
}

function schedule(delay) {
  clearTimeout(polling);
  if (!quitting) polling = setTimeout(() => update(), delay);
}

async function update(actionName = "state") {
  clearTimeout(polling);
  try {
    const state = await api(actionName);
    if (state.busy) {
      byId("phase").textContent = state.phase;
      const choosing = state.phase.startsWith("Choose ") || state.phase === "Save travel ZIP";
      byId("progress-text").textContent = choosing
        ? "Use the dialog on your computer."
        : plural(state.files, "file") + " listed · " + num(state.inspected) + " checked";
      byId("cancel").hidden = choosing;
      if (!byId("progress").open) byId("progress").showModal();
      schedule(300);
      return;
    }
    byId("progress").close();
    if (state.revision !== revision) {
      const data = await api("report");
      revision = state.revision;
      if (data) showReport(data);
      if (requested === "hash" && data?.coverage.hashed) saveJSON();
    } else if (!report) {
      showReport(null);
    }
    errorMessage(state.error);
    requested = "";
    schedule(15000);
  } catch (err) {
    disconnected(err);
  }
}

function begin(actionName) {
  if (requested) return;
  requested = actionName;
  errorMessage("");
  update(actionName);
}

byId("save-html").onclick = async () => {
  try { download(await api("html"), "html", "text/html"); }
  catch (err) { disconnected(err); }
};
byId("choose").onclick = byId("change").onclick = () => begin("choose");
byId("demo").onclick = () => begin("sample");
byId("rescan").onclick = () => begin("rescan");
byId("bundle").onclick = () => {
  const s = report.summary;
  if (s.blockers || !s.files || s.files !== s.local_files || s.unlisted_folders || report.coverage.limit_reached) {
    modal("Before creating a travel ZIP",
      element("p", "", "The project needs a complete inventory of local files with no blockers. Resolve missing or unavailable items, check skipped folders, and rescan."),
      element("p", "", "You can still export the fix list or interactive report."));
    return;
  }
  confirmAction("Create a travel ZIP",
    "Include " + plural(s.files, "file") + " (" + size(s.local_bytes) + ") and a verification manifest. " +
    num(s.excluded) + " entries are excluded. " + num(s.review) + " items need manual review. " +
    "Choose a new file outside the project. Anyone with the ZIP can read its contents.",
    "Choose destination", () => begin("bundle"));
};
byId("compare").onclick = () => confirmAction("Compare a copied folder",
  "Select a second folder. PackReady will read every included local file in both folders and compare paths and SHA-256 hashes. This can take time for large projects.",
  "Choose the copy", () => begin("compare"));
byId("hash").onclick = () => confirmAction("Create a verification report",
  "PackReady will rescan this folder and read each included local file to calculate SHA-256 hashes. You can use the JSON report with packready verify on another computer.",
  "Hash and export", () => begin("hash"));
byId("cancel").onclick = () => update("cancel");
byId("progress").addEventListener("cancel", event => {
  event.preventDefault();
  update("cancel");
});
byId("quit").onclick = () => confirmAction("Quit PackReady?", "The local session will end. Download any reports you want to keep first.",
  "Quit PackReady", async () => {
    try {
      quitting = true;
      clearTimeout(polling);
      await api("quit");
      sessionStorage.removeItem("packready-key");
      byId("dashboard").hidden = true;
      byId("welcome").hidden = true;
      byId("stopped").hidden = false;
      document.querySelector(".header-actions").hidden = true;
    } catch (err) { disconnected(err); }
  });

if (live) {
  token = location.hash.slice(1) || sessionStorage.getItem("packready-key") || "";
  if (token) {
    sessionStorage.setItem("packready-key", token);
    history.replaceState(null, "", "/");
    update();
  } else {
    errorMessage("Open the complete link shown in the PackReady terminal.");
  }
} else {
  showReport(initial);
}
