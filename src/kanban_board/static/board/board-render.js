// @ts-check
/**
 * Safe DOM-constructed Kanban board, card, filter, and progress bar renderers.
 * Zero innerHTML assignments and zero inline event handlers.
 */

import { byId, clearChildren, el } from "../shared/shared.js";
import { collectRelatedCards, stripMarkdownPreview } from "./board-markdown.js";
import {
  allKnownCategories,
  allKnownContributors,
  allKnownPhases,
  API,
  applyTagColorVars,
  boardTypes,
  catColorHex,
  CFG,
  COLUMNS,
  commitUrl,
  contributorProfileUrl,
  handleInitials,
  IS_HTTP,
  lookupTypeDef,
  matchesFilters,
  phaseColorHex,
  state,
  statusLabel,
  tagThemeColors,
} from "./board-state.js";

/** @typedef {import("../types.d.ts").BoardCallbacks} BoardCallbacks */
/** @typedef {import("../types.d.ts").KanbanItem} KanbanItem */

/**
 * Update the header sync badge using safe DOM nodes.
 * @param {boolean} online
 * @param {string} label
 * @returns {void}
 */
export function setSyncState(online, label) {
  state.apiOnline = online;
  const pill = byId("sync-pill");
  if (!pill) return;
  pill.className = "pill " + (online ? "sync-ok" : "sync-offline");
  clearChildren(pill);
  pill.appendChild(el("span", { className: "dot" }));
  pill.appendChild(document.createTextNode(label));
}

/**
 * Rebuild datalist options from string values.
 * @param {string} id
 * @param {string[]} values
 * @returns {void}
 */
function populateDatalist(id, values) {
  const dl = byId(id);
  if (!dl) return;
  clearChildren(dl);
  values.forEach((val) => {
    dl.appendChild(el("option", { attrs: { value: val } }));
  });
}

export function populateAssigneeSuggestions() {
  populateDatalist("assignee-suggestions", allKnownContributors());
}

export function refreshMetaDatalists() {
  populateDatalist("category-suggestions", allKnownCategories());
  populateDatalist("phase-suggestions", allKnownPhases());
}

/**
 * Populate the type selector inside the card modal.
 * @param {string} [selectedType]
 * @returns {void}
 */
export function populateTypeSelect(selectedType = "feature") {
  const sel = /** @type {HTMLSelectElement | null} */ (byId("f-type"));
  if (!sel) return;
  const types = boardTypes();
  clearChildren(sel);
  types.forEach((t) => {
    sel.appendChild(el("option", { text: t.label || t.id, attrs: { value: t.id } }));
  });
  const norm = String(selectedType || "feature").toLowerCase();
  sel.value = types.some((t) => t.id === norm) ? norm : types[0].id;
}

export function populateCategoryFilter() {
  const sel = /** @type {HTMLSelectElement | null} */ (byId("category-filter"));
  if (!sel) return;
  const current = sel.value;
  const categories = allKnownCategories();
  clearChildren(sel);
  sel.appendChild(el("option", { text: "All Categories", attrs: { value: "all" } }));
  categories.forEach((c) => {
    sel.appendChild(el("option", { text: c, attrs: { value: c } }));
  });
  if (categories.includes(current)) sel.value = current;
  else state.activeCategory = "all";
}

export function populatePhaseFilter() {
  const sel = /** @type {HTMLSelectElement | null} */ (byId("phase-filter"));
  if (!sel) return;
  const current = sel.value;
  const phases = allKnownPhases();
  clearChildren(sel);
  sel.appendChild(el("option", { text: "All Phases", attrs: { value: "all" } }));
  phases.forEach((p) => {
    sel.appendChild(el("option", { text: p, attrs: { value: p } }));
  });
  if (phases.includes(current)) sel.value = current;
  else state.activePhase = "all";
}

export function populateAssigneeFilter() {
  const sel = /** @type {HTMLSelectElement | null} */ (byId("assignee-filter"));
  if (!sel) return;
  const current = sel.value;
  const assignees = Array.from(
    new Set(
      (state.board.items || [])
        .map((i) => (i.assignee || "").trim())
        .filter(Boolean)
    )
  ).sort((a, b) => a.localeCompare(b));
  clearChildren(sel);
  sel.appendChild(el("option", { text: "All Assignees", attrs: { value: "all" } }));
  sel.appendChild(el("option", { text: "Unassigned", attrs: { value: "__unassigned__" } }));
  assignees.forEach((a) => {
    sel.appendChild(el("option", { text: `@${a}`, attrs: { value: a } }));
  });
  if (current === "__unassigned__" || assignees.includes(current)) sel.value = current;
  else state.activeAssignee = "all";
}

/**
 * Render the type filter segmented button group.
 * @param {() => void} onChange
 * @returns {void}
 */
export function renderTypeFilters(onChange) {
  const group = byId("type-filters");
  if (!group) return;
  const types = boardTypes();
  if (state.activeType !== "all" && !types.some((t) => t.id === state.activeType)) {
    state.activeType = "all";
  }
  clearChildren(group);
  const allBtn = el("button", {
    className: "seg-btn" + (state.activeType === "all" ? " active" : ""),
    text: "All",
    attrs: { type: "button" },
    dataset: { type: "all" },
  });
  allBtn.addEventListener("click", () => {
    state.activeType = "all";
    renderTypeFilters(onChange);
    onChange();
  });
  group.appendChild(allBtn);

  /** @type {Record<string, string>} */
  const pluralMap = { feature: "Features", bug: "Bugs", chore: "Chores" };
  types.forEach((t) => {
    const isActive = state.activeType === t.id;
    const tc = tagThemeColors(t.color);
    const btn = el("button", {
      className: `seg-btn${t.id === "bug" ? " bug-tab" : ""}${isActive ? " active" : ""}`,
      text: pluralMap[t.id] || t.label || t.id,
      attrs: { type: "button" },
      dataset: { type: t.id },
    });
    if (isActive) {
      btn.style.background = `rgba(${tc.rgb}, 0.16)`;
      btn.style.color = tc.hex;
      btn.style.borderColor = `rgba(${tc.rgb}, 0.42)`;
    }
    btn.addEventListener("click", () => {
      state.activeType = t.id;
      renderTypeFilters(onChange);
      onChange();
    });
    group.appendChild(btn);
  });
}

export function updateStats() {
  const items = state.board.items || [];
  const total = items.length;
  /** @type {Record<string, number>} */
  const counts = { backlog: 0, planned: 0, in_progress: 0, testing: 0, done: 0 };
  let openBugs = 0;
  let totalCommits = 0;
  items.forEach((it) => {
    if (counts[it.status] !== undefined) counts[it.status]++;
    if (it.type === "bug" && it.status !== "done") openBugs++;
    totalCommits += (it.commits || []).length;
  });
  const statsPill = byId("stats-pill");
  if (statsPill) {
    statsPill.textContent = `${total} items · ${counts.done} done · ${openBugs} open bug${openBugs === 1 ? "" : "s"}`;
  }
  const pct = total ? Math.round((counts.done / total) * 100) : 0;
  const progLabel = byId("progress-label");
  if (progLabel) progLabel.textContent = `${pct}% Done (${counts.done}/${total})`;
  const commitLabel = byId("commit-count-label");
  if (commitLabel) {
    commitLabel.textContent = `${totalCommits} linked commit${totalCommits === 1 ? "" : "s"}`;
  }

  /** @param {number} n */
  const widthPct = (n) => (total ? `${(n / total) * 100}%` : "0%");
  const bars = [
    ["prog-done", counts.done],
    ["prog-testing", counts.testing],
    ["prog-progress", counts.in_progress],
    ["prog-planned", counts.planned],
  ];
  for (const [id, count] of bars) {
    const bar = byId(/** @type {string} */ (id));
    if (bar) bar.style.width = widthPct(/** @type {number} */ (count));
  }
}

/**
 * Build the tags container for a Kanban card.
 * @param {KanbanItem} item
 * @returns {HTMLElement | null}
 */
function buildCardTags(item) {
  /** @type {HTMLElement[]} */
  const chips = [];
  if (item.category) {
    const catChip = el("span", { className: "tag cat-tag", text: item.category });
    applyTagColorVars(catChip, catColorHex(item.category));
    chips.push(catChip);
  }
  if (item.phase) {
    const phaseChip = el("span", { className: "tag phase-tag", text: item.phase });
    applyTagColorVars(phaseChip, phaseColorHex(item.phase));
    chips.push(phaseChip);
  }
  const visibleTags = (item.tags || []).slice(0, 3);
  visibleTags.forEach((t) => chips.push(el("span", { className: "tag", text: `#${t}` })));
  const extraTags = Math.max(0, (item.tags || []).length - visibleTags.length);
  if (extraTags) chips.push(el("span", { className: "tag", text: `+${extraTags}` }));
  return chips.length ? el("div", { className: "k-tags" }, ...chips) : null;
}

/**
 * Build the bottom-right assignee badge with GitHub avatar or initials fallback.
 * @param {string} assigneeHandle
 * @returns {HTMLElement | null}
 */
function buildAssigneeFooter(assigneeHandle) {
  if (!assigneeHandle) return null;
  const avatarNode = IS_HTTP
    ? el("img", {
        className: "k-avatar",
        attrs: {
          src: `${API}/avatar/${encodeURIComponent(assigneeHandle)}`,
          alt: "",
          width: "18",
          height: "18",
          loading: "lazy",
        },
      })
    : el("span", {
        className: "k-avatar-initials",
        text: handleInitials(assigneeHandle),
      });
  const nameNode = el("span", {
    className: "k-assignee-name mono",
    text: `@${assigneeHandle}`,
  });
  const url = contributorProfileUrl(assigneeHandle);
  const badge = url
    ? el(
        "a",
        {
          className: "k-assignee-badge",
          attrs: {
            href: url,
            target: "_blank",
            rel: "noopener noreferrer",
            title: `Assigned to @${assigneeHandle}`,
          },
        },
        avatarNode,
        nameNode
      )
    : el(
        "span",
        {
          className: "k-assignee-badge",
          attrs: { title: `Assigned to @${assigneeHandle}` },
        },
        avatarNode,
        nameNode
      );
  if (url) {
    badge.addEventListener("click", (ev) => ev.stopPropagation());
  }
  return el("div", { className: "k-foot-right" }, badge);
}

/**
 * Build the bottom-left footer (linked QA cards, commits, or fallback date).
 * @param {KanbanItem} item
 * @param {BoardCallbacks} callbacks
 * @returns {HTMLElement}
 */
function buildFootLeft(item, callbacks) {
  /** @type {HTMLElement[]} */
  const nodes = [];
  const relAll = collectRelatedCards(item);
  const cardChipsList =
    item.category === "QA"
      ? relAll.filter((r) => r.role === "verifies")
      : relAll.filter((r) => r.role === "qa");
  cardChipsList.slice(0, 2).forEach((r) => {
    const isQa = r.role === "qa";
    const label = isQa ? `QA · ${r.item.id}` : r.item.id;
    const tip = `${r.item.id} (${statusLabel(r.item.status)}): ${r.item.title}`;
    const btn = el("button", {
      className: `qa-link-chip${isQa ? "" : " rel-card"} mono`,
      text: label,
      attrs: { type: "button", title: tip },
      dataset: { openCard: r.item.id },
    });
    btn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      callbacks.onOpenCardById(r.item.id);
    });
    nodes.push(btn);
  });
  if (cardChipsList.length > 2) {
    nodes.push(el("span", { className: "tag mono", text: `+${cardChipsList.length - 2}` }));
  }

  const commits = item.commits || [];
  commits.slice(0, 2).forEach((c) => {
    const url = commitUrl(c.sha);
    const by = c.author ? ` by @${c.author}` : "";
    const tip = c.subject
      ? `${c.sha} — ${c.subject}${by}${c.date ? " (" + c.date + ")" : ""}`
      : c.sha;
    if (url) {
      const link = el("a", {
        className: "commit-chip mono",
        text: `\u2387 ${c.sha}`,
        attrs: {
          href: url,
          target: "_blank",
          rel: "noopener noreferrer",
          title: tip,
        },
      });
      link.addEventListener("click", (ev) => ev.stopPropagation());
      nodes.push(link);
    } else {
      nodes.push(
        el("span", {
          className: "commit-chip mono",
          text: `\u2387 ${c.sha}`,
          attrs: { title: tip },
        })
      );
    }
  });
  if (commits.length > 2) {
    nodes.push(el("span", { className: "tag mono", text: `+${commits.length - 2}` }));
  }

  if (!nodes.length) {
    nodes.push(
      el("span", {
        className: "k-date mono",
        text: (item.updated_at || "").slice(0, 10),
      })
    );
  }
  return el("div", { className: "k-foot-left" }, ...nodes);
}

/**
 * Render one Kanban card element.
 * @param {KanbanItem} item
 * @param {BoardCallbacks} callbacks
 * @returns {HTMLElement}
 */
function renderCard(item, callbacks) {
  const colIdx = COLUMNS.findIndex((c) => c.id === item.status);
  const typeDef = lookupTypeDef(item.type);
  const typeColors = tagThemeColors(typeDef.color);
  const plainDesc = stripMarkdownPreview(item.description);
  const assigneeHandle = String(item.assignee || "").trim().replace(/^@+/, "");

  const typeBadge = el("span", {
    className: `badge type-${item.type}`,
    text: typeDef.label,
  });
  typeBadge.style.background = `rgba(${typeColors.rgb},0.15)`;
  typeBadge.style.color = typeColors.hex;

  const leftMove = el("button", {
    className: "mini-icon-btn",
    text: "\u2190",
    attrs: { type: "button", title: "Move left", disabled: colIdx <= 0 },
    dataset: { move: "-1" },
  });
  const rightMove = el("button", {
    className: "mini-icon-btn",
    text: "\u2192",
    attrs: { type: "button", title: "Move right", disabled: colIdx >= COLUMNS.length - 1 },
    dataset: { move: "1" },
  });
  [leftMove, rightMove].forEach((btn) => {
    btn.addEventListener("click", async (ev) => {
      ev.stopPropagation();
      const delta = Number(btn.dataset.move);
      const nextCol = COLUMNS[colIdx + delta];
      if (!nextCol) return;
      await callbacks.onMoveCard(item.id, nextCol.id);
    });
  });

  const cardEl = el(
    "article",
    {
      className: "k-card",
      attrs: { draggable: "true" },
      dataset: { id: item.id, type: item.type },
    },
    el(
      "div",
      { className: "k-top" },
      el(
        "div",
        { className: "k-meta-left" },
        el("span", { className: "k-id mono", text: item.id }),
        typeBadge
      ),
      el(
        "div",
        { className: "k-top-right" },
        el("div", { className: "k-move-btns" }, leftMove, rightMove),
        el("span", { className: `prio prio-${item.priority}`, text: item.priority })
      )
    ),
    el("div", { className: "k-title", text: item.title }),
    plainDesc ? el("div", { className: "k-desc", text: plainDesc }) : null,
    buildCardTags(item),
    el(
      "div",
      { className: "k-foot" },
      buildFootLeft(item, callbacks),
      buildAssigneeFooter(assigneeHandle)
    )
  );
  cardEl.style.borderLeft = `3px solid ${typeColors.hex}`;

  cardEl.addEventListener("click", (ev) => {
    const tgt = ev.target instanceof Element ? ev.target : null;
    if (tgt && (tgt.closest("a") || tgt.closest("button"))) return;
    callbacks.onOpenModal(item);
  });
  cardEl.addEventListener("dragstart", (ev) => {
    state.draggedId = item.id;
    cardEl.classList.add("dragging");
    if (ev.dataTransfer) {
      ev.dataTransfer.effectAllowed = "move";
      ev.dataTransfer.setData("text/plain", item.id);
    }
  });
  cardEl.addEventListener("dragend", () => {
    state.draggedId = null;
    cardEl.classList.remove("dragging");
    document.querySelectorAll(".col.drag-over").forEach((c) => c.classList.remove("drag-over"));
  });

  return cardEl;
}

/**
 * Render all Kanban board columns and filtered cards.
 * @param {BoardCallbacks} callbacks
 * @returns {void}
 */
export function renderBoard(callbacks) {
  const container = byId("kanban-board");
  if (!container) return;
  clearChildren(container);
  /** @type {Record<string, number>} */
  const prioRank = { P0: 0, P1: 1, P2: 2, P3: 3 };

  COLUMNS.forEach((col) => {
    const colItems = (state.board.items || [])
      .filter((it) => it.status === col.id && matchesFilters(it))
      .sort((a, b) => (prioRank[a.priority] ?? 9) - (prioRank[b.priority] ?? 9));

    const listEl = el("div", { className: "col-list" });
    if (!colItems.length) {
      listEl.appendChild(el("div", { className: "col-empty", text: "Drop a card here" }));
    } else {
      colItems.forEach((it) => listEl.appendChild(renderCard(it, callbacks)));
    }

    const addBtn = el("button", {
      className: "btn sm col-add-btn",
      text: `+ Add to ${col.label}`,
      attrs: { type: "button" },
    });
    addBtn.addEventListener("click", () => {
      const defPhase =
        allKnownPhases()[0] || (CFG.suggestedPhases && CFG.suggestedPhases[0]) || "";
      const defCat = allKnownCategories()[0] || "";
      callbacks.onOpenModal(
        {
          type: "feature",
          status: col.id,
          priority: "P2",
          phase: state.activePhase !== "all" ? state.activePhase : defPhase,
          category: state.activeCategory !== "all" ? state.activeCategory : defCat,
          tags: [],
          commits: [],
        },
        true
      );
    });

    const colEl = el(
      "div",
      { className: "col", dataset: { status: col.id } },
      el(
        "div",
        { className: "col-head" },
        el(
          "div",
          { className: "col-title" },
          el("span", { className: "col-dot" }),
          el("span", { text: col.label })
        ),
        el("span", { className: "col-count mono", text: String(colItems.length) })
      ),
      listEl,
      el("div", { className: "col-foot" }, addBtn)
    );

    colEl.addEventListener("dragover", (ev) => {
      ev.preventDefault();
      if (ev.dataTransfer) ev.dataTransfer.dropEffect = "move";
      colEl.classList.add("drag-over");
    });
    colEl.addEventListener("dragleave", (ev) => {
      const rel = ev.relatedTarget instanceof Node ? ev.relatedTarget : null;
      if (!rel || !colEl.contains(rel)) colEl.classList.remove("drag-over");
    });
    colEl.addEventListener("drop", async (ev) => {
      ev.preventDefault();
      colEl.classList.remove("drag-over");
      const id = (ev.dataTransfer ? ev.dataTransfer.getData("text/plain") : "") || state.draggedId;
      if (id) await callbacks.onMoveCard(id, col.id);
    });

    container.appendChild(colEl);
  });
}
