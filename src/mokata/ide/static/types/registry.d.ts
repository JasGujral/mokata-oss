// mokata ide — the registry's seams, typed (0.0.32 P0I, doc 115 §4.2 and §4.3). Checked by `tsc --checkJs` in CI
// (scripts/tsc_check.py); it ships with the package and the browser never loads it. A global declaration file: no
// import/export, so every name below is visible to every checked script.

/** What the registry hands a component when its view is shown (the old `onShow`). */
interface MokataPanelState {
  shown: boolean;
}

/** The component contract: `mount(host, ctx)` returns this. `dispose()` releases every listener, timer, observer and
 * hook the mount created, and undoes its writes to its slots. */
interface MokataComponent {
  update?(state: MokataPanelState): void;
  dispose(): void;
}

/** Core services a component reaches through `ctx.core` (never through `window.MK`, doc 115 §5). Filled by
 * `mokataIDE.provide` as the core comes up, so read a member when it is needed, not at mount. */
interface MokataCoreServices {
  /** the open live EventSource, or null before the first connect */
  liveStream?: () => EventSource | null;
  /** paint the diff header region (title, stats, note, empty state) */
  paintDiffHead?: (d: any, fallbackTitle: string) => void;
  /** run fn each time any view of `tab` is shown; returns the unsubscribe a component calls in dispose() */
  onTabShown?: (tab: string, fn: () => void) => () => void;
  /** 0.0.32 H5c: the file the Review screen shows, or null */
  reviewFile?: () => MokataDiffFile | null;
  /** 0.0.32 H5c: run fn each time Review's file changes; returns the unsubscribe */
  onReviewFile?: (fn: () => void) => () => void;
}

/** One line of a hunk: [kind " " | "-" | "+", old line number, new line number, text]. */
type MokataDiffLine = [string, number | null, number | null, string];

/** One changed file as `/api/diff` answers it (the fields the Full file view reads). */
interface MokataDiffFile {
  path: string;
  old_path?: string | null;
  status?: string;
  binary?: boolean;
  hunks: { header: string; lines: MokataDiffLine[] }[];
  /** where the new side is read: `rev`, `snap` or `session` (none = the working tree) */
  ctx?: Record<string, string>;
}

interface MokataMountContext {
  core: MokataCoreServices;
  /** the panel's own side section (`#panel-<id>`), or null when the panel has none */
  side: HTMLElement | null;
  /** each claimed slot id -> its element (a core region this component is the one writer of) */
  slots: Record<string, HTMLElement>;
  panel: { id: string; title: string; tab: string };
}

interface MokataPanelSpec {
  id: string;
  title: string;
  tab: string;
  side?: boolean;
  full?: boolean;
  order?: number;
  /** ids of core elements this component is the one writer of; refused when another panel claims one */
  slots?: string[];
  mount(host: HTMLElement, ctx: MokataMountContext): MokataComponent;
}

interface MokataCommandSpec {
  id: string;
  title: string;
  run: (...args: any[]) => unknown;
  when?: () => boolean;
  keys?: string;
  inFields?: boolean;
}

interface MokataKeybindingSpec {
  keys: string;
  command: string;
  inFields?: boolean;
}

interface MokataFeatureSpec {
  id: string;
  commands?: MokataCommandSpec[];
  keybindings?: MokataKeybindingSpec[];
  panels?: MokataPanelSpec[];
}

interface MokataView {
  id: string;
  title: string;
  tab: string | null;
  side?: boolean;
  full?: boolean;
  overlay?: boolean;
  order?: number;
  feature?: string;
}

interface MokataPanelInfo {
  id: string;
  title: string;
  tab: string;
  side: boolean;
  full: boolean;
  slots: string[];
  feature: string;
  mounted: boolean;
}

interface MokataRegistry {
  register(spec: MokataFeatureSpec): { commands: string[]; keys: string[]; panels: string[] };
  run(id: string, ...args: unknown[]): boolean;
  commands(): { id: string; title: string; feature: string; keys: string[] }[];
  bindings(): { combo: string; command: string; inFields: boolean; feature: string }[];
  reserved(): Record<string, string>;
  panels(): MokataPanelInfo[];
  browserReserved(): Record<string, string>;
  features(): string[];
  conflicts(): string[];
  keys: {
    normalize(combo: string): string;
    fromEvent(ev: KeyboardEvent): string[];
    owner(combo: string): string | null;
  };
  show(id: string): void;
  /** mount a registered panel's component again into its own host (refused when it is mounted) */
  mount(id: string): void;
  /** dispose a mounted panel's component and empty its host and side (refused when it is not mounted) */
  unmount(id: string): void;
  /** the core hands components a service through ctx.core */
  provide(services: MokataCoreServices): void;
}

/** `window.MK`: the classic scripts' shared namespace. New state never goes here (doc 115 §4.3); this lists only what
 * the checked scripts read. */
interface MokataNamespace {
  VIEWS?: MokataView[];
  setMode?(id: string): void;
  onModeFeatures?: (mode: string) => void;
  singleKeysOn?(): boolean;
  ide?: MokataRegistry;
  [name: string]: unknown;
}

interface Window {
  MK: MokataNamespace;
  mokataIDE: MokataRegistry;
}
