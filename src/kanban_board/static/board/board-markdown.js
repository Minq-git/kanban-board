// @ts-check
/**
 * Zero-dependency DOM-constructed safe Markdown renderer (zero innerHTML),
 * card cross-reference linking, and interactive checklist toggling.
 */

import { clearChildren, el } from "../shared/shared.js";
import { CFG, findCardById, state, statusLabel } from "./board-state.js";

/** @typedef {import("../types.d.ts").KanbanItem} KanbanItem */
/** @typedef {import("../types.d.ts").RelatedCard} RelatedCard */

/**
 * @param {string} s
 * @returns {string}
 */
function escapeRegExp(s) {
  return String(s || "").replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/**
 * @returns {RegExp}
 */
export function cardIdRegex() {
  const p1 = escapeRegExp(CFG.itemPrefix || "TASK");
  const p2 = escapeRegExp(CFG.bugPrefix || "BUG");
  return new RegExp(`\\b(?:${p1}|${p2})-\\d+\\b`, "g");
}

/**
 * Collect forward and backward related/QA cards referenced in item text.
 * @param {KanbanItem | null} item
 * @returns {RelatedCard[]}
 */
export function collectRelatedCards(item) {
  if (!item || !item.id) return [];
  const selfId = String(item.id).toUpperCase();
  /** @type {Map<string, RelatedCard>} */
  const map = new Map();
  /** @type {Record<string, number>} */
  const rank = { qa: 0, verifies: 1, related: 2 };

  /**
   * @param {KanbanItem | null} target
   * @param {"qa" | "verifies" | "related"} role
   */
  const addRel = (target, role) => {
    if (!target || String(target.id).toUpperCase() === selfId) return;
    const key = String(target.id).toUpperCase();
    const prev = map.get(key);
    if (!prev || (rank[role] ?? 9) < (rank[prev.role] ?? 9)) {
      map.set(key, { item: target, role });
    }
  };

  const text = `${item.description || ""}\n${item.repro_steps || ""}`;
  const re = cardIdRegex();
  const qaLineRe = /^\s*(?:[-*]\s+)?(?:\*\*)?QA Verification(?:\*\*)?:\s*(.+)$/gim;
  const verLineRe = /^\s*(?:[-*]\s+)?(?:\*\*)?Verifies(?:\*\*)?:\s*(.+)$/gim;
  let match;
  while ((match = qaLineRe.exec(text)) !== null) {
    (match[1].match(re) || []).forEach((cid) => addRel(findCardById(cid), "qa"));
  }
  while ((match = verLineRe.exec(text)) !== null) {
    (match[1].match(re) || []).forEach((cid) => addRel(findCardById(cid), "verifies"));
  }
  (text.match(re) || []).forEach((cid) => {
    const tgt = findCardById(cid);
    if (!tgt) return;
    addRel(tgt, tgt.category === "QA" ? "qa" : "related");
  });

  (state.board.items || []).forEach((other) => {
    if (!other || String(other.id).toUpperCase() === selfId) return;
    const oText = `${other.description || ""}\n${other.repro_steps || ""}`;
    const hits = (oText.match(re) || []).map((x) => x.toUpperCase());
    if (!hits.includes(selfId)) return;
    const role =
      other.category === "QA"
        ? "qa"
        : item.category === "QA"
          ? "verifies"
          : "related";
    addRel(other, role);
  });

  return Array.from(map.values()).sort((a, b) => {
    const dr = (rank[a.role] ?? 9) - (rank[b.role] ?? 9);
    return dr !== 0 ? dr : String(a.item.id).localeCompare(String(b.item.id));
  });
}

/**
 * Create a clickable inline card reference button element.
 * @param {KanbanItem} target
 * @returns {HTMLButtonElement}
 */
function buildCardRefButton(target) {
  const cat = target.category ? `${target.category} · ` : "";
  const tip = `${target.id} — ${cat}${statusLabel(target.status)}: ${target.title}`;
  return el("button", {
    className: "card-ref-inline mono",
    text: target.id,
    attrs: { type: "button", title: tip },
    dataset: { openCard: target.id },
  });
}

/**
 * Append plain text with bare card-ID references converted into clickable buttons.
 * @param {Node} parent
 * @param {string} text
 * @returns {void}
 */
function appendTextWithCardRefs(parent, text) {
  const re = cardIdRegex();
  let lastIdx = 0;
  let match;
  while ((match = re.exec(text)) !== null) {
    const cid = match[0];
    const refCard = findCardById(cid);
    if (!refCard) continue;
    if (match.index > lastIdx) {
      parent.appendChild(document.createTextNode(text.slice(lastIdx, match.index)));
    }
    parent.appendChild(buildCardRefButton(refCard));
    lastIdx = match.index + cid.length;
  }
  if (lastIdx < text.length) {
    parent.appendChild(document.createTextNode(text.slice(lastIdx)));
  }
}

/**
 * Parse inline Markdown (`code`, `[label](https://...)`, `**bold**`, `~~del~~`, `*em*`)
 * directly into safe DOM nodes without innerHTML.
 * @param {string} raw
 * @returns {DocumentFragment}
 */
function renderInlineNodes(raw) {
  const frag = document.createDocumentFragment();
  const tokenRe =
    /`([^`]+)`|\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)|\*\*([^*]+)\*\*|~~([^~]+)~~|\*([^*]+)\*/g;
  let lastIdx = 0;
  let match;
  while ((match = tokenRe.exec(raw)) !== null) {
    if (match.index > lastIdx) {
      appendTextWithCardRefs(frag, raw.slice(lastIdx, match.index));
    }
    if (match[1] !== undefined) {
      const refCard = findCardById(match[1]);
      frag.appendChild(refCard ? buildCardRefButton(refCard) : el("code", { text: match[1] }));
    } else if (match[2] !== undefined && match[3] !== undefined) {
      frag.appendChild(
        el("a", {
          text: match[2],
          attrs: { href: match[3], target: "_blank", rel: "noopener noreferrer" },
        })
      );
    } else if (match[4] !== undefined) {
      const strong = el("strong");
      appendTextWithCardRefs(strong, match[4]);
      frag.appendChild(strong);
    } else if (match[5] !== undefined) {
      const del = el("del");
      appendTextWithCardRefs(del, match[5]);
      frag.appendChild(del);
    } else if (match[6] !== undefined) {
      const em = el("em");
      appendTextWithCardRefs(em, match[6]);
      frag.appendChild(em);
    }
    lastIdx = match.index + match[0].length;
  }
  if (lastIdx < raw.length) {
    appendTextWithCardRefs(frag, raw.slice(lastIdx));
  }
  return frag;
}

/**
 * Render Markdown text directly into a safe DocumentFragment.
 * @param {string} mdText
 * @param {(taskIdx: number) => void} onToggleTask
 * @returns {DocumentFragment | null}
 */
export function renderMarkdownFragment(mdText, onToggleTask) {
  const text = String(mdText || "").replace(/\r\n/g, "\n");
  if (!text.trim()) return null;
  const lines = text.split("\n");
  const frag = document.createDocumentFragment();
  let inCode = false;
  /** @type {string[]} */
  let codeBuf = [];
  /** @type {HTMLUListElement | HTMLOListElement | null} */
  let currentList = null;
  /** @type {"ul" | "ol" | null} */
  let listTag = null;
  let taskIndex = 0;

  const closeList = () => {
    if (currentList) {
      frag.appendChild(currentList);
      currentList = null;
      listTag = null;
    }
  };

  /** @param {"ul" | "ol"} tag */
  const ensureList = (tag) => {
    if (listTag !== tag || !currentList) {
      closeList();
      listTag = tag;
      currentList = document.createElement(tag);
    }
    return currentList;
  };

  for (const line of lines) {
    if (line.trim().startsWith("```")) {
      closeList();
      if (!inCode) {
        inCode = true;
        codeBuf = [];
      } else {
        frag.appendChild(el("pre", {}, el("code", { text: codeBuf.join("\n") })));
        inCode = false;
      }
      continue;
    }
    if (inCode) {
      codeBuf.push(line);
      continue;
    }
    const trimmed = line.trim();
    if (!trimmed) {
      closeList();
      continue;
    }

    const heading = trimmed.match(/^(#{1,3})\s+(.+)$/);
    if (heading) {
      closeList();
      const tag = /** @type {"h1" | "h2" | "h3"} */ (`h${heading[1].length}`);
      frag.appendChild(el(tag, {}, renderInlineNodes(heading[2])));
      continue;
    }

    const quote = trimmed.match(/^>\s?(.*)$/);
    if (quote) {
      closeList();
      frag.appendChild(el("blockquote", {}, renderInlineNodes(quote[1])));
      continue;
    }

    const task = trimmed.match(/^[-*]\s+\[([ xX])\]\s+(.+)$/);
    if (task) {
      const checked = task[1].toLowerCase() === "x";
      const idx = taskIndex++;
      const cb = el("input", {
        attrs: { type: "checkbox" },
        dataset: { taskIdx: String(idx) },
        props: { checked },
      });
      cb.addEventListener("click", (ev) => {
        ev.stopPropagation();
        onToggleTask(idx);
      });
      const li = el(
        "li",
        { className: `md-task${checked ? " checked" : ""}` },
        cb,
        el("span", {}, renderInlineNodes(task[2]))
      );
      ensureList("ul").appendChild(li);
      continue;
    }

    const ulMatch = trimmed.match(/^[-*]\s+(.+)$/);
    if (ulMatch) {
      ensureList("ul").appendChild(el("li", {}, renderInlineNodes(ulMatch[1])));
      continue;
    }

    const olMatch = trimmed.match(/^\d+\.\s+(.+)$/);
    if (olMatch) {
      ensureList("ol").appendChild(el("li", {}, renderInlineNodes(olMatch[1])));
      continue;
    }

    closeList();
    frag.appendChild(el("p", {}, renderInlineNodes(trimmed)));
  }

  if (inCode) {
    frag.appendChild(el("pre", {}, el("code", { text: codeBuf.join("\n") })));
  }
  closeList();
  return frag;
}

/**
 * Strip Markdown syntax to produce a compact plain-text card snippet.
 * @param {string | undefined} md
 * @returns {string}
 */
export function stripMarkdownPreview(md) {
  return String(md || "")
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/^#{1,6}\s+/gm, "")
    .replace(/^[-*]\s+\[[ xX]\]\s+/gm, "• ")
    .replace(/^[-*]\s+/gm, "• ")
    .replace(/\[([^\]]+)\]\([^)]+\)/g, "$1")
    .replace(/[*_`~>]/g, "")
    .replace(/\s+/g, " ")
    .trim();
}

/**
 * Toggle the N-th Markdown checklist item in a textarea and re-render preview.
 * @param {HTMLTextAreaElement} textareaEl
 * @param {HTMLElement} previewEl
 * @param {number} targetIdx
 * @param {string} placeholder
 * @returns {void}
 */
export function toggleMarkdownTask(textareaEl, previewEl, targetIdx, placeholder) {
  const lines = textareaEl.value.replace(/\r\n/g, "\n").split("\n");
  let seen = 0;
  for (let i = 0; i < lines.length; i++) {
    const match = lines[i].match(/^(\s*[-*]\s+\[)([ xX])(\]\s+.*)$/);
    if (!match) continue;
    if (seen === targetIdx) {
      const nextMark = match[2].toLowerCase() === "x" ? " " : "x";
      lines[i] = `${match[1]}${nextMark}${match[3]}`;
      break;
    }
    seen++;
  }
  textareaEl.value = lines.join("\n");
  renderMdFieldPreview(textareaEl, previewEl, placeholder);
}

/**
 * Render Markdown preview DOM into a preview container without innerHTML.
 * @param {HTMLTextAreaElement} textareaEl
 * @param {HTMLElement} previewEl
 * @param {string} [placeholder]
 * @returns {void}
 */
export function renderMdFieldPreview(
  textareaEl,
  previewEl,
  placeholder = "Click to add Markdown notes..."
) {
  clearChildren(previewEl);
  const frag = renderMarkdownFragment(textareaEl.value, (idx) => {
    toggleMarkdownTask(textareaEl, previewEl, idx, placeholder);
  });
  if (!frag) {
    previewEl.classList.add("empty");
    previewEl.textContent = placeholder;
    return;
  }
  previewEl.classList.remove("empty");
  previewEl.appendChild(frag);
}
