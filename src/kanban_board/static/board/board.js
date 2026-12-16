// @ts-check
/**
 * Board view entrypoint: initializes shared shell, delegated data-action
 * listeners, keyboard shortcuts, and initial board/commit loading.
 */

import { byId, el, initSharedShell, showToast } from "../shared/shared.js";
import {
  addTagsFromInput,
  closeModal,
  deleteModalCard,
  openCardById,
  openModal,
  renderCommitPicker,
  saveModalCard,
  setMdMode,
  syncAssigneePickerUI,
  syncCategoryPickerUI,
  syncPhasePickerUI,
  syncTypeVisuals,
} from "./board-modal.js";
import {
  populateAssigneeFilter,
  populateAssigneeSuggestions,
  populateCategoryFilter,
  populatePhaseFilter,
  refreshMetaDatalists,
  renderBoard,
  renderTypeFilters,
  setSyncState,
  updateStats,
} from "./board-render.js";
import {
  allKnownCategories,
  allKnownPhases,
  API,
  CFG,
  COLUMNS,
  IS_HTTP,
  loadOfflineBoard,
  loadStaticDefaults,
  persistItem,
  state,
} from "./board-state.js";
import {
  closeTaxonomyModal,
  openTaxonomyModal,
  renderTaxonomyModal,
  renderTaxSwatches,
  submitNewTaxonomy,
} from "./board-taxonomy.js";

/** @typedef {import("../types.d.ts").BoardCallbacks} BoardCallbacks */
/** @typedef {import("../types.d.ts").KanbanBoard} KanbanBoard */

/**
 * Move a card across columns and persist the update.
 * @param {string} id
 * @param {string} newStatus
 * @returns {Promise<void>}
 */
async function moveCardTo(id, newStatus) {
  const item = state.board.items.find((i) => i.id === id);
  if (!item || item.status === newStatus) return;
  try {
    await persistItem({ ...item, status: newStatus });
    renderAll();
    const colLabel = COLUMNS.find((c) => c.id === newStatus)?.label || newStatus;
    showToast(`Moved ${id} -> ${colLabel}`);
  } catch (err) {
    console.debug("Failed to persist card move:", err);
    showToast("Could not save move");
  }
}

/** @type {BoardCallbacks} */
const boardCallbacks = {
  onOpenModal: (item, isNew) => openModal(item, isNew),
  onOpenCardById: (cardId) => openCardById(cardId),
  onMoveCard: moveCardTo,
  onFilterChanged: () => renderBoard(boardCallbacks),
};

function renderAll() {
  renderTypeFilters(() => renderBoard(boardCallbacks));
  refreshMetaDatalists();
  populateCategoryFilter();
  populatePhaseFilter();
  populateAssigneeFilter();
  populateAssigneeSuggestions();
  updateStats();
  renderBoard(boardCallbacks);
  const taxModal = byId("taxonomy-modal");
  if (taxModal && taxModal.classList.contains("open")) {
    renderTaxonomyModal(renderAll);
  }
}

async function loadRepoCommits() {
  if (!IS_HTTP) return;
  try {
    const res = await fetch(`${API}/commits?limit=80`, { cache: "no-store" });
    if (!res.ok) return;
    const data = /** @type {{
      commits?: import("../types.d.ts").KanbanCommit[],
      contributors?: string[],
      current_contributor?: string,
      repo_url?: string,
    }} */ (await res.json());
    state.repoCommits = Array.isArray(data.commits) ? data.commits : [];
    state.repoContributors = Array.isArray(data.contributors) ? data.contributors : [];
    state.currentContributor = String(data.current_contributor || "").trim();
    if (data.repo_url && !state.board.repo_url) state.board.repo_url = data.repo_url;
    populateAssigneeSuggestions();
  } catch (err) {
    console.debug("Failed to fetch repository commits:", err);
  }
}

async function loadBoard() {
  if (IS_HTTP) {
    try {
      const res = await fetch(API, { cache: "no-store" });
      if (res.ok) {
        state.board = /** @type {KanbanBoard} */ (await res.json());
        const heading = byId("board-heading");
        if (heading && state.board.project) {
          heading.textContent = `${state.board.project} — Roadmap & Bugs`;
        }
        setSyncState(true, `Synced · ${CFG.dataLabel}`);
        renderAll();
        loadRepoCommits();
        return;
      }
    } catch (err) {
      console.debug("Board API unreachable, falling back to offline cache:", err);
    }
  }
  const cached = loadOfflineBoard();
  if (cached) {
    state.board = cached;
    setSyncState(false, "Offline cache · Export JSON to commit");
    renderAll();
    return;
  }
  setSyncState(false, "Offline mode · start local board server to sync");
  renderAll();
}

function exportBoardJson() {
  const blob = new Blob([JSON.stringify(state.board, null, 2) + "\n"], {
    type: "application/json",
  });
  const anchor = el("a", {
    attrs: { href: URL.createObjectURL(blob), download: "roadmap.json" },
  });
  anchor.click();
  URL.revokeObjectURL(anchor.href);
  showToast("Downloaded roadmap.json");
}

function wireMarkdownPreviewClicks() {
  /** @type {Array<["desc" | "repro", string]>} */
  const previews = [
    ["desc", "f-desc-preview"],
    ["repro", "f-repro-preview"],
  ];
  for (const [field, previewId] of previews) {
    const previewEl = byId(previewId);
    if (!previewEl) continue;
    previewEl.addEventListener("click", (ev) => {
      const target = ev.target instanceof Element ? ev.target : null;
      if (!target) return;
      const refBtn = target.closest("[data-open-card]");
      if (refBtn instanceof HTMLElement && refBtn.dataset.openCard) {
        ev.stopPropagation();
        openCardById(refBtn.dataset.openCard);
        return;
      }
      if (target.closest("a") || target.closest("input") || target.closest("button")) {
        return;
      }
      setMdMode(field, "write");
    });
  }
}

function wireFormAndFilterEvents() {
  byId("f-type")?.addEventListener("change", syncTypeVisuals);
  byId("f-assignee")?.addEventListener("input", syncAssigneePickerUI);
  byId("f-category")?.addEventListener("input", syncCategoryPickerUI);
  byId("f-phase")?.addEventListener("input", syncPhasePickerUI);
  byId("f-tag-input")?.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter") {
      ev.preventDefault();
      addTagsFromInput();
    }
  });
  byId("commit-search")?.addEventListener("input", renderCommitPicker);
  byId("card-modal")?.addEventListener("click", (ev) => {
    if (ev.target instanceof HTMLElement && ev.target.id === "card-modal") {
      closeModal();
    }
  });
  byId("taxonomy-modal")?.addEventListener("click", (ev) => {
    if (ev.target instanceof HTMLElement && ev.target.id === "taxonomy-modal") {
      closeTaxonomyModal();
    }
  });
  byId("tax-new-color")?.addEventListener("input", renderTaxSwatches);
  byId("tax-new-name")?.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter") {
      ev.preventDefault();
      submitNewTaxonomy(renderAll);
    }
  });

  byId("search-input")?.addEventListener("input", (ev) => {
    const inp = /** @type {HTMLInputElement} */ (ev.target);
    state.searchQuery = inp.value.trim().toLowerCase();
    renderBoard(boardCallbacks);
  });
  byId("category-filter")?.addEventListener("change", (ev) => {
    state.activeCategory = /** @type {HTMLSelectElement} */ (ev.target).value;
    renderBoard(boardCallbacks);
  });
  byId("phase-filter")?.addEventListener("change", (ev) => {
    state.activePhase = /** @type {HTMLSelectElement} */ (ev.target).value;
    renderBoard(boardCallbacks);
  });
  byId("assignee-filter")?.addEventListener("change", (ev) => {
    state.activeAssignee = /** @type {HTMLSelectElement} */ (ev.target).value;
    renderBoard(boardCallbacks);
  });
  byId("prio-filter")?.addEventListener("change", (ev) => {
    state.activePrio = /** @type {HTMLSelectElement} */ (ev.target).value;
    renderBoard(boardCallbacks);
  });

  document.addEventListener("keydown", (ev) => {
    const taxModal = byId("taxonomy-modal");
    if (ev.key === "Escape" && taxModal?.classList.contains("open")) {
      closeTaxonomyModal();
      return;
    }
    const cardModal = byId("card-modal");
    if (!cardModal?.classList.contains("open")) return;
    if (ev.key === "Escape") closeModal();
    if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === "s") {
      ev.preventDefault();
      saveModalCard(renderAll);
    }
  });
}

function seedStaticDatalists() {
  const heading = byId("board-heading");
  if (heading) heading.textContent = `${CFG.project} — Roadmap & Bugs`;
  const dataLabel = byId("data-file-label");
  if (dataLabel) dataLabel.textContent = CFG.dataLabel;

  /** @type {Array<[string, string[]]>} */
  const lists = [
    ["category-suggestions", CFG.suggestedCategories || []],
    ["phase-suggestions", CFG.suggestedPhases || []],
    ["tag-suggestions", CFG.suggestedTags || []],
  ];
  for (const [id, values] of lists) {
    const dl = byId(id);
    if (!dl) continue;
    values.forEach((val) => dl.appendChild(el("option", { attrs: { value: val } })));
  }
}

async function bootstrap() {
  seedStaticDatalists();
  initSharedShell({
    "new-feature": () => {
      openModal(
        {
          type: "feature",
          status: "planned",
          priority: "P1",
          phase: state.activePhase !== "all" ? state.activePhase : allKnownPhases()[0] || "",
          category:
            state.activeCategory !== "all"
              ? state.activeCategory
              : allKnownCategories()[0] || "",
          tags: [],
          commits: [],
        },
        true
      );
    },
    "new-bug": () => {
      openModal(
        {
          type: "bug",
          status: "backlog",
          priority: "P1",
          phase: state.activePhase !== "all" ? state.activePhase : allKnownPhases()[0] || "",
          category: state.activeCategory !== "all" ? state.activeCategory : "",
          tags: ["bug"],
          commits: [],
        },
        true
      );
    },
    "open-taxonomy": () => openTaxonomyModal("category", renderAll),
    "close-taxonomy": () => closeTaxonomyModal(),
    "switch-tax-tab": (target) => {
      const kind = target.dataset.taxKind;
      if (kind === "category" || kind === "phase" || kind === "type") {
        openTaxonomyModal(kind, renderAll);
      }
    },
    "submit-taxonomy": () => {
      submitNewTaxonomy(renderAll);
    },
    "export-board": () => exportBoardJson(),
    "reload-board": () => {
      loadBoard().then(() => showToast("Reloaded roadmap"));
    },
    "copy-card-id": (target) => {
      const id = target.dataset.copyId;
      if (!id || !navigator.clipboard) return;
      navigator.clipboard
        .writeText(id)
        .then(() => showToast(`Copied ${id}`))
        .catch((err) => console.debug("Clipboard copy failed:", err));
    },
    "close-card-modal": () => closeModal(),
    "md-mode": (target) => {
      const field = target.dataset.field;
      const mode = target.dataset.mode;
      if (
        (field === "desc" || field === "repro") &&
        (mode === "preview" || mode === "write")
      ) {
        setMdMode(field, mode);
      }
    },
    "add-tag": () => addTagsFromInput(),
    "save-card": () => {
      saveModalCard(renderAll);
    },
    "delete-card": () => {
      deleteModalCard(renderAll);
    },
  });
  wireMarkdownPreviewClicks();
  wireFormAndFilterEvents();
  await loadStaticDefaults();
  await loadBoard();
}

bootstrap();
