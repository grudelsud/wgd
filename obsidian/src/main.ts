// The Obsidian side: reads the schema and the notes' frontmatter, and opens notes.
// Read-only. It never reads the body of a note and never writes to the vault.

import { debounce, ItemView, parseYaml, Plugin, type ViewStateResult, type WorkspaceLeaf } from "obsidian";
import { buildModel, type RawNote, type Schema } from "./model.ts";
import { DEFAULTS, Timeline, type Saved } from "./timeline.ts";

const VIEW = "wgd-timeline", SCHEMA = ".wgd/schema.yaml";

class TimelineView extends ItemView {
  private timeline: Timeline | null = null;
  private saved: Partial<Saved> = {};
  private schemaTime = 0;
  navigation = false;

  getViewType() { return VIEW; }
  getDisplayText() { return "Timeline"; }
  getIcon() { return "calendar-range"; }

  async onOpen() {
    this.build();
    const refresh = debounce(() => void this.load_(), 500, true);
    this.registerEvent(this.app.metadataCache.on("changed", refresh));
    this.registerEvent(this.app.metadataCache.on("resolved", refresh));
    this.registerEvent(this.app.vault.on("delete", refresh));
    this.registerEvent(this.app.vault.on("rename", refresh));
    this.registerInterval(window.setInterval(refresh, 30 * 60 * 1000));   // so "today" moves on overnight
    // Obsidian raises no event for files in hidden folders, so watch the schema's modified time.
    this.registerInterval(window.setInterval(() => void this.schemaChanged().then((yes) => { if (yes) refresh(); }), 3000));
    await this.load_();
  }

  private async schemaChanged() {
    const time = (await this.app.vault.adapter.stat(SCHEMA).catch(() => null))?.mtime ?? 0;
    return time !== this.schemaTime;
  }

  async onClose() { this.timeline?.destroy(); this.timeline = null; }

  private build() {
    this.timeline?.destroy();
    this.timeline = new Timeline(this.contentEl, {
      open: (path, newTab) => {
        const file = this.app.vault.getFileByPath(path);
        if (file) void this.app.workspace.getLeaf(newTab ? "tab" : false).openFile(file);
      },
      hover: (event, targetEl, linktext) => this.app.workspace.trigger("hover-link", { event, source: VIEW, hoverParent: this, targetEl, linktext }),
      changed: () => this.app.workspace.requestSaveLayout(),
    }, this.saved);
  }

  private async load_() {
    let schema: Schema | null = null;
    this.schemaTime = (await this.app.vault.adapter.stat(SCHEMA).catch(() => null))?.mtime ?? 0;
    try { schema = parseYaml(await this.app.vault.adapter.read(SCHEMA)) as Schema; } catch { /* handled below */ }
    if (!this.timeline) return;
    if (!schema?.types) { this.timeline.message(`This vault has no readable ${SCHEMA}. Run /wgd:init in it first.`); return; }
    this.timeline.message("");
    const cache = this.app.metadataCache, notes: RawNote[] = [];
    for (const f of this.app.vault.getMarkdownFiles()) {
      const fm = cache.getFileCache(f)?.frontmatter;
      if (fm) notes.push({ path: f.path, name: f.basename, fm });
    }
    this.timeline.setModel(buildModel(notes, schema, (target, from) => cache.getFirstLinkpathDest(target, from)?.path ?? null));
  }

  // The view's settings live in Obsidian's workspace, not in the plugin's folder.
  getState() { return { ...super.getState(), ...(this.timeline?.state ?? this.saved) }; }
  async setState(state: unknown, result: ViewStateResult) {
    const s = (state ?? {}) as Record<string, unknown>;
    this.saved = Object.fromEntries(Object.keys(DEFAULTS).filter((k) => k in s).map((k) => [k, s[k]]));
    if (this.timeline && Object.keys(this.saved).length) { this.build(); await this.load_(); }
    await super.setState(state, result);
  }
}

export default class WgdTimeline extends Plugin {
  async onload() {
    this.registerView(VIEW, (leaf: WorkspaceLeaf) => new TimelineView(leaf));
    this.registerHoverLinkSource(VIEW, { display: "wgd timeline", defaultMod: true });
    this.addRibbonIcon("calendar-range", "Open timeline", () => void this.show());
    this.addCommand({ id: "open", name: "Open timeline", callback: () => void this.show() });
  }

  private async show() {
    const { workspace } = this.app, open = workspace.getLeavesOfType(VIEW)[0], leaf = open ?? workspace.getLeaf("tab");
    if (!open) await leaf.setViewState({ type: VIEW, active: true });
    await workspace.revealLeaf(leaf);
  }
}
