const $ = (s) => document.querySelector(s),
  modal = $("dialog"),
  esc = (v) =>
    String(v ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");
let db,
  page = 0,
  filter = "",
  timer;
const pages = [
  "Overview",
  "Harnesses",
  "Extensions",
  "Discover",
  "Settings",
  "Cleanup",
  "Health",
  "Profiles",
  "Sync",
  "Context",
  "History",
  "Security",
  "Share",
];
function toast(msg) {
  clearTimeout(timer);
  $("#toast").textContent = msg;
  timer = setTimeout(() => ($("#toast").textContent = ""), 5000);
}
async function api(op, data = null) {
  const r = await window.pywebview.api.call(op, data);
  if (r.error) {
    if (modal.open) $("#error").textContent = r.error;
    else toast(r.error);
    throw Error("Request failed");
  }
  return r.result;
}
function popup(title, body, button, fn) {
  modal.innerHTML =
    "<h2>" +
    esc(title) +
    "</h2>" +
    body +
    '<p id="error" role="alert"></p><footer><button onclick="modal.close()">Close</button>' +
    (button ? '<button class="primary" id="go">' + button + "</button>" : "") +
    "</footer>";
  if (button) $("#go").onclick = fn;
  if (!modal.open) modal.showModal();
}
async function refresh() {
  db = await api("scan");
  render();
}
function nav(n, f = "") {
  page = n;
  filter = f;
  render();
}
function bundled(r) {
  return r.owner && r.kind !== "Plugin";
}
function childrenOf(r) {
  return db.rows.filter(
    (c) =>
      bundled(c) &&
      c.owner === r.owner &&
      c.id === r.id &&
      c.pluginScope === r.pluginScope,
  );
}
function ownerName(r) {
  const name = r.owner.split("@")[0];
  return name.charAt(0).toUpperCase() + name.slice(1);
}
function componentList(items) {
  return (
    '<div class="components">' +
    items
      .map(
        (c) =>
          `<div class="component"><em>${c.kind}</em><span>${esc(c.name)}</span></div>`,
      )
      .join("") +
    "</div>"
  );
}
function row(r) {
  const t = db.targets[r.id],
    j = db.rows.indexOf(r);
  const kids = r.kind === "Plugin" && r.owner ? childrenOf(r) : [];
  const badge = bundled(r)
    ? `<span class="bundle">Bundled with ${esc(ownerName(r))}</span>`
    : r.kind === "Skill" && r.standalone
      ? '<span class="solo">Standalone</span>'
      : "";
  const details = bundled(r) ? "" : r.desc || (!r.owner ? r.path : "");
  const status =
    r.status === "Unknown"
      ? ""
      : `<span class="state ${r.status === "Disabled" ? "off" : ""}">${r.status}</span>`;
  const scope =
    r.pluginScope && r.pluginScope !== "user" ? " · " + esc(r.pluginScope) : "";
  return `<article><div class="row"><em class="type t${r.kind}">${r.kind}</em><div class="grow">
 <div class="titleline"><b>${esc(r.name)}</b>${r.version ? "<small>v" + esc(r.version) + "</small>" : ""}${badge}</div>
 <small>${t.name} · ${esc(t.scope)}${scope}</small>
 ${details ? '<small class="description" title="' + esc(details) + '">' + esc(details) + "</small>" : ""}
 </div>${status}<div class="controls">${actions(r, j)}</div></div>
 ${kids.length ? `<details class="tree"><summary>${kids.length} bundled component${kids.length === 1 ? "" : "s"}</summary>${componentList(kids)}</details>` : ""}</article>`;
}
const empty =
  '<div class="empty"><b>No extensions found</b><p>Add an extension or check your paths in Settings.</p></div>';
function harness(t) {
  const count = db.rows.filter((r) => r.id === t.id && !bundled(r)).length;
  return `<div class="row agent"><i class="brand${Number(t.id) % 3}">${["✳", "✺", "◩"][Number(t.id) % 3]}</i><div class="grow"><b>${t.name}</b>${page === 1 ? `<small>${esc(t.scope)} · ${esc(t.path)}</small><small>${esc(t.binary)}</small>` : ""}</div><em class="${t.found ? "" : "muted"}">${t.found ? "Detected" : "Not detected"}</em><button onclick="nav(2,'${t.id}')">${count} extension${count === 1 ? "" : "s"} <span aria-hidden="true">›</span></button></div>`;
}
function select(id, title, list) {
  return (
    '<select onchange="inventory()" id="' +
    id +
    '"><option value="">' +
    title +
    "</option>" +
    list
      .map(([k, v]) => '<option value="' + k + '">' + esc(v) + "</option>")
      .join("") +
    "</select>"
  );
}
const kinds = [
  "",
  "MCP",
  "Skill",
  "Plugin",
  "LSP",
  "Hook",
  "Command",
  "Agent",
  "Rule",
];
function chooseKind(i) {
  $("#kind").value = kinds[i];
  inventory();
}
function inventory() {
  document.getElementById("suggested")?.remove();
  const dest = db.targets[$("#target").value];
  if (dest) {
    const suggestions = db.profiles
      .map((profile, i) =>
        profile.paths.includes(dest.path)
          ? `<button onclick="profileAction(${i},'activate')">Review ${esc(profile.name)}</button>`
          : "",
      )
      .join("");
    if (suggestions)
      $("#types").insertAdjacentHTML(
        "beforebegin",
        '<p id="suggested">Profiles for this destination　' +
          suggestions +
          "</p>",
      );
  }
  $("#types").innerHTML = kinds
    .map((k, i) => {
      const count = db.rows.filter(
        (r) =>
          (k ? r.kind === k : !bundled(r)) &&
          (!$("#target").value || r.id === $("#target").value),
      ).length;
      return `<button class="${$("#kind").value === k ? "primary" : ""}" onclick="chooseKind(${i})">${k || "All"} ${count}</button>`;
    })
    .join("");

  const items = db.rows.filter(
    (r) =>
      [
        ["target", r.id],
        ["kind", r.kind],
        ["status", r.status],
      ].every(([id, v]) => !$("#" + id).value || $("#" + id).value === v) &&
      [r.name, r.desc]
        .join(" ")
        .toLowerCase()
        .includes($("#q").value.toLowerCase()),
  );
  const grouped = !$("#kind").value && !$("#q").value;
  const visible = grouped ? items.filter((r) => !bundled(r)) : items;
  $("#list").innerHTML =
    visible.map(row).join("") ||
    '<div class="empty"><b>No matches</b><p>Try a different type, harness or search term.</p></div>';
}
const catalog = [
  [
    "Filesystem",
    "Read and modify files in allowed directories. Requires Node.js and an absolute directory argument.",
    "filesystem",
    ["/replace/with/allowed/path"],
  ],
  [
    "Memory",
    "Store a persistent knowledge graph on disk. Requires Node.js.",
    "memory",
    [],
  ],
  [
    "Sequential thinking",
    "Structured reasoning tools. Requires Node.js.",
    "sequential-thinking",
    [],
  ],
];
function field(id, label, value = "") {
  return (
    "<label>" +
    label +
    '<input id="' +
    id +
    '" value="' +
    esc(value) +
    '"></label>'
  );
}
const navPaths = [
  "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
  "M3 4h18v13H3zM8 21h8M12 17v4",
  "M12 2 3 7v10l9 5 9-5V7zM3 7l9 5 9-5M12 12v10",
  "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M16 8l-2.5 5.5L8 16l2.5-5.5z",
  "M3 7h4m5 0h9M3 17h9m5 0h4M12 7a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0M17 17a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0",
  "M10 4Q10 11 3 12Q10 13 10 20Q11 13 18 12Q11 11 10 4ZM19 2v5m-2.5-2.5h5",
  "M2 12h5l3-8 4 16 3-8h5",
  "M3 7l9-5 9 5-9 5zM3 12l9 5 9-5M3 17l9 5 9-5",
  "M3 7h18l-4-4M21 17H3l4 4",
  "M3 12a9 9 0 1 0 9-9v9zM16 3a9 9 0 0 1 5 5h-5z",
  "M3 4v6h6M3 10a9 9 0 1 1 1 7M12 7v5l4 2",
  "M12 2 4 5v6q0 7 8 11 8-4 8-11V5zM9 12l2 2 4-4",
  "M12 15V2m-4 4 4-4 4 4M6 10H3v11h18V10h-3",
];
function navIcon(i) {
  return `<svg aria-hidden="true" width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="${navPaths[i]}"/></svg>`;
}
function render() {
  scanSerial++;
  usageResult = null;
  const links = (ids) =>
    ids
      .map(
        (i) =>
          `<button style="width:100%" class="${page === i ? "active" : ""}" onclick="nav(${i})">${navIcon(i)}${pages[i]}</button>`,
      )
      .join("");
  const tools = [1, 8, 9, 11, 10, 12, 5];
  $("nav").innerHTML =
    links([0, 2, 3, 7, 6]) +
    `<details ${tools.includes(page) ? "open" : ""}><summary>More tools</summary>${links(tools)}</details>` +
    links([4]);
  const { rows, targets, issues, prefs, backups } = db;
  let html =
    '<header><div class="grow"><h1>' +
    pages[page] +
    "</h1><small>" +
    [
      "Your local workspace",
      "Global and project configurations",
      "Expand plugins to see bundled components, or filter by type to browse them individually.",
      "Local marketplaces and MCP starter servers",
      "Local preferences and recovery",
      "Review activity and remove unused extensions in one batch.",
    ].concat(subtitles)[page] +
    '</small></div><button onclick="refresh()">↻ Refresh</button>' +
    ([0, 2, 3].includes(page)
      ? '<button class="primary" onclick="addExtension()">＋ Add extension</button>'
      : "") +
    "</header>";
  if (page >= 6) html += controlView();
  if (page === 5) html += cleanupView();
  if (!page) {
    const count = issues.length + db.findings.length;
    const total = rows.filter((r) => !bundled(r)).length;
    html += `<div class="sweep banner"><div class="grow"><h2>${count ? count + " item" + (count === 1 ? "" : "s") + " to review" : "No issues found"}</h2><p>${targets.slice(0, 3).filter((t) => t.found).length} of 3 agents detected · ${total} extension${total === 1 ? "" : "s"}</p></div><button onclick="nav(6)">View health →</button></div>
    <div class="line agents"><h2 class="grow">Your agents</h2><button onclick="nav(1)">All configurations →</button></div>
    <section>${targets.slice(0, 3).map(harness).join("")}</section>`;
  }
  if (page === 1)
    html +=
      issues.map((v) => '<p class="warn">' + esc(v) + "</p>").join("") +
      "<section>" +
      targets.map(harness).join("") +
      "</section>";
  if (page === 2)
    html +=
      '<div class="line"><input class="grow" id="q" placeholder="Search extensions" oninput="inventory()">' +
      select(
        "target",
        "All harnesses",
        targets.map((t) => [t.id, t.name + " · " + t.scope]),
      ) +
      '<input type="hidden" id="kind" value="">' +
      select(
        "status",
        "All statuses",
        ["Configured", "Enabled", "Disabled", "Unknown"].map((k) => [k, k]),
      ) +
      '</div><div class="line" id="types" style="margin-top:16px;font-size:12px"></div><section id="list"></section>';
  if (page === 3)
    html +=
      '<input placeholder="Search catalogue" oninput="searchCatalog(this.value)"><h2>MCP servers</h2><p>Source · github.com/modelcontextprotocol/servers<br>Runs through npx with your user permissions. No API key required.</p><section id="list"></section><h2>Claude Code marketplace</h2><p>From your local marketplace cache. Plugins run with your permissions and may require additional tools or credentials.</p><section id="market"></section>';
  if (page === 4)
    html +=
      '<section class="box"><b>Global configuration file overrides</b>' +
      ["codex", "claude", "cursor"]
        .map((k, i) => field(k, targets[i].name, prefs[k]))
        .join("") +
      '<label>Project directories · one absolute path per line<textarea id="projects">' +
      esc((prefs.projects || []).join("\n")) +
      '</textarea></label><button onclick="save()">Save paths</button></section><h2>Backups</h2><p>Private local copies include credentials. Restoring replaces entire files.</p><section>' +
      (backups
        .map(
          (k, i) =>
            `<div class="row"><div class="grow">${esc(k)}</div><button onclick="restore(${i})">Restore</button></div>`,
        )
        .join("") || '<div class="empty">No changes yet</div>') +
      "</section>";
  $("main").innerHTML = html;
  if (page === 2) {
    $("#target").value = filter;
    inventory();
  }
  if (page === 3) searchCatalog("");
  if (page === 10) loadHistory();
  if (page === 8) syncMatrix();
}
function searchCatalog(q) {
  $("#market").innerHTML =
    db.catalogue
      .map((item, i) =>
        [item.name, item.kind, item.desc]
          .join(" ")
          .toLowerCase()
          .includes(q.toLowerCase())
          ? `<div class="row"><em>${item.kind}</em><div class="grow"><b>${esc(item.name)}</b><small>${esc(item.desc)} · ${esc(item.source)}</small></div><button onclick="pluginForm(${i})">Configure</button></div>`
          : "",
      )
      .join("") || '<p class="empty">No matching marketplace listings.</p>';

  $("#list").innerHTML = catalog
    .map(([name, d], i) =>
      name.toLowerCase().includes(q.toLowerCase())
        ? `<div class="row"><div class="grow"><b>${name}</b><small>${d}</small></div><button onclick="preset(${i})">Configure</button></div>`
        : "",
    )
    .join("");
}
function preset(i) {
  let [, , name, args] = catalog[i];
  form(name, {
    command: "npx",
    args: ["-y", "@modelcontextprotocol/server-" + name, ...args],
  });
}
async function save() {
  db = await api("settings", {
    ...Object.fromEntries(
      ["codex", "claude", "cursor"].map((k) => [k, $("#" + k).value.trim()]),
    ),
    projects: $("#projects")
      .value.split("\n")
      .map((p) => p.trim())
      .filter(Boolean),
  });
  nav(4);
  toast("Paths saved");
}
async function restore(i) {
  preview(await api("restore", db.backups[i]));
}
function preview(p, summary = "") {
  popup(
    p.label,
    "<pre>" +
      esc(
        p.command
          ? "Run in " +
              p.cwd +
              "\n" +
              p.command +
              "\n\nThis affects the entire plugin and its bundled components. Only settings and registry files are backed up. CLI downloads, caches and other side effects cannot be rolled back automatically."
          : p.warning || summary,
      ) +
      "</pre>" +
      p.files
        .map(
          (f, i) =>
            "<p>" +
            esc(f) +
            (p.command
              ? ""
              : ' <button class="diff" data-file="' +
                i +
                '">Reveal diff</button></p>'),
        )
        .join("") +
      '<p class="warn">Diffs can reveal credentials. A local backup will be saved first. Harnesses may run configured software on startup. Only approve trusted extensions.</p>',
    "Apply changes",
    async () => {
      $("#go").disabled = true;
      $("#error").textContent = "Applying changes…";
      db = await api("apply", p.token);
      modal.close();
      render();
      toast("Changes saved");
    },
  );
  modal.querySelectorAll(".diff").forEach(
    (b) =>
      (b.onclick = async () => {
        const diff = await api("diff", {
          token: p.token,
          path: p.files[b.dataset.file],
        });
        const pre = document.createElement("pre");
        pre.textContent = diff || "No text changes";
        b.replaceWith(pre);
      }),
  );
}
async function manage(i, action) {
  const r = db.rows[i];
  if (action === "remove")
    return confirmRemoval(
      r,
      await api("plan", { action, ids: [r.id], name: r.name, server: "{}" }),
    );
  if (action === "test") {
    const s = await api("copy", r);
    return popup(
      "Test " + r.name,
      '<p class="warn">This will ' +
        (s.command
          ? "execute this local command with your account permissions"
          : "contact this endpoint with configured headers") +
        " and request its tools.</p><pre>" +
        esc(
          s.command ? JSON.stringify([s.command, ...(s.args || [])]) : s.url,
        ) +
        "</pre>",
      "Run test",
      async () => {
        $("#go").disabled = true;
        $("#error").textContent = "Connecting…";
        const tools = await api("test", r);
        await refresh();
        popup(
          "Connected · " + tools.length + " tools",
          "<pre>" + esc(tools.join("\n")) + "</pre>",
        );
      },
    );
  }
  form(r.name, await api(action, r), action === "edit" ? r.id : null);
}
function form(name = "", s = {}, id = null) {
  const edit = id !== null;
  popup(
    edit ? "Edit MCP server" : "Add MCP server",
    field("name", "Server name", name) +
      '<select id="mode" onchange="transport()"><option>Local command</option><option>Remote HTTP</option></select><div id="local">' +
      field("cmd", "Command", s.command) +
      field("args", "Arguments · JSON array", JSON.stringify(s.args || [])) +
      '</div><div id="remote">' +
      field("url", "Server URL", s.url) +
      '</div><label id="vars"></label><textarea id="env">' +
      esc(JSON.stringify(s.headers || s.env || {})) +
      "</textarea><b>Destinations</b>" +
      db.targets
        .filter((t) => t.valid && (!edit || t.id === id))
        .map(
          (t) =>
            `<label><input type="checkbox" value="${t.id}" ${edit ? "checked disabled" : ""}> ${t.name} · ${esc(t.scope)}</label>`,
        )
        .join(""),
    "Review changes",
    async () => {
      const ids = Array.from(
        modal.querySelectorAll(":checked[type=checkbox]"),
        (x) => x.value,
      );
      try {
        const v = JSON.parse($("#env").value),
          server = $("#mode").selectedIndex
            ? { url: $("#url").value, headers: v }
            : {
                command: $("#cmd").value,
                args: JSON.parse($("#args").value),
                env: v,
              };
        if (!Object.keys(v).length && !Array.isArray(v)) {
          delete server.env;
          delete server.headers;
        }
        preview(
          await api("plan", {
            ids,
            name: $("#name").value.trim(),
            server: JSON.stringify(server),
            action: edit ? "edit" : "install",
          }),
          server.command
            ? JSON.stringify([server.command, ...server.args]) +
                "\nEnvironment keys: " +
                Object.keys(v).join(", ")
            : server.url + "\nHeaders: " + Object.keys(v).join(", "),
        );
      } catch (e) {
        if (e instanceof SyntaxError || e instanceof TypeError)
          $("#error").textContent = "Check arguments and JSON values.";
      }
    },
  );
  $("#name").disabled = $("#mode").disabled = edit;
  $("#mode").selectedIndex = s.url ? 1 : 0;
  transport();
}
function transport() {
  const remote = $("#mode").selectedIndex;
  $("#local").hidden = !!remote;
  $("#remote").hidden = !remote;
  $("#vars").textContent =
    (remote ? "HTTP headers" : "Environment variables") + " · JSON object";
}
window.addEventListener("pywebviewready", refresh);

function actions(r, j) {
  const codex = db.targets[r.id].name === "Codex";
  const toggle = r.status === "Disabled" ? "Enable" : "Disable";
  const buttons = (list, fn) =>
    list
      .map(
        (a) =>
          `<button class="${a === "Remove" ? "remove" : ""}" onclick="${fn}(${j},'${a.toLowerCase()}')">${a}</button>`,
      )
      .join("");
  if (r.owner) {
    if (r.kind !== "Plugin") return buttons(["Manage plugin"], "extension");
    if (!["user", "local", "project"].includes(r.pluginScope || "user"))
      return "";
    return buttons(
      codex
        ? [toggle, ...(r.id === "0" ? ["Remove"] : [])]
        : [toggle, "Update", "Remove"],
      "extension",
    );
  }
  if (r.kind === "MCP")
    return (
      buttons(["Edit", "Copy", "Test", "Remove"], "manage") +
      (codex ? buttons([toggle], "extension") : "")
    );
  if (r.standalone)
    return buttons(
      r.kind === "Hook"
        ? ["Edit", "Remove"]
        : r.kind === "Skill"
          ? ["Edit", "Copy", "Remove"]
          : ["Edit", "Remove"],
      "extension",
    );
  return "";
}
function addExtension() {
  popup(
    "Add extension",
    '<p>Choose what to install.</p><div class="line"><button onclick="form()">MCP server</button><button onclick="skillForm()">Skill folder</button><button onclick="createFile()">New file</button><button onclick="pluginForm()">Native plugin / LSP</button></div><p>Browse Discover to choose from cached marketplace listings.</p>',
  );
}
function skillForm(index) {
  const source =
    index === undefined
      ? field("source", "Absolute path to a local skill folder or SKILL.md")
      : "<p>" + esc(db.rows[index].path) + "</p>";
  popup(
    "Install skill",
    source +
      "<p>Copies the entire folder, including scripts. Check compatibility before installing. Codex uses .agents/skills.</p>" +
      db.targets
        .map(
          (t) =>
            `<label><input type="checkbox" class="dest" value="${t.id}"> ${t.name} · ${esc(t.scope)}</label>`,
        )
        .join("") +
      '<label><input id="replace" type="checkbox"> Replace existing skill folders, including files absent from the source</label>',
    "Review changes",
    async () => {
      const ids = Array.from(
        modal.querySelectorAll(".dest:checked"),
        (x) => x.value,
      );
      preview(
        await api("extension", {
          index,
          action: index === undefined ? "skill" : "copy",
          source: $("#source")?.value.trim(),
          ids,
          replace: $("#replace").checked,
        }),
        "Review every affected file, including scripts.",
      );
    },
  );
}
function pluginForm(i) {
  const listing = db.catalogue[i];
  const opts = db.targets.filter(
    (t) => t.name === "Claude Code" || (!listing && t.id === "0"),
  );
  popup(
    "Install native plugin",
    field("plugin", "Plugin ID · name@marketplace", listing?.name || "") +
      '<select id="destination">' +
      opts
        .map(
          (t) => `<option value="${t.id}">${t.name} · ${esc(t.scope)}</option>`,
        )
        .join("") +
      "</select><p>Uses the selected harness CLI and its configured marketplaces. Language server plugins may require a separate language server executable.</p>",
    "Review command",
    async () =>
      preview(
        await api("extension", {
          id: $("#destination").value,
          name: $("#plugin").value.trim(),
          action: "install",
        }),
      ),
  );
}
async function extension(index, action) {
  const row = db.rows[index];
  if (action === "manage plugin") {
    const parent = db.rows.findIndex(
      (r) =>
        r.id === row.id &&
        r.kind === "Plugin" &&
        r.name === row.owner &&
        r.pluginScope === row.pluginScope,
    );
    if (parent < 0) return toast("Refresh to locate the owning plugin");
    const items = db.rows.filter(
      (r) =>
        r.owner === row.owner &&
        r.id === row.id &&
        r.kind !== "Plugin" &&
        r.pluginScope === row.pluginScope,
    );
    return popup(
      row.owner,
      '<p>Changes affect all components listed here. Removing the plugin leaves separately installed language servers in place.</p><div class="line">' +
        actions(db.rows[parent], parent) +
        "</div><section>" +
        items
          .map(
            (r) =>
              '<div class="row"><em>' +
              r.kind +
              "</em>" +
              esc(r.name) +
              "</div>",
          )
          .join("") +
        "</section>",
    );
  }
  if (action === "copy") return skillForm(index);
  if (action === "edit") {
    const original = await api("extension", { index, action: "view" });
    return popup(
      "Edit " + row.name,
      "<p>" +
        esc(row.path) +
        '</p><textarea id="document" style="height:42vh">' +
        esc(original) +
        "</textarea>",
      "Review changes",
      async () => {
        const text = $("#document").value;
        preview(
          await api("extension", { index, action, text, original }),
          text,
        );
      },
    );
  }
  const plan = await api("extension", { index, action });
  if (action === "remove") return confirmRemoval(row, plan);
  preview(plan);
}
function confirmRemoval(r, plan) {
  const t = db.targets[r.id];
  const plugin = r.kind === "Plugin";
  const kids = plugin ? childrenOf(r) : [];
  const noun =
    { MCP: "MCP server", Hook: "hook event" }[r.kind] || r.kind.toLowerCase();
  const impact = plugin
    ? "This uninstalls the entire plugin and all its bundled components. Separately installed language servers and standalone MCP entries stay in place."
    : r.kind === "Skill"
      ? "All files in this skill folder will be removed, including scripts. Other tools using this folder will lose access."
      : r.kind === "Hook"
        ? "All rules for this event in the selected configuration will be removed."
        : r.kind === "MCP"
          ? "Only this server entry will be removed from the selected configuration. The server software stays installed."
          : "The selected extension file will be deleted.";
  const backup = plugin
    ? "Hub saves a settings and registry snapshot. Restoring plugin files may require reinstalling the plugin."
    : "Hub will back up the affected files before removal. You can restore them in Settings.";
  const files = plan.files.map((f) => "<small>" + esc(f) + "</small>").join("");
  const scope =
    t.name + " · " + t.scope + (r.pluginScope ? " · " + r.pluginScope : "");
  popup(
    "Remove " + noun + "?",
    `<div class="removal"><b>${esc(r.name)}</b><small>${esc(scope)}</small></div><p>${impact}</p>
 ${kids.length ? `<details><summary>${kids.length} affected components</summary>${componentList(kids)}</details>` : ""}
 ${plan.command ? "<pre>" + esc(plan.command) + "</pre><small>Run in " + esc(plan.cwd) + "</small>" : ""}
 <details open><summary>${plugin ? "Configuration snapshot" : "Affected files"} (${plan.files.length})</summary><div class="paths">${files}</div></details><p>${backup}</p>`,
    "Remove " + noun,
    async () => {
      const go = $("#go"),
        cancel = $("dialog footer button");
      go.disabled = cancel.disabled = true;
      modal.oncancel = (event) => event.preventDefault();
      $("#error").textContent = "Removing…";
      const filters =
        page === 2
          ? ["target", "kind", "status", "q"].map((id) => [
              id,
              $("#" + id).value,
            ])
          : [];
      try {
        db = await api("apply", plan.token);
        modal.close();
        render();
        if (filters.length) {
          for (const [id, value] of filters) $("#" + id).value = value;
          inventory();
        }
        toast(r.name + " removed");
      } finally {
        modal.oncancel = null;
        cancel.disabled = false;
      }
    },
  );
  $("#go").className = "danger";
  const cancel = $("dialog footer button");
  cancel.textContent = "Cancel";
  cancel.focus();
  modal.scrollTop = 0;
}
function createFile() {
  popup(
    "Create an extension",
    '<select id="fileKind" onchange="fileTargets()"><option>Skill</option><option>Command</option><option>Agent</option><option>Rule</option><option>Hook</option></select> <select id="fileTarget"></select>' +
      field("fileName", "Name · lowercase letters, digits and hyphens") +
      '<label>Complete Markdown including any required front matter<textarea id="fileBody" style="height:32vh"></textarea></label>',
    "Review changes",
    async () => {
      const text = $("#fileBody").value;
      preview(
        await api("extension", {
          action: "create",
          kind: $("#fileKind").value,
          name: $("#fileName").value,
          id: $("#fileTarget").value,
          text,
        }),
        text,
      );
    },
  );
  fileTargets();
}
function fileTargets() {
  const kind = $("#fileKind").value;
  $("#fileBody").parentElement.firstChild.textContent =
    kind === "Hook"
      ? "JSON array of rules for this event. Hooks can execute commands automatically."
      : "Complete Markdown including required front matter";
  $("#fileName").parentElement.firstChild.textContent =
    kind === "Hook"
      ? "Exact event name for this harness"
      : "Name · lowercase letters, digits and hyphens";
  $("#fileTarget").innerHTML = db.targets
    .filter(
      (t) =>
        kind === "Skill" ||
        kind === "Hook" ||
        t.name === "Cursor" ||
        (kind !== "Rule" && t.name === "Claude Code"),
    )
    .map((t) => `<option value="${t.id}">${t.name} · ${esc(t.scope)}</option>`)
    .join("");
}

let usageResult = null,
  days = 30,
  scanSerial = 0;
function cleanupView() {
  return `<div class="sweep"><div class="eyeline">LOCAL ACTIVITY</div>
 <h2>Find inactive extensions</h2>
 <p>Check standalone skills and MCP servers against recorded tool calls. Bundled components stay with their plugins.</p>
 <div class="line"><label for="days">No recorded use for</label><input type="number" min="1" max="3650" id="days" value="${days}" oninput="resetScan()"><span>days</span>
 <button class="primary" id="runScan" onclick="runScan()">Scan activity</button></div>
 <div class="line shortcuts">${[7, 30, 60, 90, 180].map((n) => `<button onclick="$('#days').value=${n};resetScan()">${n} days</button>`).join("")}</div></div>
 <div id="results"><section class="empty"><b>Review before you remove</b><p>Choose a time window to scan local session history. The scan reads tool events on this Mac only. No chat content is saved by Hub.</p><small>Missing or incomplete history, ambiguous names and undated activity stay protected.</small></section></div>`;
}
function resetScan() {
  scanSerial++;
  usageResult = null;
  $("#results").innerHTML = "";
  $("#runScan").disabled = false;
  $("#runScan").textContent = "Scan activity";
}
async function runScan() {
  const n = Number($("#days").value);
  if (!Number.isInteger(n) || n < 1 || n > 3650)
    return toast("Enter 1 to 3650 whole days.");
  days = n;
  const serial = ++scanSerial;
  $("#runScan").disabled = true;
  $("#runScan").textContent = "Scanning…";
  $("#results").innerHTML = "<p>Reading local tool events…</p>";
  try {
    const result = await api("usage", days);
    if (serial !== scanSerial || page !== 5) return;
    usageResult = result;
    const eligible = result.items
      .filter((r) => !r.reason)
      .sort((a, b) => b.age - a.age);
    const kept = result.items.filter((r) => r.reason);
    const renderItem = (item) => {
      const r = db.rows[item.index],
        t = db.targets[r.id];
      return `<label class="row checkrow">${!item.reason ? `<input type="checkbox" checked class="pick" value="${item.index}" onchange="countPicks()">` : ""}<em class="type t${r.kind}">${r.kind}</em><div class="grow"><b>${esc(r.name)}</b><small>${t.name} · ${esc(t.scope)}</small></div><div class="last">${item.reason || item.age + " days ago"}<small>${item.last ? "Last seen " + new Date(item.last * 1000).toLocaleDateString() : ""}</small></div></label>`;
    };
    $("#results").innerHTML =
      `<div class="resultbar"><div class="grow"><h2>${eligible.length} eligible · ${kept.length} protected</h2><small>${result.scanned} local session files checked</small></div>${eligible.length ? '<button onclick="togglePicks()" id="selectAll">Clear all</button><button class="primary" id="review" onclick="reviewCleanup()">Review removal</button>' : ""}</div>
 <p>History can be incomplete. Last seen means the latest recognized call in the files available on this Mac.</p>
 ${eligible.length ? "<section>" + eligible.map(renderItem).join("") + "</section>" : '<section class="empty"><b>No confirmed matches</b><p>Cleanup requires a dated use older than the selected window. Extensions without a recorded use stay installed.</p></section>'}
 ${kept.length ? `<details class="kept" ${eligible.length ? "" : "open"}><summary>Protected items (${kept.length})</summary><section>${kept.map(renderItem).join("")}</section></details>` : ""}`;
    if (eligible.length) countPicks();
  } catch {
    if (serial === scanSerial && page === 5)
      $("#results").textContent = "Scan unavailable. Refresh and try again.";
  } finally {
    if (serial === scanSerial && page === 5) {
      $("#runScan").disabled = false;
      $("#runScan").textContent = "Scan again";
    }
  }
}
function picks() {
  return Array.from(document.querySelectorAll(".pick:checked"), (el) =>
    Number(el.value),
  );
}
function countPicks() {
  const n = picks().length;
  $("#review").disabled = !n;
  $("#review").textContent = "Review removal (" + n + ")";
  $("#selectAll").textContent = n ? "Clear all" : "Select all";
}
function togglePicks() {
  const checked = !picks().length;
  document.querySelectorAll(".pick").forEach((el) => (el.checked = checked));
  countPicks();
}
async function reviewCleanup() {
  const indices = picks(),
    current = usageResult;
  const plan = await api("cleanup", { token: current.token, indices });
  if (page !== 5 || current !== usageResult) return;
  const names = indices
    .map((i) => {
      const r = db.rows[i],
        t = db.targets[r.id];
      return `<div class="row"><em class="type t${r.kind}">${r.kind}</em><div class="grow"><b>${esc(r.name)}</b><small>${t.name} · ${esc(t.scope)}</small></div></div>`;
    })
    .join("");
  popup(
    "Remove " +
      indices.length +
      " extension" +
      (indices.length === 1 ? "" : "s") +
      "?",
    `<p>Last recorded use at least ${current.days} days ago. Review the selected scopes.</p><section>${names}</section>
 <p class="warn">This removes entire skill folders, including scripts, and selected MCP configuration entries. Shared folders can affect other tools. A single backup will be available in Settings.</p>
 <details><summary>${plan.files.length} affected files</summary>${plan.files.map((f) => "<small>" + esc(f) + "</small>").join("")}</details>`,
    "Remove selected",
    async () => {
      const button = $("#go"),
        cancel = $("dialog footer button");
      button.disabled = cancel.disabled = true;
      modal.oncancel = (event) => event.preventDefault();
      $("#error").textContent = "Rechecking usage and saving a backup…";
      try {
        db = await api("apply", plan.token);
        modal.close();
        render();
        $("#results").innerHTML =
          `<section class="empty"><b>Removed ${indices.length} extension${indices.length === 1 ? "" : "s"}</b><p>Restore the batch from your latest backup.</p><button onclick="restore(0)">Review restore</button></section>`;
      } finally {
        modal.oncancel = null;
        cancel.disabled = false;
      }
    },
  );
  $("#go").className = "danger";
  const cancel = $("dialog footer button");
  cancel.textContent = "Cancel";
  cancel.focus();
  modal.scrollTop = 0;
}
