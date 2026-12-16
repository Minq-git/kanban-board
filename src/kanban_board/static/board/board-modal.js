// @ts-check
/**
 * 2-column card detail modal: Markdown editor/preview, tags, linked cards,
 * git commit search/picker, and save/delete operations.
 */

import { byId, clearChildren, el, showToast } from "../shared/shared.js";
import { collectRelatedCards, renderMdFieldPreview } from "./board-markdown.js";
import { populateTypeSelect } from "./board-render.js";
import {
  allKnownCategories,
  allKnownContributors,
  allKnownPhases,
  applyTagColorVars,
  catColorHex,
  commitUrl,
  findCardById,
  lookupTypeDef,
  persistItem,
  phaseColorHex,
  removeItem,
  state,
  statusLabel,
  tagThemeColors,
} from "./board-state.js";

/** @typedef {import("../types.d.ts").KanbanItem} KanbanItem */

/** @param {string} id @returns {HTMLInputElement} */
function inputEl(id) {
  return /** @type {HTMLInputElement} */ (document.getElementById(id));
}

/** @param {string} id @returns {HTMLSelectElement} */
function selectEl(id) {
  return /** @type {HTMLSelectElement} */ (document.getElementById(id));
}

/** @param {string} id @returns {HTMLTextAreaElement} */
function textareaEl(id) {
  return /** @type {HTMLTextAreaElement} */ (document.getElementById(id));
}

/**
 * Sync category/phase live color swatch and 1-click suggestion pills.
 * @param {{
 *   inputId: string,
 *   dotId: string,
 *   boxId: string,
 *   values: string[],
 *   hexFn: (name: string) => string,
 *   baseClass: string,
 * }} opts
 * @returns {void}
 */
function syncTokenPicker({ inputId, dotId, boxId, values, hexFn, baseClass }) {
  const inp = inputEl(inputId);
  const dot = byId(dotId);
  const box = byId(boxId);
  if (!inp || !dot || !box) return;
  const current = inp.value.trim();
  dot.style.background = hexFn(current) || "var(--muted)";

  clearChildren(box);
  values.forEach((val) => {
    const isActive = current.toLowerCase() === val.toLowerCase();
    const btn = el("button", {
      className: `${baseClass}${isActive ? " active" : ""}`,
      text: val,
      attrs: { type: "button" },
    });
    const vHex = hexFn(val);
    if (vHex) applyTagColorVars(btn, vHex);
    btn.addEventListener("click", () => {
      inp.value = isActive ? "" : val;
      syncTokenPicker({ inputId, dotId, boxId, values, hexFn, baseClass });
    });
    box.appendChild(btn);
  });
}

export function syncPhasePickerUI() {
  syncTokenPicker({
    inputId: "f-phase",
    dotId: "phase-dot-live",
    boxId: "modal-phase-pills",
    values: allKnownPhases(),
    hexFn: phaseColorHex,
    baseClass: "tag phase-tag phase-pick-btn",
  });
}

export function syncCategoryPickerUI() {
  syncTokenPicker({
    inputId: "f-category",
    dotId: "cat-dot-live",
    boxId: "modal-category-pills",
    values: allKnownCategories(),
    hexFn: catColorHex,
    baseClass: "tag cat-tag cat-pick-btn",
  });
}

export function syncAssigneePickerUI() {
  const box = byId("modal-assignee-pills");
  const inp = inputEl("f-assignee");
  if (!box || !inp) return;
  const val = inp.value.trim().replace(/^@+/, "");
  const choices = allKnownContributors().slice(0, 6);
  clearChildren(box);
  choices.forEach((handle) => {
    const isActive = val.toLowerCase() === handle.toLowerCase();
    const btn = el("button", {
      className: "assignee-pill" + (isActive ? " active" : ""),
      text: handle === state.currentContributor ? `@${handle} (me)` : `@${handle}`,
      attrs: { type: "button" },
    });
    btn.addEventListener("click", () => {
      inp.value = isActive ? "" : handle;
      syncAssigneePickerUI();
    });
    box.appendChild(btn);
  });
}

export function syncTypeVisuals() {
  const t = selectEl("f-type").value;
  const typeDef = lookupTypeDef(t);
  const tc = tagThemeColors(typeDef.color);
  const badge = byId("modal-type-badge");
  if (badge) {
    badge.className = `badge type-${t}`;
    badge.textContent = typeDef.label || t;
    badge.style.background = `rgba(${tc.rgb}, 0.16)`;
    badge.style.color = tc.hex;
  }
  const reproField = byId("repro-field");
  if (reproField) reproField.classList.toggle("hidden", t !== "bug");
}

/**
 * Switch a Markdown field between preview and edit mode.
 * @param {"desc" | "repro"} prefix
 * @param {"preview" | "write"} mode
 * @returns {void}
 */
export function setMdMode(prefix, mode) {
  const previewEl = byId(`f-${prefix}-preview`);
  const editorEl = textareaEl(`f-${prefix}`);
  const hintEl = byId(`f-${prefix}-hint`);
  const tabPrev = byId(`${prefix}-tab-preview`);
  const tabWrite = byId(`${prefix}-tab-write`);
  if (!previewEl || !editorEl || !tabPrev || !tabWrite) return;
  const isWrite = mode === "write";

  if (!isWrite) {
    renderMdFieldPreview(
      editorEl,
      previewEl,
      prefix === "repro"
        ? "Click to add steps to reproduce..."
        : "Click to add Markdown description..."
    );
  }
  previewEl.classList.toggle("hidden", isWrite);
  editorEl.classList.toggle("hidden", !isWrite);
  if (hintEl) hintEl.classList.toggle("hidden", !isWrite);
  tabPrev.classList.toggle("active", !isWrite);
  tabWrite.classList.toggle("active", isWrite);
  if (isWrite) editorEl.focus();
}

export function renderModalTags() {
  const box = byId("modal-tag-chips");
  if (!box) return;
  clearChildren(box);
  if (!state.modalTags.length) {
    box.appendChild(el("span", { className: "muted-note", text: "No tags" }));
    return;
  }
  state.modalTags.forEach((tag, idx) => {
    const removeBtn = el("button", {
      text: "\u00d7",
      attrs: { type: "button", "aria-label": `Remove ${tag}` },
    });
    removeBtn.addEventListener("click", () => {
      state.modalTags.splice(idx, 1);
      renderModalTags();
    });
    box.appendChild(
      el("span", { className: "tag-pill-edit" }, `#${tag} `, removeBtn)
    );
  });
}

export function addTagsFromInput() {
  const inp = inputEl("f-tag-input");
  if (!inp) return;
  const raw = inp.value.trim();
  if (!raw) return;
  raw
    .split(",")
    .map((t) => t.trim().toLowerCase().replace(/^#/, ""))
    .filter(Boolean)
    .forEach((t) => {
      if (!state.modalTags.includes(t)) state.modalTags.push(t);
    });
  inp.value = "";
  renderModalTags();
}

/**
 * Render linked QA/related cards section in the modal.
 * @param {KanbanItem | null} item
 * @returns {void}
 */
export function renderModalLinkedCards(item) {
  const section = byId("linked-cards-section");
  const listEl = byId("linked-cards-list");
  const countEl = byId("linked-cards-count");
  if (!section || !listEl || !countEl) return;
  const related = item ? collectRelatedCards(item) : [];
  clearChildren(listEl);
  if (!related.length) {
    section.classList.add("hidden");
    countEl.textContent = "";
    return;
  }
  section.classList.remove("hidden");
  countEl.textContent = `${related.length} linked`;
  related.forEach(({ item: rel, role }) => {
    const roleLabel =
      role === "qa" ? "QA" : role === "verifies" ? "Verifies" : rel.category || "Related";
    const btn = el(
      "button",
      {
        className: "linked-card-chip",
        attrs: {
          type: "button",
          title: `Open ${rel.id} (${rel.category || rel.type} · ${statusLabel(rel.status)})`,
        },
      },
      el("span", { className: `linked-card-role rel-${role}`, text: roleLabel }),
      el("span", { className: "mono linked-card-id", text: rel.id }),
      el("span", { className: "linked-card-title", text: rel.title }),
      el("span", { className: "linked-card-status mono", text: statusLabel(rel.status) })
    );
    btn.addEventListener("click", () => openCardById(rel.id));
    listEl.appendChild(btn);
  });
}

export function renderLinkedCommits() {
  const list = byId("linked-commits-list");
  const badge = byId("commit-count-badge");
  if (!list || !badge) return;
  badge.textContent = state.modalCommits.length
    ? `${state.modalCommits.length} linked`
    : "";
  clearChildren(list);
  state.modalCommits.forEach((c, idx) => {
    const url = commitUrl(c.sha);
    const chip = url
      ? el("a", {
          className: "commit-chip mono",
          text: `\u2387 ${c.sha}`,
          attrs: { href: url, target: "_blank", rel: "noopener noreferrer" },
        })
      : el("span", { className: "commit-chip mono", text: `\u2387 ${c.sha}` });
    const unlinkBtn = el("button", {
      className: "unlink-btn",
      text: "\u00d7",
      attrs: { type: "button", title: "Unlink commit" },
    });
    unlinkBtn.addEventListener("click", () => {
      state.modalCommits.splice(idx, 1);
      renderLinkedCommits();
      renderCommitPicker();
    });
    const row = el(
      "div",
      { className: "linked-commit-row" },
      el(
        "div",
        { className: "linked-commit-main" },
        chip,
        el("span", {
          className: "linked-commit-subj",
          text: c.subject || "(no subject)",
          attrs: { title: c.subject || "" },
        })
      ),
      el(
        "div",
        { className: "inline-row" },
        c.author ? el("span", { className: "assignee-chip mono", text: `@${c.author}` }) : null,
        c.date ? el("span", { className: "linked-commit-date mono", text: c.date }) : null,
        unlinkBtn
      )
    );
    list.appendChild(row);
  });
}

export function renderCommitPicker() {
  const box = byId("commit-picker-list");
  const searchIn = inputEl("commit-search");
  if (!box || !searchIn) return;
  const rawQuery = searchIn.value.trim();
  const q = rawQuery.toLowerCase();

  clearChildren(box);
  if (!q) {
    box.classList.add("hidden");
    return;
  }

  box.classList.remove("hidden");
  const linkedSet = new Set(state.modalCommits.map((c) => c.sha.toLowerCase()));
  const matches = state.repoCommits
    .filter(
      (c) =>
        c.sha.toLowerCase().includes(q) ||
        c.subject.toLowerCase().includes(q) ||
        (c.author || "").toLowerCase().includes(q) ||
        c.date.includes(q)
    )
    .slice(0, 12);

  matches.forEach((c) => {
    const isLinked = linkedSet.has(c.sha.toLowerCase());
    const linkBtn = el("button", {
      className: "btn sm",
      text: isLinked ? "Linked" : "+ Link",
      attrs: { type: "button", disabled: isLinked },
    });
    linkBtn.addEventListener("click", () => {
      if (linkedSet.has(c.sha.toLowerCase())) return;
      /** @type {import("../types.d.ts").KanbanCommit} */
      const linkObj = { sha: c.sha, subject: c.subject, date: c.date };
      if (c.author) linkObj.author = c.author;
      state.modalCommits.push(linkObj);
      const assigneeIn = inputEl("f-assignee");
      if (assigneeIn && !assigneeIn.value.trim() && c.author) {
        assigneeIn.value = c.author;
        syncAssigneePickerUI();
      }
      searchIn.value = "";
      renderLinkedCommits();
      renderCommitPicker();
    });

    box.appendChild(
      el(
        "div",
        { className: "commit-pick-row" },
        el(
          "div",
          { className: "linked-commit-main" },
          el("span", { className: "mono commit-sha-text", text: c.sha }),
          el("span", {
            className: "linked-commit-subj",
            text: c.subject,
            attrs: { title: c.subject },
          })
        ),
        el(
          "div",
          { className: "inline-row" },
          c.author
            ? el("span", { className: "linked-commit-date mono", text: `@${c.author}` })
            : null,
          el("span", { className: "linked-commit-date mono", text: c.date }),
          linkBtn
        )
      )
    );
  });

  const isHexSha = /^[0-9a-fA-F]{6,40}$/.test(rawQuery);
  const shortSha = rawQuery.slice(0, 10);
  if (isHexSha && !matches.some((m) => m.sha.toLowerCase() === shortSha.toLowerCase())) {
    const already = linkedSet.has(shortSha.toLowerCase());
    const tagBtn = el("button", {
      className: "btn sm primary",
      text: already ? "Linked" : "+ Tag SHA",
      attrs: { type: "button", disabled: already },
    });
    tagBtn.addEventListener("click", () => {
      if (already) return;
      state.modalCommits.push({
        sha: shortSha,
        subject: "",
        date: new Date().toISOString().slice(0, 10),
      });
      searchIn.value = "";
      renderLinkedCommits();
      renderCommitPicker();
    });
    box.appendChild(
      el(
        "div",
        { className: "commit-pick-row" },
        el(
          "div",
          { className: "linked-commit-main" },
          el("span", { className: "mono commit-sha-ok", text: shortSha }),
          el("span", {
            className: "linked-commit-subj linked-commit-subj-muted",
            text: "Tag commit SHA manually",
          })
        ),
        tagBtn
      )
    );
  } else if (!matches.length) {
    box.appendChild(
      el("div", {
        className: "muted-note-padded",
        text: "No matching commits. Paste a 6–40 char hex SHA to tag manually.",
      })
    );
  }
}

/**
 * Open the 2-column task detail modal for an existing or new card.
 * @param {Partial<KanbanItem>} item
 * @param {boolean} [isNew]
 * @returns {void}
 */
export function openModal(item, isNew = false) {
  const existing = !isNew && Boolean(item.id);
  const idBadge = byId("modal-id-badge");
  if (idBadge) {
    idBadge.textContent = existing
      ? String(item.id)
      : item.type === "bug"
        ? "NEW BUG"
        : "NEW CARD";
    idBadge.dataset.copyId = existing ? String(item.id) : "";
  }

  populateTypeSelect(item.type || "feature");
  inputEl("f-id").value = existing ? String(item.id) : "";
  inputEl("f-title").value = item.title || "";
  selectEl("f-status").value = item.status || "planned";
  selectEl("f-priority").value = item.priority || (item.type === "bug" ? "P1" : "P2");
  inputEl("f-assignee").value = item.assignee || "";
  inputEl("f-category").value = item.category || "";
  inputEl("f-phase").value = item.phase || allKnownPhases()[0] || "";
  textareaEl("f-desc").value = item.description || "";
  textareaEl("f-repro").value = item.repro_steps || "";
  inputEl("f-tag-input").value = "";
  inputEl("commit-search").value = "";
  const delBtn = byId("btn-delete-card");
  if (delBtn) delBtn.classList.toggle("hidden", !existing);

  const tsEl = byId("modal-timestamps");
  if (tsEl) {
    clearChildren(tsEl);
    if (existing) {
      tsEl.appendChild(el("div", { text: `Created: ${(item.created_at || "").slice(0, 10)}` }));
      tsEl.appendChild(el("div", { text: `Updated: ${(item.updated_at || "").slice(0, 10)}` }));
    }
  }

  state.modalTags = Array.isArray(item.tags) ? [...item.tags] : [];
  state.modalCommits = (item.commits || []).map((c) => ({ ...c }));

  syncTypeVisuals();
  syncAssigneePickerUI();
  syncCategoryPickerUI();
  syncPhasePickerUI();
  renderModalTags();
  renderModalLinkedCards(existing ? /** @type {KanbanItem} */ (item) : null);
  renderLinkedCommits();
  renderCommitPicker();

  setMdMode("desc", existing && item.description ? "preview" : "write");
  setMdMode("repro", existing && item.repro_steps ? "preview" : "write");

  const modalBackdrop = byId("card-modal");
  if (modalBackdrop) modalBackdrop.classList.add("open");
  if (!existing) setTimeout(() => inputEl("f-title").focus(), 40);
}

/**
 * Open a card modal by card ID.
 * @param {string} cardId
 * @returns {void}
 */
export function openCardById(cardId) {
  const target = findCardById(cardId);
  if (!target) {
    showToast(`Card ${cardId} not found`);
    return;
  }
  openModal(target);
}

export function closeModal() {
  const modalBackdrop = byId("card-modal");
  if (modalBackdrop) modalBackdrop.classList.remove("open");
}

/**
 * Persist the currently open card modal and refresh the board.
 * @param {() => void} onSaved
 * @returns {Promise<void>}
 */
export async function saveModalCard(onSaved) {
  addTagsFromInput();
  const titleIn = inputEl("f-title");
  const title = titleIn.value.trim();
  if (!title) {
    showToast("Title is required");
    titleIn.focus();
    return;
  }
  const payload = {
    id: inputEl("f-id").value.trim(),
    title,
    type: selectEl("f-type").value,
    status: selectEl("f-status").value,
    priority: selectEl("f-priority").value,
    assignee: inputEl("f-assignee").value.trim().replace(/^@+/, ""),
    category: inputEl("f-category").value.trim(),
    phase: inputEl("f-phase").value.trim(),
    tags: state.modalTags,
    description: textareaEl("f-desc").value.trim(),
    repro_steps: textareaEl("f-repro").value.trim(),
    commits: state.modalCommits,
  };
  try {
    const saved = await persistItem(payload);
    closeModal();
    onSaved();
    showToast(`Saved ${saved.id || title}`);
  } catch (err) {
    console.debug("Card save failed:", err);
    showToast("Failed to save card");
  }
}

/**
 * Delete the currently open card after user confirmation.
 * @param {() => void} onDeleted
 * @returns {Promise<void>}
 */
export async function deleteModalCard(onDeleted) {
  const id = inputEl("f-id").value.trim();
  if (!id) return;
  if (!window.confirm(`Delete ${id} from roadmap?`)) return;
  try {
    await removeItem(id);
    closeModal();
    onDeleted();
    showToast(`Deleted ${id}`);
  } catch (err) {
    console.debug("Card delete failed:", err);
    showToast("Failed to delete card");
  }
}
