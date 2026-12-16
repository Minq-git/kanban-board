// @ts-check
/**
 * Customize Categories, Phases & Types modal with live color swatches,
 * safe DOM construction, and atomic board updates.
 */

import { byId, clearChildren, el, showToast } from "../shared/shared.js";
import {
  applyTaxonomyMutation,
  BOARD_DEFAULTS,
  PROTECTED_TYPES,
  sanitizeHex,
  state,
  taxonomyItemsForKind,
} from "./board-state.js";

/** @typedef {import("../types.d.ts").KanbanNamedTaxonomy} KanbanNamedTaxonomy */
/** @typedef {import("../types.d.ts").KanbanTypeDef} KanbanTypeDef */
/** @typedef {import("../types.d.ts").TaxonomyMutationPayload} TaxonomyMutationPayload */

/**
 * Count how many cards currently use a taxonomy entry.
 * @param {"category" | "phase" | "type"} kind
 * @param {string} key
 * @returns {number}
 */
function taxonomyCardCount(kind, key) {
  const low = String(key || "").toLowerCase();
  return (state.board.items || []).filter((it) => {
    if (kind === "category") return String(it.category || "").toLowerCase() === low;
    if (kind === "phase") return String(it.phase || "").toLowerCase() === low;
    return String(it.type || "").toLowerCase() === low;
  }).length;
}

export function renderTaxSwatches() {
  const box = byId("tax-new-swatches");
  const picker = /** @type {HTMLInputElement | null} */ (byId("tax-new-color"));
  if (!box || !picker) return;
  const cur = sanitizeHex(picker.value);
  clearChildren(box);
  BOARD_DEFAULTS.hexPalette.forEach((hex) => {
    const sw = el("button", {
      className: "tax-swatch" + (hex === cur ? " active" : ""),
      attrs: { type: "button", title: hex },
    });
    sw.style.background = hex;
    sw.addEventListener("click", () => {
      picker.value = hex;
      renderTaxSwatches();
    });
    box.appendChild(sw);
  });
}

/**
 * Render the taxonomy editor modal body for the active tab.
 * @param {() => void} onBoardUpdated
 * @returns {void}
 */
export function renderTaxonomyModal(onBoardUpdated) {
  const kind = state.activeTaxKind;
  document.querySelectorAll("#tax-tabs .mode-tab").forEach((btn) => {
    if (btn instanceof HTMLElement) {
      btn.classList.toggle("active", btn.dataset.taxKind === kind);
    }
  });
  const subEl = byId("tax-subtitle");
  if (subEl) subEl.textContent = BOARD_DEFAULTS.taxonomyCopy.subtitles[kind] || "";
  const newNameIn = /** @type {HTMLInputElement | null} */ (byId("tax-new-name"));
  if (newNameIn) {
    newNameIn.placeholder = BOARD_DEFAULTS.taxonomyCopy.placeholders[kind] || "";
  }

  const listEl = byId("tax-list");
  if (!listEl) return;
  const entries = taxonomyItemsForKind(kind);
  clearChildren(listEl);
  if (!entries.length) {
    listEl.appendChild(
      el("div", {
        className: "muted-note-padded",
        text: `No ${kind} items defined yet. Add one below.`,
      })
    );
  }

  entries.forEach((entry) => {
    const isType = kind === "type";
    const typeEntry = /** @type {KanbanTypeDef} */ (entry);
    const namedEntry = /** @type {KanbanNamedTaxonomy} */ (entry);
    const key = isType ? typeEntry.id : namedEntry.name;
    const labelVal = isType ? typeEntry.label : namedEntry.name;
    const count = taxonomyCardCount(kind, key);
    const protectedType = isType && PROTECTED_TYPES.has(typeEntry.id);

    const colorIn = el("input", {
      className: "tax-color-in",
      attrs: {
        type: "color",
        value: sanitizeHex(entry.color),
        title: "Pick color",
      },
    });
    const nameIn = el("input", {
      className: "tax-name-in",
      attrs: {
        type: "text",
        value: labelVal,
        maxlength: String(isType ? 40 : 64),
      },
    });
    const saveBtn = el("button", {
      className: "btn sm",
      text: "Save",
      attrs: { type: "button" },
    });
    const delBtn = el("button", {
      className: "btn danger-ghost sm",
      text: "Delete",
      attrs: {
        type: "button",
        disabled: protectedType,
        title: protectedType
          ? "Built-in type cannot be deleted (edit label or color instead)"
          : `Delete ${labelVal}`,
      },
    });

    const doSave = async () => {
      const nextName = nameIn.value.trim();
      const nextColor = sanitizeHex(colorIn.value);
      if (!nextName) {
        showToast("Name cannot be empty");
        nameIn.focus();
        return;
      }
      try {
        /** @type {TaxonomyMutationPayload} */
        const payload = isType
          ? {
              action: "upsert",
              kind: "type",
              old_id: typeEntry.id,
              id: typeEntry.id,
              label: nextName,
              color: nextColor,
            }
          : {
              action: "upsert",
              kind,
              old_name: namedEntry.name,
              name: nextName,
              color: nextColor,
            };
        await applyTaxonomyMutation(payload);
        onBoardUpdated();
        showToast(`Updated ${nextName}`);
      } catch (err) {
        const message = err instanceof Error ? err.message : "Update failed";
        showToast(message);
      }
    };

    saveBtn.addEventListener("click", doSave);
    colorIn.addEventListener("change", doSave);
    nameIn.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter") {
        ev.preventDefault();
        doSave();
      }
    });

    delBtn.addEventListener("click", async () => {
      if (protectedType) return;
      if (count > 0) {
        const warn = isType
          ? `Delete type "${labelVal}" and move ${count} card(s) to Feature?`
          : `Delete ${kind} "${labelVal}" and clear it from ${count} card(s)?`;
        if (!window.confirm(warn)) return;
      }
      try {
        /** @type {TaxonomyMutationPayload} */
        const payload = isType
          ? { action: "delete", kind: "type", id: typeEntry.id, replacement: "feature" }
          : { action: "delete", kind, name: namedEntry.name };
        await applyTaxonomyMutation(payload);
        onBoardUpdated();
        showToast(`Deleted ${labelVal}`);
      } catch (err) {
        const message = err instanceof Error ? err.message : "Delete failed";
        showToast(message);
      }
    });

    listEl.appendChild(
      el(
        "div",
        { className: "tax-row" },
        colorIn,
        nameIn,
        isType ? el("span", { className: "tax-id-tag mono", text: typeEntry.id }) : null,
        el("span", {
          className: "tax-count mono",
          text: `${count} card${count === 1 ? "" : "s"}`,
        }),
        saveBtn,
        delBtn
      )
    );
  });
  renderTaxSwatches();
}

/**
 * Open the Customize Fields & Colors modal on the requested tab.
 * @param {"category" | "phase" | "type"} kind
 * @param {() => void} onBoardUpdated
 * @returns {void}
 */
export function openTaxonomyModal(kind, onBoardUpdated) {
  state.activeTaxKind = kind;
  const usedCount = taxonomyItemsForKind(kind).length;
  const colorIn = /** @type {HTMLInputElement | null} */ (byId("tax-new-color"));
  const nameIn = /** @type {HTMLInputElement | null} */ (byId("tax-new-name"));
  const pal = BOARD_DEFAULTS.hexPalette;
  if (colorIn) colorIn.value = pal[usedCount % pal.length];
  if (nameIn) nameIn.value = "";
  renderTaxonomyModal(onBoardUpdated);
  const modal = byId("taxonomy-modal");
  if (modal) modal.classList.add("open");
  if (nameIn) setTimeout(() => nameIn.focus(), 40);
}

export function closeTaxonomyModal() {
  const modal = byId("taxonomy-modal");
  if (modal) modal.classList.remove("open");
}

/**
 * Submit a new category, phase, or card type from the add-entry form.
 * @param {() => void} onBoardUpdated
 * @returns {Promise<void>}
 */
export async function submitNewTaxonomy(onBoardUpdated) {
  const inp = /** @type {HTMLInputElement | null} */ (byId("tax-new-name"));
  const colorIn = /** @type {HTMLInputElement | null} */ (byId("tax-new-color"));
  if (!inp || !colorIn) return;
  const val = inp.value.trim();
  const color = sanitizeHex(colorIn.value);
  if (!val) {
    showToast("Enter a name first");
    inp.focus();
    return;
  }
  try {
    /** @type {TaxonomyMutationPayload} */
    const payload =
      state.activeTaxKind === "type"
        ? { action: "upsert", kind: "type", label: val, color }
        : { action: "upsert", kind: state.activeTaxKind, name: val, color };
    await applyTaxonomyMutation(payload);
    inp.value = "";
    onBoardUpdated();
    showToast(`Added ${val}`);
  } catch (err) {
    const message = err instanceof Error ? err.message : "Add failed";
    showToast(message);
  }
}
