"use strict";

const INSTALL_COMMANDS = {
  pipx: "pipx install bldrx",
  uv: "uv tool install bldrx",
  pip: "pip install bldrx",
};

const WORKBENCH_SCENES = {
  inject: {
    exitCode: "EXIT 0",
    exitClass: "exit-ok",
    command: "bldrx inject --templates ci-python,github,agents --license MIT",
    note: "Stages rendered files in a sibling temp dir, snapshots backups, and swaps atomically.",
    output: `$ bldrx inject --templates ci-python,github,agents --license MIT
  PLAN     8 file(s) staged  [merge_mode=overwrite]
  CREATE   .github/workflows/ci.yml        (ci-python)
  CREATE   .github/CODEOWNERS              (github)
  CREATE   .github/ISSUE_TEMPLATE/bug_report.yml
  CREATE   .github/PULL_REQUEST_TEMPLATE.md
  CREATE   .github/dependabot.yml
  CREATE   SECURITY.md                     (github)
  CREATE   AGENTS.md                       (agents)
  CREATE   LICENSE                         (SPDX: MIT)
  LOCK     .bldrx.lock.json updated        (sha256 verified)
  DONE     8 file(s) committed cleanly`,
  },
  preview: {
    exitCode: "EXIT 0",
    exitClass: "exit-ok",
    command: "bldrx preview --templates docker --diff",
    note: "Dry-run planner computes exact unified diffs without touching the working tree.",
    output: `$ bldrx preview --templates docker --diff
  PLAN     2 file(s)  [dry-run: no writes performed]
  CREATE   .dockerignore
  UPDATE   Dockerfile  (merge_mode=overwrite)

--- a/Dockerfile
+++ b/Dockerfile
@@ -8,4 +8,5 @@
 WORKDIR /app
 COPY --from=builder /install /usr/local
 USER appuser
+HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 CMD ["my-project", "--version"]
 ENTRYPOINT ["my-project"]`,
  },
  check: {
    exitCode: "EXIT 2",
    exitClass: "exit-drift",
    command: "bldrx --json check --diff",
    note: "Non-zero EXIT 2 signals managed-file drift in CI workflows with machine-readable JSON.",
    output: `$ bldrx --json check --diff
{
  "schema_version": 1,
  "command": "check",
  "ok": false,
  "exit_code": 2,
  "dry_run": false,
  "summary": "Drift detected in 1 managed file",
  "data": {
    "target": ".",
    "has_drift": true,
    "items": [
      {
        "path": ".github/workflows/ci.yml",
        "template": "ci-python",
        "status": "modified",
        "expected_sha256": "9c4e18a2...d07f",
        "actual_sha256": "3b19f0c4...8a12",
        "diff": "--- locked/.github/workflows/ci.yml (9c4e18a2d07f)\\n+++ working/.github/workflows/ci.yml (3b19f0c48a12)\\n"
      }
    ]
  },
  "errors": []
}`,
  },
  backups: {
    exitCode: "EXIT 0",
    exitClass: "exit-ok",
    command: "bldrx backups restore 20261220T025624Z-a1b2c3",
    note: "Restores pre-transaction snapshots atomically if a downstream change needs reversal.",
    output: `$ bldrx backups list
  20261220T025624Z-a1b2c3   3 file(s)   ci-python,github

$ bldrx backups restore 20261220T025624Z-a1b2c3
  VERIFY   snapshot checksums verified
  RESTORE  .github/workflows/ci.yml
  RESTORE  SECURITY.md
  RESTORE  .bldrx.lock.json
  DONE     Restored 3 file(s) from 20261220T025624Z-a1b2c3`,
  },
};

const PIPELINE_STAGES = [
  {
    title: "01 // RESOLVE — Deterministic precedence & alias mapping",
    desc: "Resolves template identifiers across explicit --templates-dir, local user catalog, and built-in package templates in strict precedence order, applying legacy compatibility aliases (such as react-app -> react-vite).",
    invariant: "resolve_template(name) -> TemplateMetadata (frozen, slots=True)",
    failure: "Missing or malformed template.toml raises TemplateNotFoundError or ConfigError (ExitCode.ERROR = 1) before any rendering begins.",
  },
  {
    title: "02 // RENDER — Sandboxed Jinja2 evaluation & path guards",
    desc: "Evaluates .j2 templates and dynamic path segments inside Jinja2 ImmutableSandboxedEnvironment with StrictUndefined. Binary files copy verbatim without UTF-8 corruption.",
    invariant: "ImmutableSandboxedEnvironment(undefined=StrictUndefined) + safe_resolve_target()",
    failure: "Undefined variables raise RenderError; path traversal (..), absolute paths, or symlink escapes raise SecurityError immediately.",
  },
  {
    title: "03 // PLAN — Diff computation & 6 merge strategies",
    desc: "Compares rendered content against the working tree and .bldrx.lock.json to classify every file as create, update, skip, conflict, or remove across overwrite, skip, append, prepend, marker, and patch modes.",
    invariant: "plan_apply() -> tuple[PlannedAction, ...] (pure, side-effect free)",
    failure: "bldrx preview stops cleanly here with zero filesystem writes. Unresolvable conflicts abort before staging.",
  },
  {
    title: "04 // STAGE — Isolated sibling staging & backup snapshot",
    desc: "Writes every planned file into a sibling temporary staging directory on the same filesystem volume and snapshots any overwritten target files into .bldrx/backups/<id>/.",
    invariant: "fsync + sibling tempfile directory (same mount for atomic rename)",
    failure: "Disk full, permission error, or interrupted write leaves the target repository completely untouched and cleans up staged files.",
  },
  {
    title: "05 // COMMIT — Atomic swap, rollback, and lockfile provenance",
    desc: "Swaps staged files into place via os.replace, records SHA-256 digests and template provenance in .bldrx.lock.json, and rolls back automatically from the backup snapshot if any swap fails.",
    invariant: "os.replace(staged, dest) + SHA-256 provenance in .bldrx.lock.json",
    failure: "Any mid-commit OS failure triggers automatic rollback from the pre-commit snapshot and raises TransactionError.",
  },
];

const TEMPLATES = [
  {
    name: "python-cli",
    category: "scaffold",
    version: "1.0.0",
    description: "Modern Python 3.11+ CLI package with src layout, pyproject.toml, and pytest starter suite.",
    files: [
      "README.md.j2",
      "pyproject.toml.j2",
      "src/{{ package_name }}/__init__.py.j2",
      "src/{{ package_name }}/cli.py.j2",
      "tests/test_cli.py.j2",
    ],
    vars: [
      { name: "project_name", default: "my-cli", description: "Distribution name for the Python project" },
      { name: "package_name", default: "my_cli", description: "Importable Python package identifier" },
      { name: "author", default: "Project Maintainers", description: "Project author or maintainer name" },
      { name: "description", default: "Managed project", description: "Short project summary" },
      { name: "python_version", default: "3.11", description: "Target Python version" },
    ],
  },
  {
    name: "node-api",
    category: "scaffold",
    version: "1.0.0",
    description: "TypeScript Node.js 24+ API service with strict tsconfig.json and ESM entrypoint.",
    files: ["README.md.j2", "package.json.j2", "src/index.ts.j2", "tsconfig.json"],
    vars: [
      { name: "project_name", default: "node-service", description: "Node package name" },
      { name: "node_version", default: "24", description: "Target Node.js major version" },
      { name: "description", default: "Managed project", description: "Short project summary" },
    ],
  },
  {
    name: "react-vite",
    category: "scaffold",
    version: "1.0.0",
    description: "TypeScript React + Vite frontend scaffold with strict compiler config (alias: react-app).",
    files: [
      "index.html.j2",
      "package.json.j2",
      "src/App.tsx.j2",
      "src/main.tsx.j2",
      "tsconfig.json.j2",
      "vite.config.ts.j2",
    ],
    vars: [
      { name: "project_name", default: "react-app", description: "Application name" },
      { name: "description", default: "Managed project", description: "Short project summary" },
    ],
  },
  {
    name: "ci-python",
    category: "ci",
    version: "1.0.0",
    description: "GitHub Actions matrix workflow for Python linting, typing, and pytest coverage.",
    files: [".github/workflows/ci.yml.j2"],
    vars: [],
  },
  {
    name: "ci-node",
    category: "ci",
    version: "1.0.0",
    description: "GitHub Actions workflow for Node.js lint, typecheck, and test execution.",
    files: [".github/workflows/ci.yml.j2"],
    vars: [{ name: "node_version", default: "24", description: "Target Node.js major version" }],
  },
  {
    name: "ci-go",
    category: "ci",
    version: "1.0.0",
    description: "GitHub Actions workflow for Go vet, race detector tests, and build verification.",
    files: [".github/workflows/ci.yml.j2"],
    vars: [{ name: "go_version", default: "1.24", description: "Target Go version" }],
  },
  {
    name: "docker",
    category: "infra",
    version: "1.0.0",
    description: "Multi-stage slim Dockerfile with non-root UID 10001 user, HEALTHCHECK, and .dockerignore.",
    files: [".dockerignore", "Dockerfile.j2"],
    vars: [
      { name: "project_name", default: "my-project", description: "Project display name" },
      { name: "python_version", default: "3.11", description: "Target Python version" },
    ],
  },
  {
    name: "lint",
    category: "quality",
    version: "1.0.0",
    description: "Cross-stack formatting and lint baseline: Ruff, ESLint flat config, Prettier, EditorConfig.",
    files: [".editorconfig", ".prettierrc.json", "eslint.config.mjs", "ruff.toml"],
    vars: [],
  },
  {
    name: "github",
    category: "governance",
    version: "1.0.0",
    description: "Repository governance pack: CODEOWNERS, YAML issue form, PR template, Dependabot, SECURITY.md.",
    files: [
      ".github/CODEOWNERS.j2",
      ".github/ISSUE_TEMPLATE/bug_report.yml",
      ".github/PULL_REQUEST_TEMPLATE.md",
      ".github/dependabot.yml",
      "SECURITY.md.j2",
    ],
    vars: [
      { name: "project_name", default: "my-project", description: "Project display name" },
      { name: "github_org", default: "your-org", description: "GitHub organization or username" },
      { name: "email", default: "maintainers@example.com", description: "Maintainer contact email" },
    ],
  },
  {
    name: "agents",
    category: "governance",
    version: "1.0.0",
    description: "Structured AGENTS.md specification defining repository rules for coding agents.",
    files: ["AGENTS.md.j2"],
    vars: [{ name: "project_name", default: "my-project", description: "Project display name" }],
  },
  {
    name: "example-template",
    category: "example",
    version: "1.0.0",
    description: "Minimal reference template demonstrating template.toml variable schemas and Jinja2 rendering.",
    files: ["README.md.j2"],
    vars: [
      { name: "project_name", default: "my-project", description: "Project display name" },
      { name: "author", default: "Project Maintainers", description: "Project author or organization" },
      { name: "year", default: "2026", description: "Copyright year" },
    ],
  },
];

const SPDX_LICENSES = [
  "MIT",
  "Apache-2.0",
  "BSD-3-Clause",
  "BSD-2-Clause",
  "ISC",
  "MPL-2.0",
  "GPL-3.0",
  "GPL-2.0",
  "LGPL-3.0",
  "AGPL-3.0",
  "EPL-2.0",
  "Boost-1.0",
  "Artistic-2.0",
  "CC0-1.0",
  "UNLICENSE",
];

function announce(msg) {
  const el = document.getElementById("live-status");
  if (el) {
    el.textContent = msg;
  }
}

async function copyText(text, btn, defaultLabel) {
  try {
    await navigator.clipboard.writeText(text);
    announce("Copied to clipboard");
    if (btn) {
      btn.textContent = "Copied";
      window.setTimeout(() => {
        btn.textContent = defaultLabel;
      }, 1400);
    }
  } catch {
    announce("Clipboard unavailable");
  }
}

function wireTablistKeyboard(tabs, onSelect) {
  const list = Array.from(tabs);
  list.forEach((tab, idx) => {
    tab.addEventListener("keydown", (e) => {
      let nextIdx = -1;
      if (e.key === "ArrowRight") nextIdx = (idx + 1) % list.length;
      else if (e.key === "ArrowLeft") nextIdx = (idx - 1 + list.length) % list.length;
      else if (e.key === "Home") nextIdx = 0;
      else if (e.key === "End") nextIdx = list.length - 1;
      if (nextIdx >= 0) {
        e.preventDefault();
        onSelect(list[nextIdx]);
        list[nextIdx].focus();
      }
    });
  });
}

function initTheme() {
  const btn = document.getElementById("theme-toggle");
  const root = document.documentElement;
  const saved = window.localStorage.getItem("bldrx-theme");
  const initial = saved === "dark" ? "dark" : "light";

  function apply(mode) {
    root.setAttribute("data-theme", mode);
    if (btn) {
      const isDark = mode === "dark";
      btn.textContent = isDark ? "Light" : "Dark";
      btn.setAttribute("aria-pressed", String(isDark));
    }
  }

  apply(initial);
  if (btn) {
    btn.addEventListener("click", () => {
      const next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
      window.localStorage.setItem("bldrx-theme", next);
      apply(next);
      announce(`Switched to ${next} theme`);
    });
  }
}

function initMobileNav() {
  const toggle = document.getElementById("nav-toggle");
  const drawer = document.getElementById("mobile-drawer");
  if (!toggle || !drawer) return;

  function closeDrawer() {
    drawer.classList.remove("open");
    toggle.setAttribute("aria-expanded", "false");
  }

  toggle.addEventListener("click", () => {
    const open = drawer.classList.toggle("open");
    toggle.setAttribute("aria-expanded", String(open));
  });

  drawer.querySelectorAll("a").forEach((link) => {
    link.addEventListener("click", closeDrawer);
  });

  const mq = window.matchMedia("(min-width: 901px)");
  const onMediaChange = (e) => {
    if (e.matches) closeDrawer();
  };
  if (mq.addEventListener) {
    mq.addEventListener("change", onMediaChange);
  }
}

function initInstallSwitcher() {
  const tabs = document.querySelectorAll(".install-tab");
  const cmdEl = document.getElementById("install-cmd");
  const panelEl = document.getElementById("install-panel");
  const copyBtn = document.getElementById("install-copy");
  let current = INSTALL_COMMANDS.pipx;

  function selectTab(tab) {
    const pm = tab.getAttribute("data-pm");
    if (!pm || !INSTALL_COMMANDS[pm]) return;
    current = INSTALL_COMMANDS[pm];
    if (cmdEl) cmdEl.textContent = current;
    if (panelEl && tab.id) panelEl.setAttribute("aria-labelledby", tab.id);
    tabs.forEach((t) => {
      const active = t === tab;
      t.classList.toggle("active", active);
      t.setAttribute("aria-selected", String(active));
      t.setAttribute("tabindex", active ? "0" : "-1");
    });
  }

  tabs.forEach((tab) => {
    tab.addEventListener("click", () => selectTab(tab));
  });
  wireTablistKeyboard(tabs, selectTab);

  if (copyBtn) {
    copyBtn.addEventListener("click", () => copyText(current, copyBtn, "Copy"));
  }
}

function initWorkbench() {
  const tabs = document.querySelectorAll(".wb-tab");
  const panelEl = document.getElementById("wb-panel");
  const outEl = document.getElementById("wb-output");
  const exitEl = document.getElementById("wb-exit");
  const noteEl = document.getElementById("wb-note");
  const copyBtn = document.getElementById("wb-copy");
  let activeKey = "inject";

  function selectTab(tab) {
    const key = tab.getAttribute("data-scene");
    const scene = key ? WORKBENCH_SCENES[key] : null;
    if (!scene || !key) return;
    activeKey = key;
    if (outEl) outEl.textContent = scene.output;
    if (exitEl) {
      exitEl.textContent = scene.exitCode;
      exitEl.className = `exit-tag ${scene.exitClass}`;
    }
    if (noteEl) noteEl.textContent = scene.note;
    if (panelEl && tab.id) panelEl.setAttribute("aria-labelledby", tab.id);
    tabs.forEach((t) => {
      const active = t === tab;
      t.classList.toggle("active", active);
      t.setAttribute("aria-selected", String(active));
      t.setAttribute("tabindex", active ? "0" : "-1");
    });
  }

  tabs.forEach((tab) => {
    tab.addEventListener("click", () => selectTab(tab));
  });
  wireTablistKeyboard(tabs, selectTab);

  if (copyBtn) {
    copyBtn.addEventListener("click", () => {
      copyText(WORKBENCH_SCENES[activeKey].command, copyBtn, "Copy Command");
    });
  }

  if (tabs[0]) selectTab(tabs[0]);
}

function initPipeline() {
  const btns = document.querySelectorAll(".stage-btn");
  const panelEl = document.getElementById("stage-detail");
  const titleEl = document.getElementById("stage-title");
  const descEl = document.getElementById("stage-desc");
  const invEl = document.getElementById("stage-invariant");
  const failEl = document.getElementById("stage-failure");

  function selectTab(btn) {
    const idx = Number(btn.getAttribute("data-stage"));
    const stage = Number.isNaN(idx) ? null : PIPELINE_STAGES[idx];
    if (!stage) return;
    if (titleEl) titleEl.textContent = stage.title;
    if (descEl) descEl.textContent = stage.desc;
    if (invEl) invEl.textContent = stage.invariant;
    if (failEl) failEl.textContent = stage.failure;
    if (panelEl && btn.id) panelEl.setAttribute("aria-labelledby", btn.id);
    btns.forEach((b) => {
      const active = b === btn;
      b.classList.toggle("active", active);
      b.setAttribute("aria-selected", String(active));
      b.setAttribute("tabindex", active ? "0" : "-1");
    });
  }

  btns.forEach((btn) => {
    btn.addEventListener("click", () => selectTab(btn));
  });
  wireTablistKeyboard(btns, selectTab);

  if (btns[0]) selectTab(btns[0]);
}

function initCatalog() {
  const listEl = document.getElementById("tpl-list");
  const searchEl = document.getElementById("tpl-search");
  const catBtns = document.querySelectorAll(".cat-btn");
  const detCat = document.getElementById("det-cat");
  const detVer = document.getElementById("det-ver");
  const detCount = document.getElementById("det-count");
  const detName = document.getElementById("det-name");
  const detDesc = document.getElementById("det-desc");
  const detFiles = document.getElementById("det-files");
  const detVars = document.getElementById("det-vars");
  const detCmd = document.getElementById("det-cmd");
  const copyPrevBtn = document.getElementById("det-copy-preview");
  const copyInjBtn = document.getElementById("det-copy-inject");

  let activeCat = "all";
  let query = "";
  let selectedName = TEMPLATES[0].name;

  function renderDetail(tpl) {
    selectedName = tpl.name;
    if (detCat) detCat.textContent = tpl.category;
    if (detVer) detVer.textContent = `v${tpl.version}`;
    if (detCount) detCount.textContent = `${tpl.files.length} file${tpl.files.length === 1 ? "" : "s"}`;
    if (detName) detName.textContent = tpl.name;
    if (detDesc) detDesc.textContent = tpl.description;

    if (detFiles) {
      detFiles.textContent = "";
      tpl.files.forEach((f) => {
        const li = document.createElement("li");
        li.textContent = f;
        detFiles.appendChild(li);
      });
    }

    if (detVars) {
      detVars.textContent = "";
      if (tpl.vars.length === 0) {
        const tr = document.createElement("tr");
        const td = document.createElement("td");
        td.colSpan = 3;
        td.textContent = "No required template variables (zero-config).";
        tr.appendChild(td);
        detVars.appendChild(tr);
      } else {
        tpl.vars.forEach((v) => {
          const tr = document.createElement("tr");
          const tdName = document.createElement("td");
          const codeName = document.createElement("code");
          codeName.textContent = v.name;
          tdName.appendChild(codeName);

          const tdDef = document.createElement("td");
          tdDef.textContent = v.default;

          const tdDesc = document.createElement("td");
          tdDesc.textContent = v.description;

          tr.append(tdName, tdDef, tdDesc);
          detVars.appendChild(tr);
        });
      }
    }

    const injectCmd = `bldrx inject --templates ${tpl.name}`;
    if (detCmd) detCmd.textContent = injectCmd;
  }

  function renderList() {
    if (!listEl) return;
    const q = query.trim().toLowerCase();
    const filtered = TEMPLATES.filter((t) => {
      const catOk = activeCat === "all" || t.category === activeCat;
      if (!catOk) return false;
      if (!q) return true;
      const hay = [
        t.name,
        t.category,
        t.description,
        ...t.files,
        ...t.vars.map((v) => v.name),
      ]
        .join(" ")
        .toLowerCase();
      return hay.includes(q);
    });

    listEl.textContent = "";
    if (filtered.length === 0) {
      const empty = document.createElement("div");
      empty.className = "explorer-empty";
      empty.textContent = "No templates match the current filter.";
      listEl.appendChild(empty);
      return;
    }

    const stillVisible = filtered.find((t) => t.name === selectedName) || filtered[0];
    renderDetail(stillVisible);

    filtered.forEach((t) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `tpl-row${t.name === stillVisible.name ? " active" : ""}`;
      btn.setAttribute("role", "option");
      btn.setAttribute("aria-selected", String(t.name === stillVisible.name));

      const left = document.createElement("span");
      const nameSpan = document.createElement("span");
      nameSpan.className = "tpl-row-name";
      nameSpan.textContent = t.name;
      const catSpan = document.createElement("span");
      catSpan.className = "tpl-row-cat";
      catSpan.textContent = t.category;
      left.append(nameSpan, catSpan);

      const countSpan = document.createElement("span");
      countSpan.className = "tpl-row-count";
      countSpan.textContent = `${t.files.length}f`;

      btn.append(left, countSpan);
      btn.addEventListener("click", () => {
        renderDetail(t);
        listEl.querySelectorAll(".tpl-row").forEach((row) => {
          const active = row === btn;
          row.classList.toggle("active", active);
          row.setAttribute("aria-selected", String(active));
        });
      });
      listEl.appendChild(btn);
    });
  }

  catBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      activeCat = btn.getAttribute("data-cat") || "all";
      catBtns.forEach((b) => b.classList.toggle("active", b === btn));
      renderList();
    });
  });

  if (searchEl) {
    searchEl.addEventListener("input", () => {
      query = searchEl.value;
      renderList();
    });
  }

  if (copyPrevBtn) {
    copyPrevBtn.addEventListener("click", () => {
      copyText(`bldrx preview --templates ${selectedName} --diff`, copyPrevBtn, "Copy Preview");
    });
  }

  if (copyInjBtn) {
    copyInjBtn.addEventListener("click", () => {
      copyText(`bldrx inject --templates ${selectedName}`, copyInjBtn, "Copy Inject");
    });
  }

  renderList();

  const spdxGrid = document.getElementById("spdx-grid");
  const spdxStatus = document.getElementById("spdx-copied");
  if (spdxGrid) {
    SPDX_LICENSES.forEach((id) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "spdx-btn";
      btn.textContent = id;
      btn.addEventListener("click", () => {
        const cmd = `bldrx inject --templates github --license ${id}`;
        copyText(cmd, null, id);
        if (spdxStatus) {
          spdxStatus.textContent = `Copied: ${cmd}`;
        }
      });
      spdxGrid.appendChild(btn);
    });
  }
}

function escapeToml(str) {
  let out = "";
  for (let i = 0; i < str.length; i += 1) {
    const ch = str[i];
    const code = str.charCodeAt(i);
    if (ch === "\\") out += "\\\\";
    else if (ch === '"') out += '\\"';
    else if (ch === "\b") out += "\\b";
    else if (ch === "\f") out += "\\f";
    else if (ch === "\n") out += "\\n";
    else if (ch === "\r") out += "\\r";
    else if (ch === "\t") out += "\\t";
    else if (code < 0x20 || code === 0x7f) {
      out += `\\u${code.toString(16).padStart(4, "0")}`;
    } else {
      out += ch;
    }
  }
  return out;
}

function shellQuote(str) {
  return `"${str.replace(/\\/g, "\\\\").replace(/"/g, '\\"').replace(/\$/g, "\\$").replace(/`/g, "\\`")}"`;
}

function initManifestBuilder() {
  const licSelect = document.getElementById("cfg-license");
  const tplBox = document.getElementById("cfg-tpls");
  const tomlOut = document.getElementById("cfg-toml");
  const cliOut = document.getElementById("cfg-cli");
  const copyTomlBtn = document.getElementById("cfg-copy");
  const downloadBtn = document.getElementById("cfg-download");
  const copyCliBtn = document.getElementById("cfg-copy-cli");

  const projectInput = document.getElementById("cfg-project");
  const authorInput = document.getElementById("cfg-author");
  const mergeSelect = document.getElementById("cfg-merge");
  const pyverSelect = document.getElementById("cfg-pyver");
  const orgInput = document.getElementById("cfg-org");

  if (licSelect) {
    const noneOpt = document.createElement("option");
    noneOpt.value = "";
    noneOpt.textContent = "(none)";
    licSelect.appendChild(noneOpt);
    SPDX_LICENSES.forEach((id) => {
      const opt = document.createElement("option");
      opt.value = id;
      opt.textContent = id;
      if (id === "MIT") opt.selected = true;
      licSelect.appendChild(opt);
    });
  }

  const defaults = new Set(["python-cli", "ci-python", "github", "agents"]);
  if (tplBox) {
    TEMPLATES.forEach((t) => {
      const label = document.createElement("label");
      label.className = "check-item";
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.value = t.name;
      cb.checked = defaults.has(t.name);
      cb.addEventListener("change", update);
      const span = document.createElement("span");
      span.textContent = t.name;
      label.append(cb, span);
      tplBox.appendChild(label);
    });
  }

  function update() {
    const project = (projectInput && projectInput.value.trim()) || "my-project";
    const author = (authorInput && authorInput.value.trim()) || "Project Maintainers";
    const license = (licSelect && licSelect.value) || "";
    const merge = (mergeSelect && mergeSelect.value) || "overwrite";
    const pyver = (pyverSelect && pyverSelect.value) || "3.12";
    const org = (orgInput && orgInput.value.trim()) || "your-org";
    const selected = tplBox
      ? Array.from(tplBox.querySelectorAll("input:checked")).map((c) => c.value)
      : [];

    const lines = [
      "schema_version = 1",
      "",
      "[project]",
      `name = "${escapeToml(project)}"`,
    ];
    if (license) {
      lines.push(`license = "${escapeToml(license)}"`);
    }
    lines.push("");
    lines.push("[templates]");
    lines.push(`enabled = [${selected.map((s) => `"${s}"`).join(", ")}]`);
    lines.push("");
    lines.push("[merge]");
    lines.push(`mode = "${escapeToml(merge)}"`);
    lines.push("");
    lines.push("[vars]");
    lines.push(`author = "${escapeToml(author)}"`);
    lines.push(`python_version = "${escapeToml(pyver)}"`);
    lines.push(`github_org = "${escapeToml(org)}"`);

    const tomlStr = `${lines.join("\n")}\n`;
    if (tomlOut) tomlOut.textContent = tomlStr;

    if (selected.length === 0) {
      if (cliOut) {
        cliOut.textContent = "# Select at least one template in templates.enabled to generate a bldrx inject command.";
      }
      return;
    }

    const cliParts = ["bldrx inject", `--templates ${selected.join(",")}`];
    if (license) cliParts.push(`--license ${license}`);
    if (merge !== "overwrite") cliParts.push(`--merge-mode ${merge}`);
    cliParts.push(`--var project_name=${shellQuote(project)}`);
    if (cliOut) cliOut.textContent = cliParts.join(" ");
  }

  [projectInput, authorInput, licSelect, mergeSelect, pyverSelect, orgInput].forEach((el) => {
    if (el) el.addEventListener("input", update);
  });

  if (copyTomlBtn) {
    copyTomlBtn.addEventListener("click", () => {
      if (tomlOut) copyText(tomlOut.textContent || "", copyTomlBtn, "Copy TOML");
    });
  }

  if (copyCliBtn) {
    copyCliBtn.addEventListener("click", () => {
      if (cliOut) copyText(cliOut.textContent || "", copyCliBtn, "Copy CLI");
    });
  }

  if (downloadBtn) {
    downloadBtn.addEventListener("click", () => {
      if (!tomlOut) return;
      const blob = new Blob([tomlOut.textContent || ""], { type: "text/plain;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = ".bldrx.toml";
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      announce("Downloaded .bldrx.toml");
    });
  }

  update();
}

document.addEventListener("DOMContentLoaded", () => {
  initTheme();
  initMobileNav();
  initInstallSwitcher();
  initWorkbench();
  initPipeline();
  initCatalog();
  initManifestBuilder();
});
