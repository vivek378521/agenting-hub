const subtitles = [
  "Local checks · test trusted MCP connections individually",
  "Save and switch sets of MCP servers across destinations",
  "Copy compatible MCP settings across agents",
  "Estimated footprint by configuration · no session data",
  "Local snapshots and changes since the last backup",
  "Review configured access and extension sources",
  "Move portable npm server recipes between workspaces",
];
const mcp = () => db.rows.filter((r) => r.kind === "MCP" && !r.owner);
const targetName = (t) => esc(t.name + " · " + t.scope);
const destinations = (cls, skip) =>
  db.targets
    .filter((t) => t.valid && t.id !== skip)
    .map(
      (t) =>
        `<label><input class="${cls}" type="checkbox" value="${t.id}"> ${targetName(t)}</label>`,
    )
    .join("");
const checked = (cls) =>
  Array.from(
    document.querySelectorAll("." + cls + ":checked"),
    (el) => el.value,
  );
const none = (message) => '<p class="empty">' + message + "</p>";
function controlView() {
  switch (page) {
    case 6:
      return (
        db.issues
          .map((msg) => '<p class="warn">' + esc(msg) + "</p>")
          .join("") +
        (db.findings
          .map(
            (f) =>
              `<section class="finding"><b>${esc(f.message)}</b>${(f.related || [f.index]).map((j) => row(db.rows[j])).join("")}</section>`,
          )
          .join("") || none("No additional findings from static checks.")) +
        "<h2>Connection tests</h2><section>" +
        (mcp().map(row).join("") || none("No standalone servers")) +
        "</section>"
      );
    case 7:
      return (
        `<div class="sweep banner"><div class="grow"><h2>Capture your setup</h2><p>Keep a full set or pick a smaller one. Snapshots stay in your login Keychain.</p></div><button onclick="profileForm()">New profile</button></div><section>` +
        db.profiles
          .map(
            (p, i) =>
              `<div class="row"><div class="grow"><b>${esc(p.name)} · ${p.count} servers</b><small>At capture · ~${p.tokens ?? 0} MCP schema tokens · ${p.unknown ?? p.count} unknown</small>${p.paths.map((path) => "<small>" + esc(path) + "</small>").join("")}</div><button onclick="profileAction(${i},'activate')">Review switch</button><button onclick="deleteProfile(${i})">Delete</button></div>`,
          )
          .join("") +
        "</section>"
      );
    case 8:
      return `<section class="box"><b>Source</b> <select id="sourceAgent" onchange="syncMatrix()">${db.targets
        .filter((t) => t.valid)
        .map((t) => `<option value="${t.id}">${targetName(t)}</option>`)
        .join("")}</select><div id="matrix"></div></section>`;
    case 9:
      return contextView();
    case 10:
      return '<div id="timeline">Reading snapshots…</div>';
    case 11:
      return (
        "<p>These are configuration hints. Commands and hooks can access other resources with your account permissions.</p><section>" +
        (db.rows
          .filter((r) => ["MCP", "Plugin", "Hook", "LSP"].includes(r.kind))
          .map(
            (r) =>
              `<div class="finding"><small>${esc((r.access || [r.owner ? "Provided by " + r.owner : r.kind === "Hook" ? "Automatic execution possible" : "Check source"]).join(" · "))}</small><small>${esc(r.path)}</small>${row(r)}</div>`,
          )
          .join("") || none("No matching components")) +
        "</section>"
      );
    case 12:
      return `<section class="box"><h2>Export agenting.json</h2><p>Only plain npx -y @scope/package commands qualify. Review package and server names before sharing. Exact versions are preserved when present.</p>${
        mcp()
          .filter((r) => r.shareable)
          .map(
            (r) =>
              `<label><input type="checkbox" class="share" value="${db.rows.indexOf(r)}"> ${esc(r.name)} · ${targetName(db.targets[r.id])}</label>`,
          )
          .join("") || none("No eligible recipes")
      }<button onclick="exportSetup()">Generate JSON</button></section><section class="box"><h2>Import recipes</h2><input type="file" accept=".json" onchange="readSetup(this)"><textarea id="manifest" placeholder="Paste agenting.json"></textarea>${destinations("importTarget")}<p>npx may download and execute software on startup. Verify each package and version.</p><button onclick="importSetup()">Review import</button></section>`;
  }
}
async function readSetup(el) {
  if (el.files[0]) $("#manifest").value = await el.files[0].text();
}
async function exportSetup() {
  const items = checked("share").map((j) => [db.rows[j].id, db.rows[j].name]);
  const text = await api("export", items);
  popup(
    "agenting.json",
    '<textarea readonly id="recipe">' +
      esc(text) +
      '</textarea><button id="saveRecipe">Save file…</button>',
    "Copy JSON",
    () => {
      $("#recipe").select();
      if (document.execCommand("copy")) modal.close();
    },
  );
  $("#saveRecipe").onclick = async () => {
    if (await api("save_recipe", items)) modal.close();
  };
}
async function importSetup() {
  preview(
    await api("import", {
      text: $("#manifest").value,
      ids: checked("importTarget"),
    }),
  );
}
function profileForm(name = "", minimal = false) {
  popup(
    "Save profile",
    field("profileName", "Profile name", name) +
      "<p>Switching replaces the MCP list in each selected destination. An empty selection of servers clears that list. Other settings stay in place.</p><p id=savings></p>" +
      db.targets
        .filter((t) => t.valid)
        .map(
          (t) =>
            `<section class="box"><label><input class="scope" type="checkbox" value="${t.id}" ${mcp().some((r) => r.id === t.id) ? "checked" : ""}> <b>${targetName(t)}</b></label>${mcp()
              .filter((r) => r.id === t.id)
              .map(
                (r) =>
                  `<label><input class="server${t.id}" type="checkbox" value="${db.rows.indexOf(r)}" ${minimal ? "" : "checked"}> ${esc(r.name)}</label>`,
              )
              .join("")}</section>`,
        )
        .join(""),
    "Save to Keychain",
    async () => {
      db.profiles = await api("profile", {
        action: "save",
        name: $("#profileName").value,
        selection: Object.fromEntries(
          checked("scope").map((i) => [
            i,
            checked("server" + i).map((j) => db.rows[j].name),
          ]),
        ),
      });
      modal.close();
      nav(7);
    },
  );
  const savings = () => {
    const removed = checked("scope").flatMap((id) => {
      const included = checked("server" + id);
      return mcp().filter(
        (r) =>
          r.id === id &&
          r.status !== "Disabled" &&
          !included.includes(String(db.rows.indexOf(r))),
      );
    });
    $("#savings").textContent =
      removed.length +
      " active servers omitted · ~" +
      removed.reduce((n, r) => n + (r.tokens || 0), 0) +
      " measured schema tokens saved · " +
      removed.filter((r) => r.tokens == null).length +
      " unknown";
  };
  modal
    .querySelectorAll("input[type=checkbox]")
    .forEach((el) => (el.onchange = savings));
  savings();
}
function deleteProfile(i) {
  popup(
    "Delete " + db.profiles[i].name + "?",
    "<p>This removes the Keychain snapshot. Active configurations stay in place.</p>",
    "Delete",
    () => profileAction(i, "delete"),
  );
}
async function profileAction(i, action) {
  const result = await api("profile", { action, key: db.profiles[i].key });
  if (action === "activate") preview(result);
  else {
    db.profiles = result;
    modal.close();
    render();
  }
}
function syncMatrix() {
  const id = $("#sourceAgent").value;
  $("#matrix").innerHTML =
    "<h2>Servers</h2>" +
    (mcp()
      .filter((r) => r.id === id)
      .map(
        (r) =>
          `<label><input type="checkbox" class="syncSource" value="${db.rows.indexOf(r)}" ${r.portable ? "" : "disabled"}> ${esc(r.name)} · ${r.portable ? "also installed at " + mcp().filter((o) => o.id !== id && o.name === r.name).length + " destinations" : "agent-specific or disabled"}</label>`,
      )
      .join("") || none("No standalone servers")) +
    "<h2>Destinations</h2>" +
    destinations("syncDest", id) +
    '<p>Matching entries will be replaced, including credentials. Other servers stay in place. Disabled or agent-specific entries are protected.</p><button class="primary" onclick="reviewSync()">Review sync</button>';
}
async function reviewSync() {
  preview(
    await api("sync", {
      items: checked("syncSource").map((j) => [
        db.rows[j].id,
        db.rows[j].name,
        checked("syncDest"),
      ]),
    }),
  );
}
function contextView() {
  return (
    "<p>Rough estimate at four characters per token. Includes detected instruction files, indexed skill summaries and tool schemas from successful tests this session. Actual loading varies by agent. Skill bodies and untested tools are excluded.</p><button onclick=\"profileForm('Minimal',true)\">Build a lean profile</button>" +
    db.targets
      .map((t) => {
        const rows = db.rows
          .filter(
            (r) =>
              r.id === t.id &&
              r.status !== "Disabled" &&
              ["Skill", "MCP"].includes(r.kind),
          )
          .sort((a, b) => (b.tokens || 0) - (a.tokens || 0));
        const total = rows.reduce(
          (s, r) => s + (r.tokens || 0),
          t.instructions || 0,
        );
        const bar = (name, n) =>
          `<div class="row"><span class="grow">${esc(name)}</span><meter max="${total || 1}" value="${n || 0}"></meter>${n == null ? "Unknown" : n.toLocaleString()}</div>`;
        return `<details class="box"><summary>${targetName(t)} · ~${total.toLocaleString()} tokens · ${rows.filter((r) => r.tokens == null).length} unknown</summary>${t.instructionPath ? bar(t.instructionPath, t.instructions) : ""}${rows.map((r) => bar(r.kind + " · " + r.name, r.tokens)).join("")}<button onclick="nav(2,'${t.id}')">Manage extensions</button></details>`;
      })
      .join("")
  );
}
async function loadHistory() {
  const events = await api("history", db.backups);
  if (page !== 10) return;
  $("#timeline").innerHTML =
    events
      .map(
        (e) =>
          `<section class="box"><small>${esc(e.key.slice(0, 15).replace(/(....)(..)(..)-(..)(..)(..)/, "$1-$2-$3 · $4:$5:$6"))}</small><h2>${esc(e.label)}</h2>${e.files.map((f) => "<p>" + esc(f) + "</p>").join("")}${e.native ? "<p>Registry only. CLI side effects remain.</p>" : ""}<button onclick="restore(${db.backups.indexOf(e.key)})">Compare & restore</button></section>`,
      )
      .join("") || none("No snapshots yet");
}

function askHub() {
  popup(
    "Ask your Hub",
    '<input id="ask" placeholder="Find a command or ask about this Mac…" oninput="answers()" autocomplete="off"><p>Local keyword search · use ↑ ↓ and Return</p><div id="answers"></div>',
  );
  $("#ask").focus();
  answers();
}
function answers() {
  const q = $("#ask").value.trim().toLowerCase();
  const commands = pages.map((name, i) => [name, () => nav(i)]);
  commands.push(
    ["Add extension", addExtension],
    ["Refresh inventory", refresh],
    ["Create minimal profile", () => profileForm("Minimal", true)],
  );
  for (const [i, p] of db.profiles.entries())
    commands.push(["Activate " + p.name, () => profileAction(i, "activate")]);
  const results = commands.filter(([name]) => name.toLowerCase().includes(q));
  let response = "";
  const matches = db.targets
    .slice(0, 3)
    .filter((t) => q.includes(t.name.split(" ")[0].toLowerCase()));
  if (
    /sync|match|copy/.test(q) &&
    matches.length === 2 &&
    matches.every((t) => t.valid)
  ) {
    const [from, to] = matches.sort(
      (a, b) =>
        q.indexOf(a.name.split(" ")[0].toLowerCase()) -
        q.indexOf(b.name.split(" ")[0].toLowerCase()),
    );
    const [src, dst] = /match/.test(q) ? [to, from] : [from, to];
    results.unshift([
      "Prepare " + src.name + " → " + dst.name + " · Global",
      () => {
        nav(8);
        $("#sourceAgent").value = src.id;
        syncMatrix();
        document
          .querySelectorAll(".syncSource:enabled")
          .forEach((c) => (c.checked = true));
        document.querySelector('.syncDest[value="' + dst.id + '"]').checked =
          true;
      },
    ]);
  } else if (/heavy|context|token|expensive/.test(q)) {
    const sorted = db.rows
      .filter(
        (r) =>
          r.tokens &&
          r.status !== "Disabled" &&
          (!matches.length ||
            matches.some((t) => db.targets[r.id].name === t.name)),
      )
      .sort((a, b) => b.tokens - a.tokens);
    response = sorted.length
      ? "Largest measured components · " +
        sorted
          .slice(0, 4)
          .map((r) => r.name + " (~" + r.tokens + ")")
          .join(", ")
      : "No measured components yet. Test trusted servers to estimate tool definitions.";
    results.unshift(["Inspect footprint", () => nav(9)]);
  } else if (/duplicat|overlap|same|broken|health|issue/.test(q)) {
    response =
      db.findings.length +
      " static findings. " +
      db.findings
        .slice(0, 3)
        .map((f) => db.rows[f.index].name + " · " + f.message)
        .join(" / ");
    results.unshift(["Review findings", () => nav(6)]);
  } else if (/chang|yesterday|undo|restore/.test(q)) {
    response = db.backups.length + " local snapshots available.";
    results.unshift(["Compare changes", () => nav(10)]);
  } else if (/minimal|lean|profile/.test(q))
    results.unshift([
      "Choose servers for a lean profile",
      () => profileForm("Minimal", true),
    ]);
  if (q)
    db.rows
      .filter((r) => r.name.toLowerCase().includes(q))
      .slice(0, 8)
      .forEach((r) =>
        results.push([
          r.name + " · " + db.targets[r.id].name,
          () => {
            nav(2, r.id);
            $("#q").value = r.name;
            inventory();
          },
        ]),
      );
  $("#answers").innerHTML =
    (response ? "<p>" + esc(response) + "</p>" : "") +
    (results.map(([name]) => "<button>" + esc(name) + "</button>").join("") ||
      none("Try “What changed?” or “Sync Codex to Cursor”"));
  const buttons = Array.from($("#answers").querySelectorAll("button"));
  let cursor = 0;
  buttons.forEach((b, i) => {
    b.onclick = () => {
      modal.close();
      results[i][1]();
    };
    b.classList.toggle("chosen", i === 0);
  });
  $("#ask").onkeydown = (e) => {
    if (!buttons.length) return;
    if (e.key === "Enter") buttons[cursor].click();
    if (["ArrowUp", "ArrowDown"].includes(e.key)) {
      e.preventDefault();
      buttons[cursor].classList.remove("chosen");
      cursor =
        (cursor + (e.key === "ArrowUp" ? -1 : 1) + buttons.length) %
        buttons.length;
      buttons[cursor].classList.add("chosen");
      buttons[cursor].scrollIntoView({ block: "nearest" });
    }
  };
}
window.addEventListener("keydown", (e) => {
  if (
    db &&
    !modal.open &&
    (e.metaKey || e.ctrlKey) &&
    e.key.toLowerCase() === "k"
  ) {
    e.preventDefault();
    askHub();
  }
});
