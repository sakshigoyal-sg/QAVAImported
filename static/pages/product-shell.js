"use strict";

// Portal-wide product shell. This is navigation and context chrome only;
// backend authorization and project ownership remain enforced by each route.
const PRODUCT_PAGE_META = {
  projects: ["Overview", "Projects"],
  "platform-intel": ["Release intelligence", "Release Command Centre"],
  impact: ["Release intelligence", "Oracle Release Analysis"],
  "taxonomy-coverage": ["Release intelligence", "Business Process Coverage"],
  automation: ["Release intelligence", "Automation Operations"],
  "automation-run-detail": ["Release intelligence", "Execution Evidence"],
  "regression-suite-review": ["Release intelligence", "Regression Suite Review"],
  testgen: ["Design & build", "Generate Test Cases"],
  "test-chat": ["Design & build", "Scenario Workspace"],
  "flow-builder": ["Design & build", "Flow Builder"],
  config: ["Design & build", "Configuration Review"],
  fdd: ["Design & build", "FDD Generation"],
  video: ["Design & build", "Vision Analysis"],
  est: ["Design & build", "Test Estimation"],
  copilot: ["Knowledge & operations", "Implementation Copilot"],
  "copilot-admin": ["Knowledge & operations", "Copilot Administration"],
  kb: ["Knowledge & operations", "Knowledge Base"],
  "platform-kg": ["Knowledge & operations", "Knowledge Graph"],
  "platform-dash": ["Administration", "Platform Dashboard"],
  "platform-review": ["Administration", "SME Review Queue"],
  "platform-mesh": ["Administration", "Agent Mesh"],
  history: ["Administration", "Job History"],
};

const PRODUCT_COMMANDS = [
  ["Release Command Centre", "Compare Oracle releases and review material change", "platform-intel", "platformIntelInit"],
  ["Oracle Release Analysis", "Assess customer-specific impact", "impact", ""],
  ["Business Process Coverage", "Review governed process and test coverage", "taxonomy-coverage", "platformTaxonomyCoverageInit"],
  ["Automation Operations", "Review suites, runs and execution evidence", "automation", "automationInit"],
  ["Projects", "Open project command centres", "projects", "pdInit"],
  ["Generate Test Cases", "Create implementation and regression tests", "testgen", ""],
  ["Scenario Workspace", "Discover and compose business scenarios", "test-chat", "testChatInit"],
  ["Flow Builder", "Design governed automation flows", "flow-builder", "fbInit"],
  ["Configuration Review", "Review Oracle configuration workbooks", "config", ""],
  ["FDD Generation", "Create functional design documents", "fdd", ""],
  ["Implementation Copilot", "Search project and Oracle knowledge", "copilot", "copilotInit"],
  ["Knowledge Graph", "Inspect governed entities and relationships", "platform-kg", "platformKgInit"],
  ["Knowledge Base", "Review reusable evidence and test assets", "kb", "kbLoad"],
];

let _productCommandMatches = [];
let _productCommandActive = 0;

function productShellPageChanged(page) {
  const meta = PRODUCT_PAGE_META[page] || ["Workspace", page || "Portal"];
  document.title = `${meta[1]} · Oracle AI Assistant`;
}

// Topbar environment pill. Always names an environment: the project's
// presentation environment if set, else its first registered environment
// profile (the instance name), else "UAT" — same default used everywhere
// else this falls back (Project Overview's Environment field, Run History's
// environment column). Never shows an empty state.
async function productShellSetEnvironment(name, projectId) {
  const pill = document.getElementById("product-environment-context");
  if (!pill) return;
  const label = pill.querySelector("span");
  if (!label) return;
  let clean = (name || "").trim();
  if (!clean && projectId) {
    try {
      const res = await _apiFetch(`/api/copilot/projects/${projectId}/environments`);
      if (res.ok) {
        const profiles = await res.json();
        clean = ((profiles[0] && profiles[0].name) || "").trim();
      }
    } catch (e) { /* fall through to the default */ }
  }
  clean = clean || "UAT";
  label.textContent = `Environment · ${clean}`;
  pill.title = `Environment context: ${clean}`;
}

async function productShellInit(user) {
  productShellPageChanged(typeof _currentPage === "string" ? _currentPage : "testgen");
  const select = document.getElementById("product-project-context");
  if (!select || select.dataset.loaded === "1") return;
  try {
    const response = await _apiFetch("/api/copilot/projects");
    if (!response.ok) { productShellSetEnvironment(""); return; }
    const projects = await response.json();
    projects.forEach(project => {
      const option = document.createElement("option");
      option.value = String(project.id);
      option.textContent = project.name || `Project ${project.id}`;
      select.appendChild(option);
    });
    // Project Overview no longer shows a list page for a single-project
    // account (see pdInit) — its own "+ New Project" button disappears with
    // that page's chrome, so this topbar switcher is now the one place every
    // account (1 project or many) can start a second project.
    const newProjectOption = document.createElement("option");
    newProjectOption.value = "__new__";
    newProjectOption.textContent = "+ New project…";
    select.appendChild(newProjectOption);
    select.dataset.loaded = "1";
    // Shares the one project-list cache with portal.js's pdInit/pdOpenDetail
    // so a page reached before pdInit runs (e.g. clicking a nav item first)
    // still knows whether this is a single-project account.
    if (typeof _pdProjectsCache !== "undefined" && Array.isArray(_pdProjectsCache) && !_pdProjectsCache.length) {
      _pdProjectsCache = projects;
    }
    // A single-project account (every demo account, and most real customer
    // accounts early on) has nothing to pick — showing "All projects" here
    // reads as "you haven't selected your project yet" even though the rest
    // of the shell (Project Overview, Automation, Generate Tests, etc.) is
    // already scoped to it. Pre-select it so the topbar reflects that.
    // Setting .value programmatically does not fire 'change', so this never
    // triggers the navigation the listener below performs for a real user pick.
    if (projects.length === 1) {
      select.value = String(projects[0].id);
    }
    select.addEventListener("change", () => {
      if (!select.value) return;
      if (select.value === "__new__") {
        navigateTo("projects");
        if (typeof pdManageProjects === "function") pdManageProjects();
        select.value = projects.length === 1 ? String(projects[0].id) : "";
        return;
      }
      navigateTo("projects");
      if (typeof pdOpenDetail === "function") pdOpenDetail(Number(select.value));
    });
    // Seed the environment pill before any project is opened: the list route
    // doesn't carry presentation fields, so fetch the first project's detail
    // (demo accounts have exactly one project, so this is their environment).
    if (projects.length) {
      const detail = await _apiFetch(`/api/copilot/projects/${projects[0].id}`);
      if (detail.ok) {
        const project = await detail.json();
        productShellSetEnvironment(project.presentation && project.presentation.environment, projects[0].id);
      }
    }
  } catch (error) {
    console.warn("[product-shell] project context unavailable", error);
  }
  const topbar = document.getElementById("product-topbar");
  if (topbar && user && user.username) topbar.title = `Signed in as ${user.username}`;
}

function productCommandOpen() {
  const overlay = document.getElementById("product-command-overlay");
  const input = document.getElementById("product-command-input");
  if (!overlay || !input) return;
  overlay.classList.remove("hidden");
  input.value = "";
  _productCommandRender("");
  setTimeout(() => input.focus(), 0);
}


function productCommandClose() {
  document.getElementById("product-command-overlay")?.classList.add("hidden");
}

function _productCommandRender(query) {
  const results = document.getElementById("product-command-results");
  if (!results) return;
  const visiblePages = new Set(Array.from(document.querySelectorAll(".nav-item[data-page]:not(.hidden)"), el => el.dataset.page));
  const needle = String(query || "").trim().toLowerCase();
  _productCommandMatches = PRODUCT_COMMANDS.filter(command => {
    return visiblePages.has(command[2]) && (!needle || `${command[0]} ${command[1]}`.toLowerCase().includes(needle));
  });
  _productCommandActive = Math.min(_productCommandActive, Math.max(0, _productCommandMatches.length - 1));
  results.replaceChildren();
  if (!_productCommandMatches.length) {
    const empty = document.createElement("div");
    empty.className = "product-command-empty";
    empty.textContent = "No matching page or action";
    results.appendChild(empty);
    return;
  }
  _productCommandMatches.forEach((command, index) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = `product-command-result${index === _productCommandActive ? " active" : ""}`;
    const text = document.createElement("span");
    const title = document.createElement("strong");
    title.textContent = command[0];
    const description = document.createElement("small");
    description.textContent = command[1];
    text.append(title, description);
    const arrow = document.createElement("b");
    arrow.textContent = "→";
    button.append(text, arrow);
    button.addEventListener("click", () => _productCommandRun(command));
    results.appendChild(button);
  });
}

function _productCommandRun(command) {
  productCommandClose();
  navigateTo(command[2]);
  if (command[3] && typeof window[command[3]] === "function") window[command[3]]();
}

document.addEventListener("DOMContentLoaded", () => {
  const input = document.getElementById("product-command-input");
  input?.addEventListener("input", event => _productCommandRender(event.target.value));
  input?.addEventListener("keydown", event => {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const delta = event.key === "ArrowDown" ? 1 : -1;
      _productCommandActive = (_productCommandActive + delta + _productCommandMatches.length) % Math.max(1, _productCommandMatches.length);
      _productCommandRender(input.value);
    } else if (event.key === "Enter" && _productCommandMatches[_productCommandActive]) {
      _productCommandRun(_productCommandMatches[_productCommandActive]);
    } else if (event.key === "Escape") productCommandClose();
  });
  document.addEventListener("keydown", event => {
    if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
      event.preventDefault();
      productCommandOpen();
    } else if (event.key === "Escape") productCommandClose();
  });
});

