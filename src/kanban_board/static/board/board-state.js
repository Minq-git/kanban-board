// @ts-check
/**
 * Board runtime configuration, state container, API/offline persistence,
 * taxonomy color helpers, and filtering predicates.
 */

import { safeStorageGet, safeStorageSet } from "../shared/shared.js";

/** @typedef {import("../types.d.ts").BoardDefaults} BoardDefaults */
/** @typedef {import("../types.d.ts").KanbanBoard} KanbanBoard */
/** @typedef {import("../types.d.ts").KanbanCommit} KanbanCommit */
/** @typedef {import("../types.d.ts").KanbanConfig} KanbanConfig */
/** @typedef {import("../types.d.ts").KanbanItem} KanbanItem */
/** @typedef {import("../types.d.ts").KanbanNamedTaxonomy} KanbanNamedTaxonomy */
/** @typedef {import("../types.d.ts").KanbanTypeDef} KanbanTypeDef */
/** @typedef {import("../types.d.ts").TagThemeColors} TagThemeColors */
/** @typedef {import("../types.d.ts").TaxonomyMutationPayload} TaxonomyMutationPayload */

/** @type {BoardDefaults} */
export const BOARD_DEFAULTS = {
  project: "Project Roadmap",
  itemPrefix: "TASK",
  bugPrefix: "BUG",
  dataLabel: "docs/roadmap.json",
  apiPrefix: "/api/roadmap",
  columns: [
    { id: "backlog", label: "Backlog" },
    { id: "planned", label: "Planned / Next" },
    { id: "in_progress", label: "In Progress" },
    { id: "testing", label: "Testing / QA" },
    { id: "done", label: "Done" },
  ],
  hexPalette: [
    "#38bdf8", "#a78bfa", "#34d399", "#fbbf24", "#f43f5e",
    "#3b82f6", "#f97316", "#10b981", "#ec4899", "#84cc16",
  ],
  defaultTypeDefs: [
    { id: "feature", label: "Feature", color: "#38bdf8" },
    { id: "bug", label: "Bug", color: "#f87171" },
    { id: "hardware", label: "Hardware", color: "#fbbf24" },
    { id: "chore", label: "Chore", color: "#a78bfa" },
  ],
  suggestedPhases: ["Phase 1", "Phase 2", "Phase 3", "Phase 4"],
  suggestedCategories: [
    "Software", "Hardware", "Privacy & Security", "Productionization", "QA",
  ],
  suggestedTags: ["frontend", "backend", "api", "docs", "testing", "infra"],
  taxonomyCopy: {
    subtitles: {
      category: "Rename, recolor, add, or remove categories across the board and all matching cards.",
      phase: "Rename, recolor, add, or remove phases across the board and all matching cards.",
      type: "Customize card type labels and badge/accent colors (or add/remove custom card types).",
    },
    placeholders: {
      category: "Add new category (e.g. Research)...",
      phase: "Add new phase (e.g. Phase 5)...",
      type: "Add new card type (e.g. Research)...",
    },
  },
};

/**
 * Parse embedded runtime config JSON from the page shell.
 * @returns {Partial<KanbanConfig>}
 */
function readPageConfigJson() {
  if (window.__KANBAN_CONFIG__) return window.__KANBAN_CONFIG__;
  const el = document.getElementById("kanban-config");
  if (!el || !el.textContent) return {};
  try {
    return /** @type {Partial<KanbanConfig>} */ (JSON.parse(el.textContent));
  } catch (err) {
    console.debug("Failed to parse #kanban-config JSON:", err);
    return {};
  }
}

/** @type {KanbanConfig} */
export const CFG = {
  project: BOARD_DEFAULTS.project,
  itemPrefix: BOARD_DEFAULTS.itemPrefix,
  bugPrefix: BOARD_DEFAULTS.bugPrefix,
  dataLabel: BOARD_DEFAULTS.dataLabel,
  apiPrefix: BOARD_DEFAULTS.apiPrefix,
  columns: BOARD_DEFAULTS.columns,
  suggestedPhases: BOARD_DEFAULTS.suggestedPhases,
  suggestedCategories: BOARD_DEFAULTS.suggestedCategories,
  suggestedTags: BOARD_DEFAULTS.suggestedTags,
  ...readPageConfigJson(),
};

export const COLUMNS = CFG.columns;
export const API = CFG.apiPrefix.replace(/\/+$/, "");
export const CSRF_TOKEN = String(CFG.csrfToken || "");
export const CSRF_HEADER = String(CFG.csrfHeader || "X-Kanban-Token");
export const LS_BACKUP_KEY = "kanban_board_offline_v1:" + CFG.dataLabel;
export const IS_HTTP =
  window.location.protocol === "http:" || window.location.protocol === "https:";
export const PROTECTED_TYPES = new Set(["feature", "bug"]);

export const state = {
  /** @type {KanbanBoard} */
  board: {
    version: 1,
    project: CFG.project,
    repo_url: "",
    columns: COLUMNS,
    items: [],
  },
  /** @type {KanbanCommit[]} */
  repoCommits: [],
  /** @type {string[]} */
  repoContributors: [],
  currentContributor: "",
  apiOnline: false,
  activeType: "all",
  activeCategory: "all",
  activePhase: "all",
  activeAssignee: "all",
  activePrio: "all",
  searchQuery: "",
  /** @type {KanbanCommit[]} */
  modalCommits: [],
  /** @type {string[]} */
  modalTags: [],
  /** @type {string | null} */
  draggedId: null,
  /** @type {"category" | "phase" | "type"} */
  activeTaxKind: "category",
};

/**
 * Load static board defaults JSON from the packaged data file when served over HTTP.
 * @returns {Promise<void>}
 */
export async function loadStaticDefaults() {
  if (!IS_HTTP) return;
  try {
    const res = await fetch(new URL("./board-data.json", import.meta.url), {
      cache: "no-store",
    });
    if (!res.ok) return;
    const data = /** @type {Partial<BoardDefaults>} */ (await res.json());
    if (Array.isArray(data.hexPalette) && data.hexPalette.length) {
      BOARD_DEFAULTS.hexPalette = data.hexPalette;
    }
    if (Array.isArray(data.defaultTypeDefs) && data.defaultTypeDefs.length) {
      BOARD_DEFAULTS.defaultTypeDefs = data.defaultTypeDefs;
    }
    if (data.taxonomyCopy) {
      BOARD_DEFAULTS.taxonomyCopy = data.taxonomyCopy;
    }
  } catch (err) {
    console.debug("Using built-in board defaults:", err);
  }
}

/**
 * Validate a 6-digit hex color or return fallback.
 * @param {unknown} raw
 * @param {string} [fallback]
 * @returns {string}
 */
export function sanitizeHex(raw, fallback = "#38bdf8") {
  const s = String(raw || "").trim().toLowerCase();
  if (/^#[0-9a-f]{6}$/.test(s)) return s;
  const fb = String(fallback || "").trim().toLowerCase();
  return /^#[0-9a-f]{6}$/.test(fb) ? fb : "#38bdf8";
}

/**
 * @param {string} hex
 * @returns {[number, number, number]}
 */
function hexToRgb(hex) {
  const h = sanitizeHex(hex);
  return [
    parseInt(h.slice(1, 3), 16),
    parseInt(h.slice(3, 5), 16),
    parseInt(h.slice(5, 7), 16),
  ];
}

/**
 * @param {string} hex
 * @param {[number, number, number]} targetRgb
 * @param {number} ratio
 * @returns {string}
 */
function mixRgbHex(hex, targetRgb, ratio) {
  const [r, g, b] = hexToRgb(hex);
  const mr = Math.round(r + (targetRgb[0] - r) * ratio);
  const mg = Math.round(g + (targetRgb[1] - g) * ratio);
  const mb = Math.round(b + (targetRgb[2] - b) * ratio);
  return (
    "#" +
    [mr, mg, mb]
      .map((v) => Math.max(0, Math.min(255, v)).toString(16).padStart(2, "0"))
      .join("")
  );
}

/**
 * Compute light/dark readable tag colors from a base hex color.
 * @param {string} hex
 * @returns {TagThemeColors}
 */
export function tagThemeColors(hex) {
  const clean = sanitizeHex(hex);
  const [r, g, b] = hexToRgb(clean);
  return {
    hex: clean,
    rgb: `${r}, ${g}, ${b}`,
    darkText: mixRgbHex(clean, [241, 245, 249], 0.34),
    lightText: mixRgbHex(clean, [15, 23, 42], 0.42),
  };
}

/**
 * @param {string} name
 * @returns {string}
 */
export function hashColorFromName(name) {
  const low = String(name || "").trim().toLowerCase();
  let sum = 0;
  for (let i = 0; i < low.length; i++) sum += low.charCodeAt(i);
  const pal = BOARD_DEFAULTS.hexPalette;
  return pal[sum % pal.length];
}

/**
 * @returns {KanbanTypeDef[]}
 */
export function boardTypes() {
  if (Array.isArray(state.board.types) && state.board.types.length) {
    return state.board.types;
  }
  return BOARD_DEFAULTS.defaultTypeDefs;
}

/**
 * @param {string} typeId
 * @returns {KanbanTypeDef}
 */
export function lookupTypeDef(typeId) {
  const idLow = String(typeId || "feature").trim().toLowerCase();
  const found = boardTypes().find((t) => String(t.id || "").toLowerCase() === idLow);
  if (found) {
    return {
      id: found.id,
      label: found.label || found.id,
      color: sanitizeHex(found.color),
    };
  }
  return {
    id: idLow || "feature",
    label: idLow || "feature",
    color: hashColorFromName(idLow),
  };
}

/**
 * @param {string | undefined} phaseName
 * @returns {string}
 */
export function phaseColorHex(phaseName) {
  const raw = String(phaseName || "").trim();
  if (!raw) return "";
  const low = raw.toLowerCase();
  const hit = (state.board.phases || []).find(
    (p) => String(p.name || "").toLowerCase() === low
  );
  if (hit && hit.color) return sanitizeHex(hit.color);
  const numMatch = low.match(/\bphase\s*(\d+)\b/);
  if (numMatch) {
    const pal = BOARD_DEFAULTS.hexPalette;
    return pal[(Math.max(1, Number(numMatch[1])) - 1) % pal.length];
  }
  return hashColorFromName(low);
}

/**
 * @param {string | undefined} catName
 * @returns {string}
 */
export function catColorHex(catName) {
  const raw = String(catName || "").trim();
  if (!raw) return "";
  const low = raw.toLowerCase();
  const hit = (state.board.categories || []).find(
    (c) => String(c.name || "").toLowerCase() === low
  );
  if (hit && hit.color) return sanitizeHex(hit.color);
  if (/\b(privacy|security|safety|compliance|hardening)\b/.test(low)) return "#f43f5e";
  if (/\b(hardware|pcb|cad|enclosure|sensors?)\b/.test(low)) return "#f97316";
  if (/\b(production|ops|infra|deploy|release|ota)\b/.test(low)) return "#eab308";
  if (/\b(qa|test|testing|verify|verification)\b/.test(low)) return "#10b981";
  if (/\b(software|app|live|memory|companion)\b/.test(low)) return "#3b82f6";
  return hashColorFromName(low);
}

/**
 * @param {HTMLElement} node
 * @param {string} hex
 * @returns {void}
 */
export function applyTagColorVars(node, hex) {
  if (!hex) return;
  const c = tagThemeColors(hex);
  node.style.setProperty("--tag-rgb", c.rgb);
  node.style.setProperty("--tag-dark", c.darkText);
  node.style.setProperty("--tag-light", c.lightText);
  node.style.setProperty("--tag-dot", c.hex);
}

/**
 * @returns {string[]}
 */
export function allKnownPhases() {
  const seen = new Set();
  /** @type {string[]} */
  const out = [];
  /** @param {unknown} val */
  const add = (val) => {
    const cleaned = String(val || "").trim();
    if (cleaned && !seen.has(cleaned.toLowerCase())) {
      seen.add(cleaned.toLowerCase());
      out.push(cleaned);
    }
  };
  (state.board.phases || []).forEach((p) => add(typeof p === "string" ? p : p.name));
  (state.board.items || []).forEach((it) => add(it.phase));
  return out;
}

/**
 * @returns {string[]}
 */
export function allKnownCategories() {
  const seen = new Set();
  /** @type {string[]} */
  const out = [];
  /** @param {unknown} val */
  const add = (val) => {
    const cleaned = String(val || "").trim();
    if (cleaned && !seen.has(cleaned.toLowerCase())) {
      seen.add(cleaned.toLowerCase());
      out.push(cleaned);
    }
  };
  (state.board.categories || []).forEach((c) => add(typeof c === "string" ? c : c.name));
  (state.board.items || []).forEach((it) => add(it.category));
  return out;
}

/**
 * @returns {string[]}
 */
export function allKnownContributors() {
  /** @type {Set<string>} */
  const set = new Set();
  if (state.currentContributor) set.add(state.currentContributor);
  (state.repoContributors || []).forEach((c) => {
    if (c) set.add(c);
  });
  (state.board.items || []).forEach((i) => {
    if (i.assignee) set.add(i.assignee);
  });
  return Array.from(set).sort((a, b) => a.localeCompare(b));
}

/**
 * @param {string} cardId
 * @returns {KanbanItem | null}
 */
export function findCardById(cardId) {
  const want = String(cardId || "").trim().toUpperCase();
  if (!want) return null;
  return (
    (state.board.items || []).find(
      (it) => String(it.id || "").toUpperCase() === want
    ) || null
  );
}

/**
 * @param {string} statusId
 * @returns {string}
 */
export function statusLabel(statusId) {
  const col = COLUMNS.find((c) => c.id === statusId);
  return col ? col.label : String(statusId || "");
}

/**
 * @param {string} sha
 * @returns {string}
 */
export function commitUrl(sha) {
  const base = String(state.board.repo_url || "").trim();
  if (!/^https?:\/\/[^/\s@]+(?:\/[^\s]*)?$/i.test(base)) return "";
  if (!/^[0-9a-fA-F]{6,40}$/.test(String(sha || ""))) return "";
  return `${base.replace(/\/+$/, "")}/commit/${encodeURIComponent(sha)}`;
}

/**
 * @param {string} handle
 * @returns {string}
 */
export function contributorProfileUrl(handle) {
  const clean = String(handle || "").trim().replace(/^@+/, "");
  if (!clean || !/^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$/.test(clean)) {
    return "";
  }
  if (state.board.repo_url && /^https:\/\/github\.com\//i.test(state.board.repo_url)) {
    return `https://github.com/${encodeURIComponent(clean)}`;
  }
  return "";
}

/**
 * @param {string} handle
 * @returns {string}
 */
export function handleInitials(handle) {
  const clean = String(handle || "")
    .replace(/\[bot\]$/i, "")
    .replace(/[^A-Za-z0-9-]+/g, "");
  const parts = clean.split("-").filter(Boolean);
  if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
  return (clean.slice(0, 2) || "?").toUpperCase();
}

/**
 * @param {KanbanItem} item
 * @returns {boolean}
 */
export function matchesFilters(item) {
  if (state.activeType !== "all" && item.type !== state.activeType) return false;
  if (state.activeCategory !== "all" && (item.category || "") !== state.activeCategory) {
    return false;
  }
  if (state.activePhase !== "all" && (item.phase || "") !== state.activePhase) return false;
  if (state.activeAssignee === "__unassigned__" && (item.assignee || "").trim()) {
    return false;
  }
  if (
    state.activeAssignee !== "all" &&
    state.activeAssignee !== "__unassigned__" &&
    (item.assignee || "") !== state.activeAssignee
  ) {
    return false;
  }
  if (state.activePrio !== "all" && item.priority !== state.activePrio) return false;
  if (state.searchQuery) {
    const hay = [
      item.id,
      item.title,
      item.description || "",
      item.category || "",
      item.phase || "",
      item.assignee ? `@${item.assignee} ${item.assignee}` : "",
      ...(item.tags || []),
      ...(item.commits || []).flatMap((c) => [c.sha, c.subject, c.author || ""]),
    ]
      .join(" ")
      .toLowerCase();
    if (!hay.includes(state.searchQuery)) return false;
  }
  return true;
}

/**
 * @returns {Record<string, string>}
 */
function postHeaders() {
  /** @type {Record<string, string>} */
  const headers = { "Content-Type": "application/json" };
  if (CSRF_TOKEN) headers[CSRF_HEADER] = CSRF_TOKEN;
  return headers;
}

/**
 * @param {Partial<KanbanItem>} itemPayload
 * @returns {Promise<KanbanItem>}
 */
export async function persistItem(itemPayload) {
  if (state.apiOnline) {
    const res = await fetch(`${API}/items`, {
      method: "POST",
      headers: postHeaders(),
      body: JSON.stringify(itemPayload),
    });
    if (!res.ok) throw new Error("Save failed");
    const data = /** @type {{ item: KanbanItem, board: KanbanBoard }} */ (await res.json());
    state.board = data.board;
    return data.item;
  }
  const idx = state.board.items.findIndex((i) => i.id === itemPayload.id);
  const now = new Date().toISOString();
  if (idx >= 0) {
    state.board.items[idx] = {
      ...state.board.items[idx],
      ...itemPayload,
      updated_at: now,
    };
    safeStorageSet(LS_BACKUP_KEY, JSON.stringify(state.board));
    return state.board.items[idx];
  }
  const prefix = itemPayload.type === "bug" ? CFG.bugPrefix : CFG.itemPrefix;
  const nextNum = state.board.items.length + 1;
  /** @type {KanbanItem} */
  const created = {
    id: itemPayload.id || `${prefix}-${String(nextNum).padStart(3, "0")}`,
    title: itemPayload.title || "Untitled item",
    type: itemPayload.type || "feature",
    status: itemPayload.status || "planned",
    priority: itemPayload.priority || "P2",
    phase: itemPayload.phase || "",
    category: itemPayload.category || "",
    assignee: itemPayload.assignee || "",
    tags: itemPayload.tags || [],
    description: itemPayload.description || "",
    repro_steps: itemPayload.repro_steps || "",
    commits: itemPayload.commits || [],
    created_at: now,
    updated_at: now,
  };
  state.board.items.push(created);
  safeStorageSet(LS_BACKUP_KEY, JSON.stringify(state.board));
  return created;
}

/**
 * @param {string} id
 * @returns {Promise<void>}
 */
export async function removeItem(id) {
  if (state.apiOnline) {
    const res = await fetch(`${API}/items/delete`, {
      method: "POST",
      headers: postHeaders(),
      body: JSON.stringify({ id }),
    });
    if (!res.ok) throw new Error("Delete failed");
    const data = /** @type {{ board: KanbanBoard }} */ (await res.json());
    state.board = data.board;
    return;
  }
  state.board.items = state.board.items.filter((i) => i.id !== id);
  safeStorageSet(LS_BACKUP_KEY, JSON.stringify(state.board));
}

/**
 * @param {"category" | "phase" | "type"} kind
 * @returns {Array<KanbanNamedTaxonomy | KanbanTypeDef>}
 */
export function taxonomyItemsForKind(kind) {
  if (kind === "category") {
    if (Array.isArray(state.board.categories)) return state.board.categories;
    return allKnownCategories().map((n) => ({ name: n, color: catColorHex(n) }));
  }
  if (kind === "phase") {
    if (Array.isArray(state.board.phases)) return state.board.phases;
    return allKnownPhases().map((n) => ({ name: n, color: phaseColorHex(n) }));
  }
  return boardTypes();
}

/**
 * @param {TaxonomyMutationPayload} payload
 * @returns {Promise<void>}
 */
export async function applyTaxonomyMutation(payload) {
  if (state.apiOnline) {
    const res = await fetch(`${API}/taxonomy`, {
      method: "POST",
      headers: postHeaders(),
      body: JSON.stringify(payload),
    });
    const data = /** @type {{ board?: KanbanBoard, error?: string }} */ (
      await res.json().catch(() => ({}))
    );
    if (!res.ok || !data.board) throw new Error(data.error || "Update failed");
    state.board = data.board;
    return;
  }
  applyOfflineTaxonomyMutation(payload);
  safeStorageSet(LS_BACKUP_KEY, JSON.stringify(state.board));
}

/**
 * @param {TaxonomyMutationPayload} payload
 * @returns {void}
 */
function applyOfflineTaxonomyMutation(payload) {
  const { kind, action } = payload;
  if (kind === "category" || kind === "phase") {
    const listKey = kind === "category" ? "categories" : "phases";
    if (!Array.isArray(state.board[listKey])) {
      state.board[listKey] = /** @type {KanbanNamedTaxonomy[]} */ (
        taxonomyItemsForKind(kind).map((x) => ({ ...x }))
      );
    }
    const entries = /** @type {KanbanNamedTaxonomy[]} */ (state.board[listKey]);
    if (action === "delete") {
      const target = String(payload.name || "").trim().toLowerCase();
      state.board[listKey] = entries.filter((e) => e.name.toLowerCase() !== target);
      (state.board.items || []).forEach((it) => {
        if (String(it[kind] || "").toLowerCase() === target) it[kind] = "";
      });
      return;
    }
    const name = String(payload.name || "").trim();
    const oldName = String(payload.old_name || "").trim();
    const color = sanitizeHex(payload.color);
    const idx = entries.findIndex(
      (e) => e.name.toLowerCase() === (oldName || name).toLowerCase()
    );
    if (idx >= 0) {
      const prev = entries[idx].name;
      entries[idx] = { name, color };
      if (prev !== name) {
        (state.board.items || []).forEach((it) => {
          if (String(it[kind] || "").toLowerCase() === prev.toLowerCase()) it[kind] = name;
        });
      }
    } else {
      entries.push({ name, color });
    }
    return;
  }

  if (!Array.isArray(state.board.types)) {
    state.board.types = boardTypes().map((t) => ({ ...t }));
  }
  const entries = state.board.types;
  if (action === "delete") {
    const targetId = String(payload.id || "").trim().toLowerCase();
    if (PROTECTED_TYPES.has(targetId)) {
      throw new Error(`Built-in type '${targetId}' cannot be deleted.`);
    }
    state.board.types = entries.filter((t) => t.id !== targetId);
    (state.board.items || []).forEach((it) => {
      if (String(it.type || "").toLowerCase() === targetId) it.type = "feature";
    });
    return;
  }
  const label = String(payload.label || "").trim();
  const oldId = String(payload.old_id || "").trim().toLowerCase();
  const rawId = String(payload.id || label)
    .toLowerCase()
    .replace(/[^a-z0-9_]+/g, "_")
    .replace(/^_+|_+$/g, "")
    .slice(0, 24);
  const idx = entries.findIndex((t) => t.id === (oldId || rawId));
  const color = sanitizeHex(payload.color);
  if (idx >= 0) {
    const prevId = entries[idx].id;
    const finalId = PROTECTED_TYPES.has(prevId) ? prevId : rawId || prevId;
    entries[idx] = { id: finalId, label: label || entries[idx].label, color };
    if (prevId !== finalId) {
      (state.board.items || []).forEach((it) => {
        if (String(it.type || "").toLowerCase() === prevId) it.type = finalId;
      });
    }
  } else {
    entries.push({ id: rawId, label: label || rawId, color });
  }
}

/**
 * Load cached offline board if present.
 * @returns {KanbanBoard | null}
 */
export function loadOfflineBoard() {
  const cached = safeStorageGet(LS_BACKUP_KEY);
  if (!cached) return null;
  try {
    return /** @type {KanbanBoard} */ (JSON.parse(cached));
  } catch (err) {
    console.debug("Failed to parse cached offline board:", err);
    return null;
  }
}
