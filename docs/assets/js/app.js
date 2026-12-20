(() => {
  "use strict";

  const root = document.documentElement;
  const themeBtn = document.getElementById("theme-toggle");
  const liveStatus = document.getElementById("live-status");
  const stored = localStorage.getItem("bldrx-theme");
  const prefersDark = window.matchMedia("(prefers-color-scheme: dark)").matches;

  function announce(msg) {
    if (liveStatus) {
      liveStatus.textContent = "";
      window.setTimeout(() => { liveStatus.textContent = msg; }, 20);
    }
  }

  function applyTheme(theme) {
    root.setAttribute("data-theme", theme);
    localStorage.setItem("bldrx-theme", theme);
    if (themeBtn) {
      themeBtn.textContent = theme === "dark" ? "Light" : "Dark";
      themeBtn.setAttribute("aria-pressed", theme === "dark" ? "true" : "false");
    }
  }

  applyTheme(stored || (prefersDark ? "dark" : "light"));
  if (themeBtn) {
    themeBtn.addEventListener("click", () => {
      const next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
      applyTheme(next);
    });
  }

  // Mobile navigation drawer
  const navToggle = document.getElementById("nav-toggle");
  const mobileDrawer = document.getElementById("mobile-drawer");
  if (navToggle && mobileDrawer) {
    navToggle.addEventListener("click", () => {
      const isOpen = mobileDrawer.classList.toggle("open");
      navToggle.setAttribute("aria-expanded", isOpen ? "true" : "false");
    });
    mobileDrawer.querySelectorAll("a").forEach((link) => {
      link.addEventListener("click", () => {
        mobileDrawer.classList.remove("open");
        navToggle.setAttribute("aria-expanded", "false");
      });
    });
  }

  async function copyText(text, btn, idleLabel) {
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(text);
        btn.textContent = "Copied";
        announce("Copied to clipboard");
      } else {
        btn.textContent = "Unavailable";
      }
    } catch {
      btn.textContent = "Copy failed";
      announce("Clipboard copy failed");
    }
    window.setTimeout(() => { btn.textContent = idleLabel; }, 1600);
  }

  const copyInstall = document.getElementById("copy-install");
  const installCmd = document.getElementById("install-cmd");
  if (copyInstall && installCmd) {
    copyInstall.addEventListener("click", () => {
      copyText(installCmd.textContent.trim(), copyInstall, "Copy");
    });
  }

  // Interactive CLI Simulator (strictly scoped to #sim-tabs)
  const SIM_OUTPUTS = {
    inject: `$ bldrx inject . --templates ci-python,lint,docker --merge-mode marker

CREATE   .github/workflows/ci.yml
CREATE   ruff.toml
CREATE   Dockerfile
CREATE   .dockerignore
UPDATE   .bldrx.lock.json

Backup snapshot: 20261219T120000Z
Applied 3 template(s) (4 files)`,
    check: `$ bldrx check . --diff

CLEAN    .github/workflows/ci.yml (ci-python)
CLEAN    ruff.toml (lint)
MODIFIED Dockerfile (docker)
--- locked/Dockerfile (a8f2c10e4b91)
+++ working/Dockerfile (d19e77c30a14)

Drift detected (exit code 2)`,
    manifest: `$ bldrx manifest create ./my-template --hmac-key "$BLDRX_HMAC_KEY"
Created manifest with 4 file(s) (signed)

$ bldrx --json manifest verify ./my-template --require-signature
{
  "schema_version": 1,
  "command": "manifest verify",
  "ok": true,
  "exit_code": 0,
  "data": { "checked": 4, "signature_valid": true }
}`,
    restore: `$ bldrx restore . --list
20261219T120000Z  4 files  2026-12-19T12:00:00+00:00

$ bldrx restore . 20261219T120000Z
Restored 4 file(s) from backup 20261219T120000Z`
  };

  const simOutput = document.getElementById("sim-panel");
  const simTabs = document.querySelectorAll("#sim-tabs .term-tab");
  function setSim(key) {
    if (simOutput) {
      simOutput.textContent = SIM_OUTPUTS[key] || SIM_OUTPUTS.inject;
      simOutput.setAttribute("aria-labelledby", `tab-${key}`);
    }
    simTabs.forEach((btn) => {
      const active = btn.dataset.tab === key;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
    });
  }
  simTabs.forEach((btn) => {
    btn.addEventListener("click", () => setSim(btn.dataset.tab));
  });
  setSim("inject");

  // Built-in Template Catalog
  const TEMPLATES = [
    { name: "python-cli", cat: "scaffold", mode: "overwrite", desc: "Modern Python 3.11+ CLI package with pyproject.toml, Ruff, strict mypy, and pytest." },
    { name: "node-api", cat: "scaffold", mode: "overwrite", desc: "Node 24 LTS TypeScript service scaffold with Biome and Vitest." },
    { name: "react-vite", cat: "scaffold", mode: "overwrite", desc: "React 19 + Vite 7 + TypeScript strict starter with tsconfig and vite.config." },
    { name: "ci-python", cat: "ci", mode: "overwrite", desc: "GitHub Actions CI workflow for Python with uv, Ruff, mypy, and 100% coverage." },
    { name: "ci-node", cat: "ci", mode: "overwrite", desc: "GitHub Actions CI workflow for Node 24 LTS with lint, build, and test gates." },
    { name: "ci-go", cat: "ci", mode: "overwrite", desc: "GitHub Actions CI workflow for Go 1.24 with vet, race tests, and coverage." },
    { name: "lint", cat: "quality", mode: "overwrite", desc: "Unified Ruff, Biome, and EditorConfig configuration for clean formatting." },
    { name: "docker", cat: "infra", mode: "overwrite", desc: "Multi-stage non-root distroless Dockerfile with HEALTHCHECK and .dockerignore." },
    { name: "github", cat: "governance", mode: "overwrite", desc: "Issue templates, PR checklist, Dependabot, and SECURITY.md policy." },
    { name: "agents", cat: "governance", mode: "marker", desc: "AI-ready AGENTS.md engineering guide injected safely via marker blocks." },
    { name: "example-template", cat: "example", mode: "marker", desc: "Minimal reference template demonstrating template.toml and Jinja2 variables." }
  ];

  const catalogGrid = document.getElementById("catalog-grid");
  const searchInput = document.getElementById("catalog-search");
  const filterPills = document.querySelectorAll(".pill-btn");
  let activeCat = "all";

  function renderCatalog() {
    if (!catalogGrid) return;
    const q = (searchInput ? searchInput.value : "").trim().toLowerCase();
    const filtered = TEMPLATES.filter((t) => {
      const matchCat = activeCat === "all" || t.cat === activeCat;
      const matchQ = !q || t.name.includes(q) || t.desc.toLowerCase().includes(q) || t.cat.includes(q);
      return matchCat && matchQ;
    });
    if (filtered.length === 0) {
      catalogGrid.innerHTML = `<div class="catalog-empty">
        <p>No templates match your current filter.</p>
        <button id="catalog-reset" class="action-btn" type="button">Reset filters</button>
      </div>`;
      const resetBtn = document.getElementById("catalog-reset");
      if (resetBtn) {
        resetBtn.addEventListener("click", () => {
          activeCat = "all";
          if (searchInput) searchInput.value = "";
          filterPills.forEach((p) => p.classList.toggle("active", p.dataset.cat === "all"));
          renderCatalog();
        });
      }
      return;
    }
    catalogGrid.innerHTML = filtered
      .map(
        (t) => `<article class="tpl-card">
          <div class="tpl-top">
            <span class="tpl-name">${t.name}</span>
            <span class="tpl-cat">${t.cat}</span>
          </div>
          <p class="tpl-desc">${t.desc}</p>
          <span class="tpl-meta">default merge: ${t.mode}</span>
        </article>`
      )
      .join("");
  }

  filterPills.forEach((pill) => {
    pill.addEventListener("click", () => {
      activeCat = pill.dataset.cat || "all";
      filterPills.forEach((p) => p.classList.toggle("active", p === pill));
      renderCatalog();
    });
  });
  if (searchInput) {
    searchInput.addEventListener("input", renderCatalog);
  }
  renderCatalog();

  // Interactive .bldrx.toml Builder
  const cfgName = document.getElementById("cfg-name");
  const cfgLicense = document.getElementById("cfg-license");
  const cfgMode = document.getElementById("cfg-mode");
  const cfgPreview = document.getElementById("cfg-output");
  const cfgCopy = document.getElementById("cfg-copy");
  const cfgDownload = document.getElementById("cfg-download");
  const tplChecks = document.querySelectorAll(".cfg-tpl");

  function escToml(s) {
    return String(s)
      .replace(/\\/g, "\\\\")
      .replace(/"/g, '\\"')
      .replace(/\n/g, "\\n")
      .replace(/\r/g, "\\r")
      .replace(/\t/g, "\\t");
  }

  function buildToml() {
    const name = escToml((cfgName ? cfgName.value : "acme-service").trim() || "acme-service");
    const lic = cfgLicense ? cfgLicense.value : "MIT";
    const mode = cfgMode ? cfgMode.value : "marker";
    const enabled = Array.from(tplChecks)
      .filter((el) => el.checked)
      .map((el) => `"${escToml(el.value)}"`);
    const lines = [
      "schema_version = 1",
      "",
      "[project]",
      `name = "${name}"`,
    ];
    if (lic !== "NONE" && lic !== "none") {
      lines.push(`license = "${escToml(lic)}"`);
    }
    lines.push(
      "",
      "[templates]",
      `enabled = [${enabled.join(", ")}]`,
      "",
      "[merge]",
      `mode = "${escToml(mode)}"`,
      ""
    );
    const out = lines.join("\n");
    if (cfgPreview) cfgPreview.textContent = out;
    return out;
  }

  [cfgName, cfgLicense, cfgMode].forEach((el) => {
    if (el) el.addEventListener("input", buildToml);
    if (el) el.addEventListener("change", buildToml);
  });
  tplChecks.forEach((el) => el.addEventListener("change", buildToml));
  buildToml();

  if (cfgCopy) {
    cfgCopy.addEventListener("click", () => {
      copyText(buildToml(), cfgCopy, "Copy");
    });
  }
  if (cfgDownload) {
    cfgDownload.addEventListener("click", () => {
      const blob = new Blob([buildToml()], { type: "text/plain;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = ".bldrx.toml";
      a.click();
      URL.revokeObjectURL(url);
      announce("Downloaded .bldrx.toml");
    });
  }
})();
