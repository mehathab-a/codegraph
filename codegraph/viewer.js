/* codegraph interactive viewer */
(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const el = (tag, text) => {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    return node;
  };
  const escapeHtml = (text) => String(text)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");

  const byId = Object.fromEntries(G.nodes.map((n) => [n.id, n]));
  const childrenOf = {};
  for (const n of G.nodes) {
    if (n.parent) (childrenOf[n.parent] = childrenOf[n.parent] || []).push(n.id);
  }
  const layerNodes = G.nodes.filter((n) => n.type === "layer");
  const fileNodes = G.nodes.filter((n) => n.type === "file");
  const symbolNodes = G.nodes.filter((n) => n.type !== "file" && n.type !== "layer");
  const nodeById = (id) => byId[id] || null;
  const stats = G.stats || {};
  const insights = G.insights || { cycles: [], hotspots: [], entry_points: [], orphans: [], layer_matrix: {} };

  const LAYER_COLORS = {
    frontend: "#4c9be8", backend: "#5cc48a", api: "#f0a13c", data: "#b98be8",
    deployment: "#e86a6a", tests: "#d8c84a", config: "#8a93a6", docs: "#6fc6c6",
    other: "#9aa3b5", tooling: "#e58bd0",
  };
  const EXTRA_COLORS = ["#7f9cf5", "#63b3ed", "#68d391", "#f6ad55", "#f687b3", "#b794f4", "#4fd1c5"];
  const layerColor = (layer) => {
    if (LAYER_COLORS[layer]) return LAYER_COLORS[layer];
    let hash = 0;
    for (const ch of String(layer)) hash = (hash * 31 + ch.charCodeAt(0)) >>> 0;
    return EXTRA_COLORS[hash % EXTRA_COLORS.length];
  };

  const EDGE_INFO = {
    imports: { color: "#7c8aa5", label: "imports", line: "solid" },
    calls: { color: "#5cc48a", label: "calls", line: "solid" },
    http: { color: "#f0a13c", label: "http", line: "dashed" },
    deploys: { color: "#e86a6a", label: "deploys", line: "dotted" },
  };
  const edgeColor = (type) => (EDGE_INFO[type] ? EDGE_INFO[type].color : "#9aa3b5");
  const edgeLabel = (type) => (EDGE_INFO[type] ? EDGE_INFO[type].label : type);
  const edgeTypes = [...new Set([...Object.keys(EDGE_INFO), ...(G.edges || []).map((e) => e.type)])];
  const edgeCounts = G.stats && G.stats.edge_types
    ? G.stats.edge_types
    : (G.edges || []).reduce((acc, e) => { acc[e.type] = (acc[e.type] || 0) + 1; return acc; }, {});

  const SHAPES = {
    file: "round-rectangle", class: "diamond", function: "ellipse", method: "round-rectangle",
    interface: "hexagon", enum: "octagon", type: "tag", layer: "round-rectangle",
  };
  const shapeClass = (type) => {
    if (SHAPES[type]) return "k-" + type;
    return "k-block";
  };

  const basenameCounts = {};
  for (const f of fileNodes) {
    const name = f.label.split("/").pop();
    basenameCounts[name] = (basenameCounts[name] || 0) + 1;
  }
  function fileShortLabel(file) {
    const parts = file.label.split("/");
    if (parts.length > 1 && basenameCounts[parts[parts.length - 1]] > 1) {
      return parts.slice(-2).join("/");
    }
    return parts[parts.length - 1];
  }
  function displayLabel(n) {
    if (n.type === "layer") return n.label + (n.files ? " · " + n.files + (n.files === 1 ? " file" : " files") : "");
    if (n.type === "file") return fileShortLabel(n);
    return n.label.split(".").pop();
  }

  const state = {
    open: new Set(),
    enabledLayers: new Set(layerNodes.map((l) => l.layer)),
    enabledEdges: new Set(edgeTypes),
    enabledKinds: new Set([...new Set(symbolNodes.map((n) => n.type))]),
    layout: "layered",
    theme: "dark",
    selected: null,
    focus: null,
    hits: new Set(),
    activeResult: -1,
    searchMatches: [],
  };
  const isLight = () => state.theme === "light";
  const CY_THEME = {
    dark: { text: "#dfe6f5", muted: "#8d99b3", border: "#263047", panel: "#121826", codeBg: "#0d121d", accent: "#6aa9ff" },
    light: { text: "#1d2638", muted: "#5d6980", border: "#d8deea", panel: "#ffffff", codeBg: "#f6f8fc", accent: "#2563eb" },
  };
  const theme = () => CY_THEME[state.theme];

  let cy = null;
  let tooltipTimer = null;
  let toastTimer = null;
  let searchTimer = null;
  let minimapFrame = null;

  function showToast(message) {
    const toast = $("toast");
    toast.textContent = message;
    toast.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { toast.hidden = true; }, 2600);
  }

  function makeStyle() {
    const t = theme();
    const styles = [
      {
        selector: "node",
        style: {
          "label": "data(label)",
          "color": t.text,
          "font-size": 10,
          "font-family": "Inter, system-ui, sans-serif",
          "text-valign": "bottom",
          "text-halign": "center",
          "text-margin-y": 4,
          "text-max-width": 180,
          "background-color": "data(color)",
          "border-color": "data(color)",
          "border-width": 1.5,
          "width": 16,
          "height": 16,
          "min-zoomed-font-size": 7,
          "overlay-opacity": 0,
        },
      },
      { selector: "node.k-file", style: { shape: "round-rectangle", width: 42, height: 26, "font-size": 11, "font-weight": 600, "text-valign": "center", "text-margin-y": 0, "text-wrap": "ellipsis", "border-width": 2 } },
      { selector: "node.k-class", style: { shape: "diamond", width: 22, height: 22 } },
      { selector: "node.k-function", style: { shape: "ellipse", width: 17, height: 17 } },
      { selector: "node.k-method", style: { shape: "round-rectangle", width: 22, height: 14 } },
      { selector: "node.k-interface", style: { shape: "hexagon", width: 22, height: 20 } },
      { selector: "node.k-enum", style: { shape: "octagon", width: 20, height: 20 } },
      { selector: "node.k-type", style: { shape: "tag", width: 20, height: 16 } },
      { selector: "node.k-block", style: { shape: "round-hexagon", width: 22, height: 20 } },
      { selector: "node[type = 'layer']", style: {
        shape: "round-rectangle", "background-opacity": 0.07, "background-color": "data(color)",
        "border-color": "data(color)", "border-width": 1.5, "border-opacity": 0.55,
        "padding": 20, "label": "data(label)", "text-valign": "top", "text-halign": "center",
        "text-margin-y": -4, "font-size": 12, "font-weight": 700, "color": t.muted,
        "text-transform": "uppercase",
      } },
      { selector: "node.cg-hidden", style: { display: "none" } },
      { selector: "node.cycle", style: { "border-color": "#e86a6a", "border-width": 3, "border-style": "dashed" } },
      { selector: "node.orphan", style: { "border-color": t.muted, "border-style": "dashed", "border-width": 2 } },
      { selector: "node.entry", style: { "overlay-color": "#5cc48a", "overlay-opacity": 0.14 } },
      { selector: "node.selected", style: { "border-color": t.accent, "border-width": 4, "overlay-color": t.accent, "overlay-opacity": 0.16 } },
      { selector: "node.hit", style: { "border-color": "#ffffff", "border-width": 4, "overlay-color": "#ffffff", "overlay-opacity": 0.18 } },
      { selector: "edge", style: {
        "width": "mapData(weight, 1, 8, 1.2, 4)",
        "line-color": "data(color)",
        "target-arrow-color": "data(color)",
        "target-arrow-shape": "triangle",
        "arrow-scale": 0.75,
        "curve-style": "bezier",
        "opacity": 0.72,
        "line-style": "solid",
        "label": "",
        "font-size": 9,
        "color": t.muted,
        "text-background-color": t.panel,
        "text-background-opacity": 0.85,
        "text-background-padding": 2,
        "min-zoomed-font-size": 8,
      } },
      { selector: "edge[type = 'http']", style: { "line-style": "dashed", "line-dash-pattern": [6, 4] } },
      { selector: "edge[type = 'deploys']", style: { "line-style": "dotted", "line-dash-pattern": [2, 4] } },
      { selector: "edge.hl", style: { "opacity": 1, "width": "mapData(weight, 1, 8, 2, 5)", "label": "data(weightLabel)" } },
      { selector: ".dim", style: { "opacity": 0.12 } },
      { selector: "edge.dim", style: { "opacity": 0.07 } },
    ];
    return styles;
  }

  function renderKpis() {
    const p = G.parsers || {};
    const parserText = Object.entries(p).map(([k, v]) => `${v} ${k}`).join(" · ");
    $("repo-name").textContent = G.repo || "codegraph";
    $("repo-name").title = G.repo_path || G.repo || "";
    const generated = G.generated_at ? " · built " + G.generated_at.replace("T", " ").replace("+00:00", " UTC") : "";
    $("repo-meta").textContent = `codegraph ${G.version || ""}${generated}`;
    const chips = [
      ["files", stats.files ?? fileNodes.length],
      ["symbols", stats.symbols ?? symbolNodes.length],
      ["lines", stats.lines ?? (G.totals && G.totals.total) ?? 0],
      ["edges", stats.edges ?? (G.edges || []).length],
      ["layers", layerNodes.length],
      ["skipped", (G.skipped || []).length],
    ];
    const kpis = $("kpis");
    kpis.replaceChildren();
    for (const [label, value] of chips) {
      const chip = el("span", `${label} `);
      chip.className = "kpi";
      const b = el("b", String(value));
      chip.append(b);
      kpis.append(chip);
    }
    if (parserText) {
      const chip = el("span", "parsers ");
      chip.className = "kpi";
      chip.append(el("b", parserText));
      chip.title = "Parser used per file";
      kpis.append(chip);
    }
  }

  function renderFilters() {
    const layerBox = $("layer-filters");
    layerBox.replaceChildren();
    $("layers-count").textContent = `${layerNodes.length} layers`;
    for (const layer of layerNodes) {
      const row = el("label");
      row.className = "filter-row";
      const input = el("input");
      input.type = "checkbox";
      input.checked = state.enabledLayers.has(layer.layer);
      input.onchange = () => {
        if (input.checked) state.enabledLayers.add(layer.layer);
        else state.enabledLayers.delete(layer.layer);
        updateGraph({ relayout: true, preserveViewport: true });
      };
      const swatch = el("span");
      swatch.className = "swatch";
      swatch.style.background = layerColor(layer.layer);
      const name = el("span", layer.layer);
      name.className = "name";
      const num = el("span", String(layer.files ?? (childrenOf[layer.id] || []).length));
      num.className = "num";
      row.append(input, swatch, name, num);
      layerBox.append(row);
    }

    const edgeBox = $("edge-filters");
    edgeBox.replaceChildren();
    $("edges-count").textContent = `${edgeTypes.length} types`;
    for (const type of edgeTypes) {
      const row = el("label");
      row.className = "filter-row";
      const input = el("input");
      input.type = "checkbox";
      input.checked = state.enabledEdges.has(type);
      input.onchange = () => {
        if (input.checked) state.enabledEdges.add(type);
        else state.enabledEdges.delete(type);
        updateGraph({ relayout: false, preserveViewport: true });
      };
      const swatch = el("span");
      swatch.className = "line-swatch";
      swatch.style.color = edgeColor(type);
      swatch.style.borderTopStyle = (EDGE_INFO[type] && EDGE_INFO[type].line) || "solid";
      const name = el("span", edgeLabel(type));
      name.className = "name";
      const num = el("span", String(edgeCounts[type] || 0));
      num.className = "num";
      row.append(input, swatch, name, num);
      edgeBox.append(row);
    }

    const kindBox = $("kind-filters");
    kindBox.replaceChildren();
    const kindCounts = stats.kinds || {};
    const kinds = [...new Set([...Object.keys(kindCounts), ...symbolNodes.map((n) => n.type)])];
    kinds.sort((a, b) => (kindCounts[b] || 0) - (kindCounts[a] || 0) || a.localeCompare(b));
    for (const kind of kinds) {
      const row = el("label");
      row.className = "filter-row";
      const input = el("input");
      input.type = "checkbox";
      input.checked = state.enabledKinds.has(kind);
      input.onchange = () => {
        if (input.checked) state.enabledKinds.add(kind);
        else state.enabledKinds.delete(kind);
        updateGraph({ relayout: true, preserveViewport: true });
      };
      const name = el("span", kind);
      name.className = "name";
      const num = el("span", String(kindCounts[kind] || symbolNodes.filter((n) => n.type === kind).length));
      num.className = "num";
      row.append(input, name, num);
      kindBox.append(row);
    }

    const fileList = $("file-list");
    fileList.replaceChildren();
    for (const file of [...fileNodes].sort((a, b) => a.label.localeCompare(b.label))) {
      const btn = el("button");
      btn.className = "insight-item";
      const swatch = el("span");
      swatch.className = "swatch";
      swatch.style.background = layerColor(file.layer);
      const name = el("span", file.label);
      name.style.overflow = "hidden";
      name.style.textOverflow = "ellipsis";
      name.style.whiteSpace = "nowrap";
      const meta = el("span", `${file.symbol_count ?? 0} sym`);
      meta.className = "meta";
      btn.append(swatch, name, meta);
      btn.onclick = () => focusNode(file.id);
      fileList.append(btn);
    }
  }

  function badge(text, strong) {
    const b = el("span");
    b.className = "badge";
    if (strong) b.append(el("strong", strong + " "));
    b.append(document.createTextNode(text));
    return b;
  }

  function renderInsights() {
    const box = $("insights");
    box.replaceChildren();
    const addList = (title, items, renderItem, emptyText, open) => {
      const details = el("details");
      details.open = open !== false;
      const summary = el("summary", `${title} (${items.length})`);
      details.append(summary);
      if (!items.length) {
        const empty = el("div", emptyText || "None");
        empty.className = "insight-empty";
        details.append(empty);
      } else {
        const list = el("div");
        list.className = "insight-list";
        for (const item of items) {
          const btn = renderItem(item);
          if (btn) list.append(btn);
        }
        details.append(list);
      }
      box.append(details);
    };

    addList("Cycles", insights.cycles || [], (cycle) => {
      const btn = el("button");
      btn.className = "insight-item";
      const name = el("span", cycle.files.map((p) => p.split("/").pop()).join(" ↔ "));
      name.style.overflow = "hidden"; name.style.textOverflow = "ellipsis"; name.style.whiteSpace = "nowrap";
      const meta = el("span", `${cycle.size} files`);
      meta.className = "meta";
      btn.append(name, meta);
      btn.title = cycle.files.join("\n");
      btn.onclick = () => highlightSet(cycle.files.map((p) => "f:" + p), "Dependency cycle", `${cycle.size} files in a cycle`);
      return btn;
    }, "No cycles detected");

    addList("Hotspots", insights.hotspots || [], (item) => {
      const btn = el("button");
      btn.className = "insight-item";
      const swatch = el("span");
      swatch.className = "swatch";
      swatch.style.background = layerColor(item.layer);
      const name = el("span", item.label.split("/").pop());
      name.style.overflow = "hidden"; name.style.textOverflow = "ellipsis"; name.style.whiteSpace = "nowrap";
      const meta = el("span", `deg ${item.degree}`);
      meta.className = "meta";
      btn.append(swatch, name, meta);
      btn.title = `${item.label} — ${item.fan_in} in / ${item.fan_out} out`;
      btn.onclick = () => focusNode(item.node);
      return btn;
    }, "No connected nodes");

    addList("Entry points", insights.entry_points || [], (item) => {
      const btn = el("button");
      btn.className = "insight-item";
      const swatch = el("span");
      swatch.className = "swatch";
      swatch.style.background = layerColor(item.layer);
      const name = el("span", item.label.split("/").pop());
      name.style.overflow = "hidden"; name.style.textOverflow = "ellipsis"; name.style.whiteSpace = "nowrap";
      const meta = el("span", item.reason);
      meta.className = "meta";
      btn.append(swatch, name, meta);
      btn.title = `${item.label} — ${item.reason}`;
      btn.onclick = () => focusNode(item.node);
      return btn;
    }, "No entry points detected");

    const endpoints = G.endpoints || [];
    addList("Endpoints", endpoints, (ep) => {
      const btn = el("button");
      btn.className = "insight-item";
      const method = el("span", ep.method);
      method.className = "badge";
      method.style.borderColor = edgeColor("http");
      method.style.color = edgeColor("http");
      const name = el("span", ep.url);
      name.style.overflow = "hidden"; name.style.textOverflow = "ellipsis"; name.style.whiteSpace = "nowrap";
      const meta = el("span", ep.consumers ? `${ep.consumers} call${ep.consumers > 1 ? "s" : ""}` : "unmatched");
      meta.className = "meta";
      meta.style.color = ep.consumers ? "var(--good)" : "var(--faint)";
      btn.append(method, name, meta);
      btn.title = `${ep.method} ${ep.url} — ${ep.path}${ep.consumers ? "" : " (no frontend fetch matched)"}`;
      btn.onclick = () => focusNode(ep.node);
      return btn;
    }, "No HTTP routes detected", false);

    addList("Orphan files", insights.orphans || [], (item) => {
      const btn = el("button");
      btn.className = "insight-item";
      const swatch = el("span");
      swatch.className = "swatch";
      swatch.style.background = layerColor(item.layer);
      const name = el("span", item.label);
      name.style.overflow = "hidden"; name.style.textOverflow = "ellipsis"; name.style.whiteSpace = "nowrap";
      btn.append(swatch, name);
      btn.onclick = () => focusNode(item.node);
      return btn;
    }, "No orphan files", false);
  }

  function renderOverview() {
    const box = $("inspector");
    box.replaceChildren();
    const title = el("h2", G.repo || "Project overview");
    title.className = "insp-title";
    const sub = el("div", "Select a file or symbol in the graph to inspect it. Click a layer box or a filter to narrow things down.");
    sub.className = "doc muted";
    box.append(title, sub);

    const grid = el("div");
    grid.className = "meta-grid";
    const cells = [
      ["Files", String(stats.files ?? fileNodes.length)],
      ["Symbols", String(stats.symbols ?? symbolNodes.length)],
      ["Lines", String(stats.lines ?? (G.totals && G.totals.total) ?? 0)],
      ["Code lines", String(stats.code_lines ?? 0)],
      ["Edges", String(stats.edges ?? (G.edges || []).length)],
      ["Skipped", String((G.skipped || []).length)],
    ];
    for (const [k, v] of cells) {
      const cell = el("div");
      cell.className = "meta-cell";
      cell.append(el("div", k), el("div", v));
      cell.firstChild.className = "k";
      cell.lastChild.className = "v";
      grid.append(cell);
    }
    box.append(grid);

    const layerStats = stats.layers || {};
    const layerEntries = Object.entries(layerStats).sort((a, b) => (b[1].lines || 0) - (a[1].lines || 0));
    if (layerEntries.length) {
      const h = el("h4", "Layers by size");
      h.style.margin = "14px 0 4px";
      box.append(h);
      const breakdown = el("div");
      breakdown.className = "breakdown";
      const maxLines = Math.max(1, ...layerEntries.map(([, s]) => s.lines || 0));
      for (const [layer, s] of layerEntries) {
        const row = el("div");
        row.className = "bar-row";
        const label = el("span", layer);
        label.title = `${s.files} files · ${s.symbols} symbols · ${s.lines} lines`;
        const track = el("div");
        track.className = "bar-track";
        const fill = el("div");
        fill.className = "bar-fill";
        fill.style.width = Math.max(3, Math.round(100 * (s.lines || 0) / maxLines)) + "%";
        fill.style.background = layerColor(layer);
        track.append(fill);
        const num = el("span", String(s.lines || 0));
        num.className = "num";
        row.append(label, track, num);
        breakdown.append(row);
      }
      box.append(breakdown);
    }

    const matrix = insights.layer_matrix || {};
    const pairs = [];
    for (const [from, targets] of Object.entries(matrix)) {
      for (const [to, count] of Object.entries(targets)) {
        if (from !== to) pairs.push([from, to, count]);
      }
    }
    pairs.sort((a, b) => b[2] - a[2]);
    if (pairs.length) {
      const h = el("h4", "Layer connections");
      h.style.margin = "14px 0 4px";
      box.append(h);
      for (const [from, to, count] of pairs.slice(0, 8)) {
        const row = el("div");
        row.className = "kv";
        const left = el("span");
        const a = el("span", from); a.style.color = layerColor(from);
        const arrow = el("span", " → "); arrow.style.color = "var(--muted)";
        const b = el("span", to); b.style.color = layerColor(to);
        left.append(a, arrow, b);
        row.append(left, el("span", String(count)));
        box.append(row);
      }
    }

    const h2 = el("h4", "Graph health");
    h2.style.margin = "14px 0 4px";
    box.append(h2);
    const health = [
      ["Cycles", (insights.cycles || []).length],
      ["Orphan files", (insights.orphans || []).length],
      ["Entry points", (insights.entry_points || []).length],
      ["HTTP endpoints", (G.endpoints || []).length],
    ];
    for (const [k, v] of health) {
      const row = el("div");
      row.className = "kv";
      row.append(el("span", k), el("span", String(v)));
      box.append(row);
    }

    const warnings = [];
    for (const file of fileNodes) {
      if (file.parser && (file.parser.startsWith("parse failed") || file.parser.includes("syntax errors"))) {
        warnings.push(`${file.path} — ${file.parser}`);
      }
    }
    const skipped = G.skipped || [];
    if (warnings.length || skipped.length) {
      const details = el("details");
      details.style.marginTop = "12px";
      details.append(el("summary", `Notes (${warnings.length + skipped.length})`));
      const list = el("ul");
      list.className = "warn-list";
      for (const w of warnings) list.append(el("li", "⚠ " + w));
      for (const [path, reason] of skipped.slice(0, 40)) list.append(el("li", `skipped ${path} (${reason})`));
      if (skipped.length > 40) list.append(el("li", `… and ${skipped.length - 40} more skipped files`));
      details.append(list);
      box.append(details);
    }

    const tips = el("p");
    tips.className = "muted";
    tips.style.marginTop = "14px";
    tips.textContent = "Tip: try a different layout from the toolbar, search with /, or click an insight in the left panel.";
    box.append(tips);
  }

  const KEYWORDS = new Set((
    "def class return if elif else for while import from as with try except finally raise lambda yield async await " +
    "pass break continue global nonlocal assert del in is not and or None True False " +
    "function const let var export default import return if else for while switch case break continue " +
    "class extends implements interface type enum new this super async await try catch finally throw " +
    "public private protected static final void int string bool boolean float double long char struct fn pub " +
    "mod use where impl trait match go func package defer select chan map range nil true false null undefined " +
    "select insert update delete create table view index into values from where join group order by limit"
  ).split(/\s+/));

  function highlightLine(line, ext) {
    let comment = "//";
    if (ext === ".py" || ext === ".rb" || ext === ".sh" || ext === ".yml" || ext === ".yaml" || ext === ".toml") comment = "#";
    else if (ext === ".sql") comment = "--";
    else if (ext === ".md" || ext === ".rst" || ext === ".txt" || ext === ".json") comment = null;
    const parts = [];
    const pattern = new RegExp(
      `(${comment ? escapeRegex(comment) + ".*" : "(?!x)x"}|/\\*.*?\\*/|'"(?:\\\\.|[^'"\\\\])*?'"|"(?:\\\\.|[^"\\\\])*"|\`(?:\\\\.|[^\`\\\\])*\`|\\b\\d+(?:\\.\\d+)?\\b|[A-Za-z_$][\\w$]*)`,
      "g",
    );
    let last = 0;
    let consumed = 0;
    let match;
    while ((match = pattern.exec(line))) {
      if (match.index > last) parts.push(escapeHtml(line.slice(last, match.index)));
      const token = match[0];
      const offset = consumed;
      consumed = match.index;
      let cls = "";
      if ((comment && token.startsWith(comment)) || token.startsWith("/*")) cls = "tok-c";
      else if (/^['"`]/.test(token)) cls = "tok-s";
      else if (/^\d/.test(token)) cls = "tok-n";
      else if (KEYWORDS.has(token)) cls = "tok-k";
      else if (line.slice(pattern.lastIndex).trimStart().startsWith("(")) cls = "tok-f";
      if (cls) parts.push(`<span class="${cls}">${escapeHtml(token)}</span>`);
      else parts.push(escapeHtml(token));
      last = pattern.lastIndex;
      void offset;
    }
    if (last < line.length) parts.push(escapeHtml(line.slice(last)));
    return parts.join("");
  }
  function escapeRegex(text) {
    return String(text).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  }

  function renderCodeBlock(node) {
    const wrap = el("div");
    const head = el("div");
    head.className = "code-head";
    head.append(el("h4", "Source"));
    const noCode = G.include_code === false;
    if (node.code) {
      const copy = el("button", "Copy");
      copy.className = "btn";
      copy.onclick = () => {
        const finish = () => showToast("Source copied to clipboard");
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(node.code).then(finish).catch(() => fallbackCopy(node.code, finish));
        } else fallbackCopy(node.code, finish);
      };
      head.append(copy);
    }
    wrap.append(head);
    if (!node.code) {
      const note = el("div", noCode
        ? "Source code is not embedded in this report (built with --no-code)."
        : "No source text available for this node.");
      note.className = "muted";
      note.style.fontSize = "12px";
      wrap.append(note);
      return wrap;
    }
    const lines = node.code.split("\n");
    const rows = lines.map((line, i) => {
      const lineNo = (node.start || 1) + i;
      return `<tr><td class="ln">${lineNo}</td><td>${highlightLine(line, node.ext || "")}</td></tr>`;
    }).join("");
    const codeWrap = el("div");
    codeWrap.className = "code-wrap";
    codeWrap.innerHTML = `<table class="code-table"><tbody>${rows}</tbody></table>`;
    wrap.append(codeWrap);
    return wrap;
  }

  function fallbackCopy(text, done) {
    const area = document.createElement("textarea");
    area.value = text;
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.append(area);
    area.select();
    try { document.execCommand("copy"); } catch (err) { /* ignore */ }
    area.remove();
    done();
  }

  function renderConnections(node) {
    const wrap = el("div");
    wrap.className = "connections";
    const groups = [
      ["Uses", "source", "target"],
      ["Used by", "target", "source"],
    ];
    for (const [title, fromKey, toKey] of groups) {
      const edges = (G.edges || []).filter((e) => e[fromKey] === node.id);
      if (!edges.length) continue;
      wrap.append(el("h4", `${title} (${edges.length})`));
      const list = el("div");
      list.className = "conn-list";
      const sorted = [...edges].sort((a, b) => (b.weight || 1) - (a.weight || 1));
      for (const e of sorted) {
        const other = byId[e[toKey]];
        if (!other) continue;
        const btn = el("button");
        btn.className = "conn-btn";
        btn.style.setProperty("--edge-color", edgeColor(e.type));
        const type = el("span", edgeLabel(e.type));
        type.className = "conn-meta";
        type.style.color = edgeColor(e.type);
        const label = el("span", displayLabel(other));
        label.className = "conn-label";
        const meta = el("span", `${(e.weight || 1)}× · ${other.path ? other.path.split("/").pop() : ""}`);
        meta.className = "conn-meta";
        btn.append(type, label, meta);
        btn.title = `${edgeLabel(e.type)} → ${other.label} (${other.path || ""})${(e.weight || 1) > 1 ? ` ×${e.weight}` : ""}`;
        btn.onclick = () => focusNode(other.id);
        list.append(btn);
      }
      wrap.append(list);
    }
    const kids = symbolNodes.filter((s) => s.parent === node.id);
    if (kids.length) {
      wrap.append(el("h4", `Symbols in this file (${kids.length})`));
      const list = el("div");
      list.className = "conn-list";
      for (const kid of kids) {
        const btn = el("button");
        btn.className = "conn-btn";
        btn.style.setProperty("--edge-color", layerColor(kid.layer));
        const kind = el("span", kid.type);
        kind.className = "conn-meta";
        const label = el("span", kid.label);
        label.className = "conn-label";
        const meta = el("span", `L${kid.start}`);
        meta.className = "conn-meta";
        btn.append(kind, label, meta);
        btn.onclick = () => focusNode(kid.id);
        list.append(btn);
      }
      wrap.append(list);
    }
    if (!wrap.childElementCount) {
      const none = el("div", "No connections recorded for this node.");
      none.className = "muted";
      wrap.append(none);
    }
    return wrap;
  }

  function renderNode(n) {
    const box = $("inspector");
    box.replaceChildren();
    const crumbs = el("div");
    crumbs.className = "crumbs";
    const chain = [];
    if (n.type !== "layer") {
      const layerNode = layerNodes.find((l) => l.layer === n.layer);
      if (layerNode) chain.push(layerNode);
      if (n.type !== "file") {
        const file = byId["f:" + n.path];
        if (file) chain.push(file);
      }
      let parentId = n.parent_symbol;
      const parents = [];
      while (parentId && byId[parentId] && parents.length < 8) {
        parents.unshift(byId[parentId]);
        parentId = byId[parentId].parent_symbol;
      }
      chain.push(...parents);
    }
    chain.forEach((ancestor, i) => {
      if (i) crumbs.append(el("span", "›"));
      const btn = el("button", ancestor.type === "layer" ? ancestor.layer : displayLabel(ancestor));
      btn.onclick = () => focusNode(ancestor.id);
      crumbs.append(btn);
    });
    if (chain.length) crumbs.append(el("span", "›"));
    const current = el("span", n.type === "layer" ? n.label : n.type === "file" ? fileShortLabel(n) : n.label.split(".").pop());
    current.style.color = "var(--text)";
    crumbs.append(current);
    box.append(crumbs);

    const title = el("h2", n.type === "file" ? n.label : n.label);
    title.className = "insp-title";
    box.append(title);

    const badges = el("div");
    badges.className = "badge-row";
    badges.append(badge(n.type === "layer" ? "layer" : n.type));
    if (n.type !== "layer") {
      const layerBadge = el("span");
      layerBadge.className = "badge";
      const dot = el("span");
      dot.className = "swatch";
      dot.style.background = layerColor(n.layer);
      layerBadge.append(dot, document.createTextNode(n.layer));
      badges.append(layerBadge);
    }
    if (n.in_cycle) badges.append(badge("in cycle"));
    if (n.is_entry) badges.append(badge("entry point"));
    if (n.is_hotspot) badges.append(badge("hotspot"));
    if (n.is_orphan) badges.append(badge("orphan"));
    if (n.routes && n.routes.length) badges.append(badge(`${n.routes.length} route${n.routes.length > 1 ? "s" : ""}`));
    box.append(badges);

    if (n.type === "layer") {
      const layerFiles = fileNodes.filter((f) => f.layer === n.layer);
      const meta = el("div");
      meta.className = "meta-grid";
      const entries = [
        ["Files", String(n.files ?? layerFiles.length)],
        ["Symbols", String(n.symbols ?? layerFiles.reduce((a, f) => a + (f.symbol_count || 0), 0))],
        ["Lines", String(n.lines ?? layerFiles.reduce((a, f) => a + (f.stats ? f.stats.total : 0), 0))],
        ["Color", n.layer],
      ];
      for (const [k, v] of entries) {
        const cell = el("div");
        cell.className = "meta-cell";
        const key = el("div", k); key.className = "k";
        const val = el("div", v); val.className = "v";
        cell.append(key, val);
        meta.append(cell);
      }
      box.append(meta);
    } else {
      if (n.doc) {
        const doc = el("div", n.doc);
        doc.className = "doc";
        box.append(doc);
      }
      const meta = el("div");
      meta.className = "meta-grid";
      const entries = [
        ["Location", `${n.path}:${n.start}${n.end ? "-" + n.end : ""}`],
        ["Fan in / out", `${n.fan_in || 0} in · ${n.fan_out || 0} out`],
      ];
      if (n.type === "file") {
        entries.push(["Lines", `${n.stats.total} (${n.stats.code} code, ${n.stats.comment} comment, ${n.stats.blank} blank)`]);
        entries.push(["Parser", n.parser || "file-level only"]);
        entries.push(["Symbols", String(n.symbol_count ?? symbolNodes.filter((s) => s.parent === n.id).length)]);
        entries.push(["Outside symbols", String(n.module_lines ?? 0)]);
      } else {
        entries.push(["Kind", n.type]);
        entries.push(["Layer", n.layer]);
      }
      for (const [k, v] of entries) {
        const cell = el("div");
        cell.className = "meta-cell";
        const key = el("div", k); key.className = "k";
        const val = el("div", v); val.className = "v";
        cell.append(key, val);
        meta.append(cell);
      }
      box.append(meta);

      if (n.routes && n.routes.length) {
        const h = el("h4", "Routes");
        h.style.margin = "12px 0 4px";
        box.append(h);
        for (const [method, url] of n.routes) {
          const row = el("div");
          row.className = "kv";
          row.append(badge(method), el("span", url));
          box.append(row);
        }
      }

      const actions = el("div");
      actions.className = "actions";
      const focusBtn = el("button", state.focus && state.focus.id === n.id ? "Exit focus" : "Focus neighborhood");
      focusBtn.className = "btn primary";
      focusBtn.onclick = () => {
        if (state.focus && state.focus.id === n.id) exitFocus();
        else enterFocus(n.id);
      };
      actions.append(focusBtn);
      if (n.type === "file" && symbolNodes.some((s) => s.parent === n.id)) {
        const openBtn = el("button", state.open.has(n.id) ? "Collapse symbols" : "Expand symbols");
        openBtn.className = "btn";
        openBtn.onclick = () => toggleFile(n.id);
        actions.append(openBtn);
      }
      box.append(actions);
    }

    if (n.type !== "layer") {
      box.append(renderConnections(n));
      if (n.code !== undefined) box.append(renderCodeBlock(n));
    }
  }

  function renderGroup(titleText, ids, subtitle) {
    const box = $("inspector");
    box.replaceChildren();
    const h = el("h2", titleText);
    h.className = "insp-title";
    box.append(h);
    if (subtitle) {
      const p = el("div", subtitle);
      p.className = "muted";
      p.style.marginBottom = "8px";
      box.append(p);
    }
    const list = el("div");
    list.className = "conn-list";
    for (const id of ids) {
      const n = byId[id];
      if (!n) continue;
      const btn = el("button");
      btn.className = "conn-btn";
      btn.style.setProperty("--edge-color", layerColor(n.layer));
      const kind = el("span", n.type); kind.className = "conn-meta";
      const label = el("span", n.label); label.className = "conn-label";
      const meta = el("span", n.path || ""); meta.className = "conn-meta";
      btn.append(kind, label, meta);
      btn.onclick = () => focusNode(id);
      list.append(btn);
    }
    box.append(list);
  }

  function computeVisibility() {
    const visible = new Set();
    if (state.layout === "layered") {
      for (const layer of layerNodes) {
        if (state.enabledLayers.has(layer.layer)) visible.add(layer.id);
      }
    }
    for (const file of fileNodes) {
      if (!state.enabledLayers.has(file.layer)) continue;
      visible.add(file.id);
      if (state.open.has(file.id)) {
        for (const kidId of childrenOf[file.id] || []) {
          const kid = byId[kidId];
          if (kid && state.enabledKinds.has(kid.type)) visible.add(kidId);
        }
      }
    }
    return visible;
  }

  function applyParenting() {
    const layered = state.layout === "layered";
    cy.batch(() => {
      if (layered) {
        for (const layer of layerNodes) {
          const e = cy.getElementById(layer.id);
          if (e.length && e.parent().length) e.move({ parent: null });
        }
        for (const file of fileNodes) {
          const e = cy.getElementById(file.id);
          if (e.length) e.move({ parent: "L:" + file.layer });
        }
        for (const sym of symbolNodes) {
          const e = cy.getElementById(sym.id);
          if (e.length) e.move({ parent: sym.parent });
        }
      } else {
        for (const sym of symbolNodes) {
          const e = cy.getElementById(sym.id);
          if (e.length && e.parent().length) e.move({ parent: null });
        }
        for (const file of fileNodes) {
          const e = cy.getElementById(file.id);
          if (e.length && e.parent().length) e.move({ parent: null });
        }
      }
    });
  }

  function computeLayeredPositions(visible) {
    const positions = {};
    const filesByLayer = {};
    for (const file of fileNodes) {
      if (!visible.has(file.id)) continue;
      (filesByLayer[file.layer] = filesByLayer[file.layer] || []).push(file);
    }
    const layers = layerNodes.filter((l) => filesByLayer[l.layer] && filesByLayer[l.layer].length);
    const MAX_ROW = 1000;
    let cursorX = 0, cursorY = 0, rowHeight = 0;
    for (const layer of layers) {
      const files = filesByLayer[layer.layer];
      const perRow = files.length <= 2 ? files.length : files.length <= 6 ? 3 : 4;
      const local = {};
      let lx = 0, ly = 0, lineHeight = 0, inRow = 0, maxX = 0, maxY = 0;
      for (const file of files) {
        const kids = (childrenOf[file.id] || [])
          .filter((id) => visible.has(id))
          .map((id) => byId[id]);
        let w = 170, h = 46;
        if (kids.length) {
          const cols = 2;
          w = cols * 118;
          h = 34 + Math.ceil(kids.length / cols) * 44;
          kids.forEach((kid, i) => {
            local[kid.id] = { x: lx + (i % cols) * 118, y: ly + 34 + Math.floor(i / cols) * 44 };
          });
        } else {
          local[file.id] = { x: lx, y: ly };
        }
        for (const kidId of childrenOf[file.id] || []) {
          if (!visible.has(kidId)) local[kidId] = { x: lx, y: ly };
        }
        maxX = Math.max(maxX, lx + w);
        maxY = Math.max(maxY, ly + h);
        lineHeight = Math.max(lineHeight, h);
        inRow++;
        if (inRow >= perRow) {
          lx = 0; ly += lineHeight + 26; lineHeight = 0; inRow = 0;
        } else {
          lx += w + 28;
        }
      }
      if (cursorX > 0 && cursorX + maxX > MAX_ROW) {
        cursorX = 0;
        cursorY += rowHeight + 120;
        rowHeight = 0;
      }
      for (const [id, p] of Object.entries(local)) {
        positions[id] = { x: p.x + cursorX, y: p.y + cursorY };
      }
      cursorX += maxX + 100;
      rowHeight = Math.max(rowHeight, maxY);
    }
    return positions;
  }

  function updateGraph({ relayout = false, preserveViewport = false, fit = false, animate = false, initial = false } = {}) {
    const viewport = preserveViewport ? { zoom: cy.zoom(), pan: { ...cy.pan() } } : null;
    const visible = computeVisibility();
    state._visible = visible;

    const edgeEls = [];
    if (!initial || true) {
      const ancestorCache = new Map();
      const shownId = (id) => {
        if (ancestorCache.has(id)) return ancestorCache.get(id);
        let node = byId[id];
        let current = id;
        let result = null;
        while (node) {
          if (visible.has(current)) { result = current; break; }
          current = node.parent;
          node = byId[current];
        }
        ancestorCache.set(id, result);
        return result;
      };
      const aggregated = new Map();
      for (const edge of G.edges || []) {
        if (!state.enabledEdges.has(edge.type)) continue;
        const source = shownId(edge.source);
        const target = shownId(edge.target);
        if (!source || !target || source === target) continue;
        const key = `${source}|${target}|${edge.type}`;
        let record = aggregated.get(key);
        if (!record) {
          record = { source, target, type: edge.type, weight: 0 };
          aggregated.set(key, record);
        }
        record.weight += edge.weight || 1;
      }
      for (const record of aggregated.values()) {
        edgeEls.push({
          data: {
            id: `e:${record.source}|${record.target}|${record.type}`,
            source: record.source,
            target: record.target,
            type: record.type,
            weight: record.weight,
            weightLabel: record.weight > 1 ? `${record.weight}×` : "",
            color: edgeColor(record.type),
          },
        });
      }
    }

    cy.batch(() => {
      for (const node of cy.nodes()) {
        const id = node.id();
        node.toggleClass("cg-hidden", !visible.has(id));
        node.toggleClass("selected", id === state.selected || (state.focus && state.focus.id === id));
        node.toggleClass("hit", state.hits.has(id) && visible.has(id));
      }
      cy.edges().remove();
      if (edgeEls.length) cy.add(edgeEls);
    });

    if (relayout) {
      if (!initial) applyParenting();
      runLayout({ fit, animate, preserveViewport: viewport });
    } else if (preserveViewport && viewport) {
      cy.zoom(viewport.zoom);
      cy.pan(viewport.pan);
    }
    updateEmptyState();
    applySelectionClasses();
    scheduleMinimap();
  }

  function prefersReducedMotion() {
    return window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  }

  function fitElements(eles, padding = 60, maxZoom = 1.5) {
    if (!eles || !eles.length) return;
    cy.fit(eles, padding);
    if (cy.zoom() > maxZoom) {
      cy.zoom(maxZoom);
      cy.center(eles);
    }
  }

  function fitVisible(maxZoom = 1.4) {
    const eles = cy.elements(":visible");
    fitElements(eles, 50, maxZoom);
  }

  function runLayout({ fit = false, animate = false, preserveViewport = null } = {}) {
    const reduced = prefersReducedMotion();
    if (state.layout === "layered") {
      const positions = computeLayeredPositions(state._visible || new Set());
      cy.batch(() => {
        for (const [id, p] of Object.entries(positions)) {
          const node = cy.getElementById(id);
          if (node.length) node.position(p);
        }
      });
      cy.layout({ name: "preset", fit: false, animate: false }).run();
    } else {
      const eles = cy.elements(":visible");
      if (!eles.length) return;
      const opts = {
        fit: false,
        animate: animate && !reduced ? "end" : false,
        animationDuration: 300,
        padding: 45,
        eles,
      };
      if (state.layout === "dagre") {
        cy.layout({
          ...opts, name: "dagre", rankDir: "LR", nodeSep: 38, rankSep: 95,
          edgeSep: 12, ranker: "network-simplex",
        }).run();
      } else if (state.layout === "force") {
        cy.layout({
          ...opts, name: "cose", nodeOverlap: 14, idealEdgeLength: 90,
          nestingFactor: 1.2, gravity: 70, numIter: 600, randomize: false,
        }).run();
      } else if (state.layout === "concentric") {
        cy.layout({
          ...opts, name: "concentric", minNodeSpacing: 42,
          concentric: (node) => node.degree(), levelWidth: () => 3,
        }).run();
      } else if (state.layout === "breadthfirst") {
        const roots = (insights.entry_points || [])
          .map((e) => e.node)
          .filter((id) => cy.getElementById(id).length && cy.getElementById(id).visible());
        cy.layout({
          ...opts, name: "breadthfirst", directed: true, spacingFactor: 1.15,
          avoidOverlap: true, roots: roots.length ? roots : undefined,
        }).run();
      } else {
        cy.layout({ ...opts, name: "preset" }).run();
      }
    }
    if (preserveViewport) {
      cy.zoom(preserveViewport.zoom);
      cy.pan(preserveViewport.pan);
    } else if (fit) {
      fitVisible();
    }
  }

  function applySelectionClasses() {
    cy.elements().removeClass("dim hl");
    for (const node of cy.nodes()) {
      node.toggleClass("selected", node.id() === state.selected || !!(state.focus && state.focus.id === node.id()));
    }
    for (const id of state.hits) {
      const e = cy.getElementById(id);
      if (e.length) e.addClass("hit");
    }
    const activeId = state.focus ? state.focus.id : state.selected;
    if (!activeId) return;
    const target = cy.getElementById(activeId);
    if (!target.length || !target.visible()) return;
    const own = target.union(target.descendants()).union(target.ancestors());
    const connected = own.connectedEdges();
    const near = own.union(connected).union(connected.connectedNodes());
    const keep = near.union(near.ancestors());
    near.addClass("hl");
    cy.elements().difference(keep).addClass("dim");
  }

  function updateEmptyState() {
    const box = $("empty");
    const visible = state._visible || new Set();
    const visibleFiles = fileNodes.filter((f) => visible.has(f.id));
    if (visibleFiles.length) {
      box.hidden = true;
      box.replaceChildren();
      return;
    }
    box.hidden = false;
    box.replaceChildren();
    const card = el("div");
    card.className = "empty-card";
    if (!fileNodes.length) {
      card.append(el("h3", "No files to show"));
      card.append(el("p", "This repository produced no scanned files. Check skipped files in the sidebar."));
    } else {
      card.append(el("h3", "No files match the current filters"));
      card.append(el("p", "Enable a layer on the left or reset the filters to bring the graph back."));
      const btn = el("button", "Show all layers");
      btn.className = "btn primary";
      btn.style.marginTop = "10px";
      btn.onclick = () => {
        state.enabledLayers = new Set(layerNodes.map((l) => l.layer));
        state.enabledEdges = new Set(edgeTypes);
        state.enabledKinds = new Set(symbolNodes.map((n) => n.type));
        renderFilters();
        updateGraph({ relayout: true, preserveViewport: false });
        fitVisible();
      };
      card.append(btn);
    }
    box.append(card);
  }

  function ensureFileOpen(node) {
    if (!node) return false;
    if (node.type === "file" || node.type === "layer") return false;
    const fileId = "f:" + node.path;
    if (state.open.has(fileId)) return false;
    state.open.add(fileId);
    return true;
  }

  function focusNode(id, options = {}) {
    const node = byId[id];
    if (!node) return;
    let changed = false;
    if (node.type !== "file" && node.type !== "layer") {
      changed = ensureFileOpen(node);
    }
    if (state.focus) {
      if (id !== state.focus.id) {
        state.focus.history.push(state.focus.id);
        state.focus.id = id;
      }
      state.selected = id;
    } else {
      state.selected = id;
    }
    if (changed) updateGraph({ relayout: true, preserveViewport: true });
    else applySelectionClasses();
    renderNode(node);
    updateFocusBanner();
    closeMobilePanels();
    try { history.replaceState(null, "", "#" + encodeURIComponent(id)); } catch (err) { /* file:// */ }
    const target = cy.getElementById(id);
    if (target.length && target.visible() && !prefersReducedMotion()) {
      const zoom = Math.min(Math.max(cy.zoom(), 0.9), 1.5);
      cy.animate({ center: { eles: target.union(target.ancestors()) }, zoom }, { duration: 180 });
    }
    if (options.inspector !== false) renderNode(node);
  }

  function selectNodeFromCanvas(id) {
    if (state.focus && id !== state.focus.id) {
      state.focus.history.push(state.focus.id);
      state.focus.id = id;
    }
    state.selected = id;
    const node = byId[id];
    if (!node) return;
    applySelectionClasses();
    renderNode(node);
    updateFocusBanner();
    closeMobilePanels();
    try { history.replaceState(null, "", "#" + encodeURIComponent(id)); } catch (err) { /* ignore */ }
  }

  function toggleFile(fileId) {
    if (!symbolNodes.some((s) => s.parent === fileId)) return;
    if (state.open.has(fileId)) state.open.delete(fileId);
    else state.open.add(fileId);
    updateGraph({ relayout: true, preserveViewport: true });
    if (state.selected === fileId) renderNode(byId[fileId]);
    showToast(state.open.has(fileId) ? "Expanded symbols" : "Collapsed symbols");
  }

  function expandAll() {
    for (const file of fileNodes) {
      if (symbolNodes.some((s) => s.parent === file.id)) state.open.add(file.id);
    }
    updateGraph({ relayout: true, preserveViewport: true });
    scheduleMinimap();
    showToast("Expanded all files");
  }

  function collapseAll() {
    state.open.clear();
    updateGraph({ relayout: true, preserveViewport: true });
    scheduleMinimap();
    showToast("Collapsed all files");
  }

  function updateFocusBanner() {
    const banner = $("focus-banner");
    if (!state.focus) {
      banner.hidden = true;
      return;
    }
    banner.hidden = false;
    const node = byId[state.focus.id];
    $("focus-label").textContent = node ? (node.label + (node.path && node.type !== "file" ? ` · ${node.path}` : "")) : "";
    $("focus-back").hidden = !state.focus.history.length;
  }

  function enterFocus(id) {
    const node = byId[id];
    if (!node || node.type === "layer") return;
    const changed = ensureFileOpen(node);
    state.focus = { id, history: [] };
    state.selected = id;
    if (changed) updateGraph({ relayout: true, preserveViewport: true });
    else applySelectionClasses();
    renderNode(node);
    updateFocusBanner();
    const target = cy.getElementById(id);
    if (target.length) fitElements(target.union(target.closedNeighborhood()), 80, 1.8);
    try { history.replaceState(null, "", "#" + encodeURIComponent(id)); } catch (err) { /* ignore */ }
  }

  function exitFocus() {
    state.focus = null;
    state.selected = null;
    updateFocusBanner();
    applySelectionClasses();
    renderOverview();
    try { history.replaceState(null, "", location.pathname + location.search); } catch (err) { /* ignore */ }
  }

  function focusBack() {
    if (!state.focus || !state.focus.history.length) return;
    const previous = state.focus.history.pop();
    state.focus.id = previous;
    state.selected = previous;
    const node = byId[previous];
    if (node) {
      applySelectionClasses();
      renderNode(node);
      updateFocusBanner();
      const target = cy.getElementById(previous);
      if (target.length) fitElements(target.union(target.closedNeighborhood()), 80, 1.8);
    }
  }

  function clearSelection() {
    if (state.focus) exitFocus();
    else {
      state.selected = null;
      applySelectionClasses();
      renderOverview();
      updateFocusBanner();
    }
    $("q").value = "";
    state.hits.clear();
    hideResults();
    applySelectionClasses();
    try { history.replaceState(null, "", location.pathname + location.search); } catch (err) { /* ignore */ }
  }

  function highlightSet(ids, title, subtitle) {
    state.focus = null;
    state.selected = null;
    updateFocusBanner();
    cy.elements().removeClass("dim hl selected hit");
    const eles = cy.collection();
    for (const id of ids) {
      const e = cy.getElementById(id);
      if (e.length && e.visible()) eles.merge(e);
    }
    if (eles.length) {
      eles.addClass("hl");
      const keep = eles.union(eles.ancestors());
      cy.elements().difference(keep).addClass("dim");
      fitElements(eles, 80, 1.6);
    }
    renderGroup(title, ids, subtitle);
    closeMobilePanels();
  }

  function closeMobilePanels() {
    $("left").classList.remove("open");
    $("right").classList.remove("open");
  }

  const searchIndex = G.nodes.filter((n) => n.type !== "layer").map((n) => ({
    node: n,
    id: n.id,
    label: n.type === "file" ? n.path : n.label,
    path: n.path || "",
    lowerLabel: n.label.toLowerCase(),
    lowerPath: (n.path || "").toLowerCase(),
    lowerDoc: (n.doc || "").toLowerCase(),
    routes: (n.routes || []).map((r) => r.join(" ").toLowerCase()).join(" "),
  }));

  function runSearch(query) {
    const resultsBox = $("results");
    const cleaned = query.trim().toLowerCase();
    if (!cleaned) {
      state.hits.clear();
      state.searchMatches = [];
      hideResults();
      applySelectionClasses();
      return;
    }
    const tokens = cleaned.split(/\s+/).filter(Boolean);
    const matches = [];
    for (const item of searchIndex) {
      const haystack = `${item.lowerLabel} ${item.lowerPath} ${item.lowerDoc} ${item.routes}`;
      if (!tokens.every((tok) => haystack.includes(tok))) continue;
      let score = 0;
      if (item.lowerLabel === cleaned) score += 100;
      else if (item.lowerLabel.startsWith(cleaned)) score += 55;
      else if (item.lowerLabel.includes(cleaned)) score += 28;
      else score += 6;
      if (item.lowerPath.includes(cleaned)) score += 10;
      if (item.lowerDoc.includes(cleaned)) score += 4;
      if (item.node.type === "file") score += 2;
      score -= Math.min(item.lowerLabel.length, 60) * 0.1;
      matches.push({ item, score });
    }
    matches.sort((a, b) => b.score - a.score || a.item.lowerLabel.localeCompare(b.item.lowerLabel));
    state.searchMatches = matches.map((m) => m.item);
    state.activeResult = matches.length ? 0 : -1;
    state.hits = new Set(state.searchMatches.slice(0, 200).map((m) => m.id));
    renderResults(cleaned);
    cy.elements().removeClass("hit");
    for (const id of state.hits) {
      const e = cy.getElementById(id);
      if (e.length) e.addClass("hit");
    }
    applySelectionClasses();
  }

  function renderResults(query) {
    const resultsBox = $("results");
    resultsBox.replaceChildren();
    resultsBox.hidden = false;
    if (!state.searchMatches.length) {
      const empty = el("div", `No matches for “${query}”`);
      empty.className = "result-empty";
      resultsBox.append(empty);
      return;
    }
    const shown = state.searchMatches.slice(0, 30);
    shown.forEach((item, index) => {
      const n = item.node;
      const btn = el("button");
      btn.type = "button";
      btn.className = "result-item" + (index === state.activeResult ? " active" : "");
      btn.setAttribute("role", "option");
      btn.dataset.index = String(index);
      const swatch = el("span");
      swatch.className = "swatch";
      swatch.style.background = layerColor(n.layer);
      const label = el("span", displayLabel(n));
      label.className = "r-label";
      const kind = el("span", n.type);
      kind.className = "badge";
      const path = el("span", n.type === "file" ? n.layer : `${n.path}:${n.start}`);
      path.className = "r-path";
      btn.append(swatch, label, kind, path);
      btn.addEventListener("mousedown", (event) => event.preventDefault());
      btn.onclick = () => chooseResult(item.id);
      resultsBox.append(btn);
    });
    if (state.searchMatches.length > shown.length) {
      const more = el("div", `+${state.searchMatches.length - shown.length} more matches — refine your search`);
      more.className = "result-empty";
      resultsBox.append(more);
    }
  }

  function chooseResult(id) {
    hideResults();
    const node = byId[id];
    if (!node) return;
    focusNode(id);
    $("q").blur();
  }

  function hideResults() {
    const resultsBox = $("results");
    resultsBox.hidden = true;
    resultsBox.replaceChildren();
    state.activeResult = -1;
  }

  function clearSearch() {
    const input = $("q");
    const had = input.value || !$("results").hidden || state.hits.size;
    input.value = "";
    state.hits.clear();
    state.searchMatches = [];
    hideResults();
    cy.elements().removeClass("hit");
    applySelectionClasses();
    if (!had) return false;
    return true;
  }

  function moveResult(direction) {
    const count = Math.min(state.searchMatches.length, 30);
    if (!count) return;
    state.activeResult = (state.activeResult + direction + count) % count;
    const items = $("results").querySelectorAll(".result-item");
    items.forEach((item, i) => item.classList.toggle("active", i === state.activeResult));
    const active = items[state.activeResult];
    if (active) active.scrollIntoView({ block: "nearest" });
  }

  function showTooltip(title, lines, event) {
    const tip = $("tooltip");
    tip.replaceChildren();
    const t = el("div", title);
    t.className = "t-title";
    tip.append(t);
    for (const line of lines) {
      if (!line) continue;
      const sub = el("div", line);
      sub.className = "t-sub";
      tip.append(sub);
    }
    tip.hidden = false;
    positionTooltip(event);
  }

  let lastMouse = { x: 100, y: 100 };
  function positionTooltip(event) {
    const tip = $("tooltip");
    if (tip.hidden) return;
    const stage = $("stage").getBoundingClientRect();
    const x = (event && event.clientX !== undefined ? event.clientX : lastMouse.x) - stage.left;
    const y = (event && event.clientY !== undefined ? event.clientY : lastMouse.y) - stage.top;
    const maxX = Math.max(8, stage.width - tip.offsetWidth - 12);
    const maxY = Math.max(8, stage.height - tip.offsetHeight - 12);
    tip.style.left = Math.max(8, Math.min(x + 14, maxX)) + "px";
    tip.style.top = Math.max(8, Math.min(y + 14, maxY)) + "px";
  }

  function hideTooltip() {
    $("tooltip").hidden = true;
  }

  function nodeTooltip(node) {
    const lines = [
      `${node.type} · ${node.layer}`,
      `${node.path}:${node.start}${node.end ? "-" + node.end : ""}`,
      `fan in ${node.fan_in || 0} · fan out ${node.fan_out || 0}`,
    ];
    if (node.doc) lines.push(node.doc.length > 140 ? node.doc.slice(0, 137) + "…" : node.doc);
    if (node.routes && node.routes.length) {
      lines.push("routes: " + node.routes.map((r) => r.join(" ")).join(", "));
    }
    return [node.label, lines];
  }

  function showMinimap() {
    if (minimapFrame) return;
    minimapFrame = requestAnimationFrame(() => {
      minimapFrame = null;
      drawMinimap();
    });
  }
  function scheduleMinimap() { showMinimap(); }

  function mapBounds(bb, width, height, pad) {
    const w = Math.max(bb.w, 1);
    const h = Math.max(bb.h, 1);
    const scale = Math.min((width - pad * 2) / w, (height - pad * 2) / h);
    return {
      scale,
      ox: (width - w * scale) / 2 - bb.x1 * scale,
      oy: (height - h * scale) / 2 - bb.y1 * scale,
    };
  }

  function drawMinimap() {
    const canvas = $("minimap");
    if (!canvas || !cy) return;
    const ctx = canvas.getContext("2d");
    const width = canvas.width;
    const height = canvas.height;
    ctx.clearRect(0, 0, width, height);
    const visible = cy.elements(":visible");
    if (!visible.length) return;
    const bb = visible.boundingBox();
    if (!bb || !isFinite(bb.w) || !isFinite(bb.h)) return;
    const t = mapBounds(bb, width, height, 12);
    canvas._transform = t;
    canvas._bounds = bb;
    for (const node of cy.nodes(":visible")) {
      if (node.isParent()) continue;
      const p = node.position();
      const x = p.x * t.scale + t.ox;
      const y = p.y * t.scale + t.oy;
      const isFile = node.data("type") === "file";
      ctx.fillStyle = node.data("color");
      const size = isFile ? 4 : 2.5;
      ctx.globalAlpha = isFile ? 0.9 : 0.65;
      ctx.fillRect(x - size / 2, y - size / 2, size, size);
    }
    ctx.globalAlpha = 1;
    const ext = cy.extent();
    if (ext) {
      const x = ext.x1 * t.scale + t.ox;
      const y = ext.y1 * t.scale + t.oy;
      const w = (ext.x2 - ext.x1) * t.scale;
      const h = (ext.y2 - ext.y1) * t.scale;
      ctx.strokeStyle = theme().accent;
      ctx.lineWidth = 2;
      ctx.strokeRect(x, y, Math.max(w, 4), Math.max(h, 4));
      ctx.fillStyle = theme().accent;
      ctx.globalAlpha = 0.08;
      ctx.fillRect(x, y, Math.max(w, 4), Math.max(h, 4));
      ctx.globalAlpha = 1;
    }
  }

  function minimapPan(event) {
    const canvas = $("minimap");
    const t = canvas._transform;
    if (!t || !cy) return;
    const rect = canvas.getBoundingClientRect();
    const cx = (event.clientX - rect.left) * (canvas.width / rect.width);
    const cyy = (event.clientY - rect.top) * (canvas.height / rect.height);
    const modelX = (cx - t.ox) / t.scale;
    const modelY = (cyy - t.oy) / t.scale;
    cy.pan({
      x: cy.width() / 2 - modelX * cy.zoom(),
      y: cy.height() / 2 - modelY * cy.zoom(),
    });
    scheduleMinimap();
  }

  function updateZoomReadout() {
    if (!cy) return;
    const readout = $("zoom-readout");
    if (readout) readout.textContent = Math.round(cy.zoom() * 100) + "%";
  }

  function zoomBy(factor) {
    if (!cy) return;
    const level = Math.min(Math.max(cy.zoom() * factor, cy.minZoom()), cy.maxZoom());
    cy.zoom({ level, renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 } });
    updateZoomReadout();
    scheduleMinimap();
  }

  function resetZoom() {
    if (!cy) return;
    cy.zoom({ level: 1, renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 } });
    updateZoomReadout();
    scheduleMinimap();
  }

  function applyTheme(name, persist = true) {
    state.theme = name === "light" ? "light" : "dark";
    document.documentElement.dataset.theme = state.theme;
    if (cy) cy.style(makeStyle());
    const btn = $("theme");
    if (btn) btn.textContent = state.theme === "dark" ? "☀" : "☾";
    if (persist) {
      try { localStorage.setItem("codegraph-theme", state.theme); } catch (err) { /* file:// */ }
    }
    scheduleMinimap();
  }

  function toggleHelp(show) {
    const modal = $("help");
    const visible = show !== undefined ? show : modal.hidden;
    modal.hidden = !visible;
    if (visible) $("help-close").focus();
    else $("help-btn").focus();
  }

  function bindEvents() {
    const q = $("q");
    q.addEventListener("input", () => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => runSearch(q.value), 90);
    });
    q.addEventListener("focus", () => {
      if (q.value.trim()) runSearch(q.value);
    });
    q.addEventListener("keydown", (event) => {
      if (event.key === "ArrowDown") {
        event.preventDefault();
        if ($("results").hidden && q.value.trim()) runSearch(q.value);
        moveResult(1);
      } else if (event.key === "ArrowUp") {
        event.preventDefault();
        moveResult(-1);
      } else if (event.key === "Enter") {
        event.preventDefault();
        if (!state.searchMatches.length && q.value.trim()) runSearch(q.value);
        const target = state.searchMatches[state.activeResult] || state.searchMatches[0];
        if (target) chooseResult(target.id);
      } else if (event.key === "Escape") {
        event.preventDefault();
        if (clearSearch()) q.blur();
      }
    });

    document.addEventListener("pointerdown", (event) => {
      if (!event.target.closest || !event.target.closest(".search-wrap")) {
        if (!$("results").hidden) hideResults();
      }
    });
    document.addEventListener("mousemove", (event) => {
      lastMouse = { x: event.clientX, y: event.clientY };
      if (!$("tooltip").hidden) positionTooltip(event);
    });

    $("theme").onclick = () => applyTheme(isLight() ? "dark" : "light", true);
    $("help-btn").onclick = () => toggleHelp(true);
    $("help-close").onclick = () => toggleHelp(false);
    $("help").addEventListener("click", (event) => {
      if (event.target === $("help")) toggleHelp(false);
    });
    $("toggle-left").onclick = () => {
      $("left").classList.toggle("open");
      $("right").classList.remove("open");
    };
    $("toggle-right").onclick = () => {
      $("right").classList.toggle("open");
      $("left").classList.remove("open");
    };

    $("layout").onchange = (event) => {
      const next = event.target.value;
      if (next !== "layered" && state.open.size) {
        state.open.clear();
        showToast("Collapsed symbols for the " + event.target.options[event.target.selectedIndex].text + " layout");
      }
      state.layout = next;
      updateGraph({ relayout: true, preserveViewport: false, fit: true, animate: false });
      scheduleMinimap();
    };
    $("expand-all").onclick = expandAll;
    $("collapse-all").onclick = collapseAll;
    $("zoom-in").onclick = () => zoomBy(1.25);
    $("zoom-out").onclick = () => zoomBy(0.8);
    $("fit").onclick = () => fitVisible();
    $("focus-back").onclick = focusBack;
    $("focus-exit").onclick = exitFocus;

    const minimap = $("minimap");
    let dragging = false;
    minimap.addEventListener("pointerdown", (event) => {
      dragging = true;
      try { minimap.setPointerCapture(event.pointerId); } catch (err) { /* ignore */ }
      minimapPan(event);
    });
    minimap.addEventListener("pointermove", (event) => {
      if (dragging) minimapPan(event);
    });
    minimap.addEventListener("pointerup", () => { dragging = false; });
    minimap.addEventListener("pointercancel", () => { dragging = false; });

    document.addEventListener("keydown", (event) => {
      const tag = (event.target.tagName || "").toLowerCase();
      const typing = tag === "input" || tag === "textarea" || tag === "select";
      if (event.key === "Escape") {
        if (!$("help").hidden) { toggleHelp(false); return; }
        if (!$("results").hidden) { hideResults(); return; }
        if (typing) return;
        if (state.focus) { exitFocus(); return; }
        if (state.selected) {
          state.selected = null;
          applySelectionClasses();
          updateFocusBanner();
          renderOverview();
          try { history.replaceState(null, "", location.pathname + location.search); } catch (err) { /* ignore */ }
          return;
        }
        clearSearch();
        return;
      }
      if (typing || event.ctrlKey || event.metaKey || event.altKey) return;
      if (event.key === "/") {
        event.preventDefault();
        q.focus();
        q.select();
      } else if (event.key === "?") {
        event.preventDefault();
        toggleHelp();
      } else if (event.key.toLowerCase() === "f") {
        event.preventDefault();
        fitVisible();
      } else if (event.key === "+" || event.key === "=") {
        event.preventDefault();
        zoomBy(1.25);
      } else if (event.key === "-" || event.key === "_") {
        event.preventDefault();
        zoomBy(0.8);
      } else if (event.key === "0") {
        event.preventDefault();
        resetZoom();
      } else if (event.key.toLowerCase() === "e") {
        event.preventDefault();
        expandAll();
      } else if (event.key.toLowerCase() === "c") {
        event.preventDefault();
        collapseAll();
      }
    });

    if (window.ResizeObserver) {
      new ResizeObserver(() => {
        if (!cy) return;
        cy.resize();
        scheduleMinimap();
      }).observe($("stage"));
    } else {
      window.addEventListener("resize", () => {
        if (!cy) return;
        cy.resize();
        scheduleMinimap();
      });
    }
  }

  function bindCyEvents() {
    cy.on("tap", "node", (event) => {
      const id = event.target.id();
      selectNodeFromCanvas(id);
    });
    cy.on("dbltap", "node", (event) => {
      const node = byId[event.target.id()];
      if (!node) return;
      if (node.type === "file") {
        toggleFile(node.id);
        selectNodeFromCanvas(node.id);
      } else if (node.type !== "layer") {
        enterFocus(node.id);
      }
    });
    cy.on("tap", (event) => {
      if (event.target !== cy) return;
      if (state.selected || state.focus) {
        state.selected = null;
        state.focus = null;
        updateFocusBanner();
        applySelectionClasses();
        renderOverview();
        try { history.replaceState(null, "", location.pathname + location.search); } catch (err) { /* ignore */ }
      }
    });
    cy.on("mouseover", "node", (event) => {
      const node = byId[event.target.id()];
      if (!node) return;
      const [title, lines] = nodeTooltip(node);
      showTooltip(title, lines, lastMouse);
    });
    cy.on("mouseover", "edge", (event) => {
      const d = event.target.data();
      const source = byId[d.source];
      const target = byId[d.target];
      if (!source || !target) return;
      showTooltip(
        `${edgeLabel(d.type)}${d.weight > 1 ? ` ×${d.weight}` : ""}`,
        [`${source.label} → ${target.label}`, "click a node to inspect details"],
        lastMouse,
      );
    });
    cy.on("mouseout", "node", hideTooltip);
    cy.on("mouseout", "edge", hideTooltip);
    cy.on("dragfree", scheduleMinimap);
    cy.on("layoutstop", scheduleMinimap);
    cy.on("zoom", () => {
      updateZoomReadout();
      scheduleMinimap();
    });
    cy.on("pan", scheduleMinimap);
  }

  function applyInitialHash() {
    try {
      const raw = location.hash.replace(/^#/, "");
      if (!raw) return;
      const id = decodeURIComponent(raw);
      if (byId[id]) setTimeout(() => focusNode(id), 60);
    } catch (err) { /* ignore malformed hash */ }
  }

  function init() {
    renderKpis();
    renderFilters();
    renderInsights();
    renderOverview();

    let initialTheme = "dark";
    try {
      const saved = localStorage.getItem("codegraph-theme");
      if (saved === "light" || saved === "dark") initialTheme = saved;
      else if (window.matchMedia && window.matchMedia("(prefers-color-scheme: light)").matches) initialTheme = "light";
    } catch (err) { /* ignore */ }
    applyTheme(initialTheme, false);

    if (window.cytoscapeDagre && window.cytoscape) {
      try { cytoscape.use(window.cytoscapeDagre); } catch (err) { /* optional plugin */ }
    }

    cy = cytoscape({
      container: $("cy"),
      style: makeStyle(),
      minZoom: 0.08,
      maxZoom: 4,
      boxSelectionEnabled: false,
    });

    const nodeEls = G.nodes.map((n) => {
      const classes = [shapeClass(n.type)];
      if (n.in_cycle) classes.push("cycle");
      if (n.is_orphan) classes.push("orphan");
      if (n.is_entry) classes.push("entry");
      const data = {
        id: n.id,
        label: displayLabel(n),
        fullLabel: n.label,
        color: layerColor(n.layer),
        type: n.type,
        layer: n.layer,
        degree: (n.fan_in || 0) + (n.fan_out || 0),
      };
      if (n.type !== "layer" && n.parent) data.parent = n.parent;
      return { data, classes: classes.join(" ") };
    });
    cy.add(nodeEls);

    bindCyEvents();
    bindEvents();
    window.codegraph = { cy, state, G, updateGraph, fitVisible, focusNode };
    updateGraph({ relayout: true, initial: true });
    updateZoomReadout();
    scheduleMinimap();
    requestAnimationFrame(() => {
      fitVisible();
      scheduleMinimap();
      applyInitialHash();
    });
  }

  init();
})();
