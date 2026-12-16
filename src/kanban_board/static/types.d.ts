export interface KanbanColumn {
  id: string;
  label: string;
}

export interface KanbanTypeDef {
  id: string;
  label: string;
  color: string;
}

export interface KanbanNamedTaxonomy {
  name: string;
  color: string;
}

export interface KanbanCommit {
  sha: string;
  full_sha?: string;
  subject: string;
  date: string;
  author?: string;
}

export interface KanbanItem {
  id: string;
  title: string;
  type: string;
  status: string;
  priority: string;
  phase?: string;
  category?: string;
  assignee?: string;
  tags?: string[];
  description?: string;
  repro_steps?: string;
  commits?: KanbanCommit[];
  created_at?: string;
  updated_at?: string;
}

export interface KanbanBoard {
  version: number;
  project: string;
  repo_url: string;
  updated_at?: string;
  columns: KanbanColumn[];
  types?: KanbanTypeDef[];
  categories?: KanbanNamedTaxonomy[];
  phases?: KanbanNamedTaxonomy[];
  items: KanbanItem[];
}

export interface KanbanConfig {
  project: string;
  itemPrefix: string;
  bugPrefix: string;
  dataLabel: string;
  apiPrefix: string;
  columns: KanbanColumn[];
  suggestedPhases: string[];
  suggestedCategories: string[];
  suggestedTags: string[];
  csrfToken?: string;
  csrfHeader?: string;
}

export interface TaxonomyCopy {
  subtitles: Record<string, string>;
  placeholders: Record<string, string>;
}

export interface BoardDefaults {
  project: string;
  itemPrefix: string;
  bugPrefix: string;
  dataLabel: string;
  apiPrefix: string;
  columns: KanbanColumn[];
  hexPalette: string[];
  defaultTypeDefs: KanbanTypeDef[];
  suggestedPhases: string[];
  suggestedCategories: string[];
  suggestedTags: string[];
  taxonomyCopy: TaxonomyCopy;
}

export interface TagThemeColors {
  hex: string;
  rgb: string;
  darkText: string;
  lightText: string;
}

export interface RelatedCard {
  item: KanbanItem;
  role: "qa" | "verifies" | "related";
}

export interface TaxonomyMutationPayload {
  action: "upsert" | "delete";
  kind: "category" | "phase" | "type";
  name?: string;
  old_name?: string;
  id?: string;
  old_id?: string;
  label?: string;
  color?: string;
  replacement?: string;
}

export interface BoardCallbacks {
  onOpenModal: (item: Partial<KanbanItem>, isNew?: boolean) => void;
  onOpenCardById: (cardId: string) => void;
  onMoveCard: (id: string, newStatus: string) => Promise<void>;
  onFilterChanged: () => void;
}

declare global {
  interface Window {
    __KANBAN_CONFIG__?: Partial<KanbanConfig>;
  }
}
