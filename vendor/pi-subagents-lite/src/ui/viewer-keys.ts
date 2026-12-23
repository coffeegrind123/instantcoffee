/**
 * viewer-keys.ts — Key matchers for the conversation viewer.
 *
 * Resolves `tui.select.*` and `app.thinking.toggle` through the user's keybindings when pi provides a
 * manager, falling back to the previous hardcoded keys otherwise. The viewer's
 * k/j and shift+arrow aliases always work alongside whatever is bound.
 */

import { type KeyId, matchesKey } from "@earendil-works/pi-tui";

/** The `tui.select.*` keybinding ids the viewer resolves. */
export type ViewerScrollKeybinding = "tui.select.up" | "tui.select.down" | "tui.select.pageUp" | "tui.select.pageDown";

export type ViewerKeybinding = ViewerScrollKeybinding | "app.thinking.toggle";

const DEFAULT_THINKING_KEY: KeyId = "ctrl+t";

/** Structural subset of pi-tui's `KeybindingsManager` (which satisfies it). */
export interface ViewerKeybindings {
  matches(data: string, keybinding: ViewerKeybinding): boolean;
  getKeys(keybinding: ViewerKeybinding): readonly string[];
}

export interface ViewerKeys {
  scrollUp(data: string): boolean;
  scrollDown(data: string): boolean;
  pageUp(data: string): boolean;
  pageDown(data: string): boolean;
  toggleThinking(data: string): boolean;
  /** The key bound to toggleThinking, or undefined when the operator unbound it. */
  thinkingHint(): string | undefined;
}

export function createViewerKeys(keybindings?: ViewerKeybindings): ViewerKeys {
  const matches = (data: string, id: ViewerKeybinding, fallback: KeyId): boolean =>
    keybindings ? keybindings.matches(data, id) : matchesKey(data, fallback);
  return {
    scrollUp: (data) => matches(data, "tui.select.up", "up") || matchesKey(data, "k"),
    scrollDown: (data) => matches(data, "tui.select.down", "down") || matchesKey(data, "j"),
    pageUp: (data) => matches(data, "tui.select.pageUp", "pageUp") || matchesKey(data, "shift+up"),
    pageDown: (data) => matches(data, "tui.select.pageDown", "pageDown") || matchesKey(data, "shift+down"),
    toggleThinking: (data) => matches(data, "app.thinking.toggle", DEFAULT_THINKING_KEY),
    thinkingHint: () => (keybindings ? keybindings.getKeys("app.thinking.toggle")[0] : DEFAULT_THINKING_KEY),
  };
}
