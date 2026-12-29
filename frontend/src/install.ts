import { useSyncExternalStore } from "react";

interface InstallPromptEvent extends Event {
  prompt: () => Promise<unknown>;
}

let pendingPrompt: InstallPromptEvent | null = null;
let installed = window.matchMedia("(display-mode: standalone)").matches;
const listeners = new Set<() => void>();

function notify(): void {
  listeners.forEach((listener) => listener());
}

// The browser sends this once, often before React has started, so listen from the start.
window.addEventListener("beforeinstallprompt", (event) => {
  event.preventDefault();
  pendingPrompt = event as InstallPromptEvent;
  notify();
});

window.addEventListener("appinstalled", () => {
  pendingPrompt = null;
  installed = true;
  notify();
});

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function useInstalled(): boolean {
  return useSyncExternalStore(subscribe, () => installed);
}

/** Opens the browser's own install window. Returns false if the browser doesn't offer one now. */
export function openInstallPrompt(): boolean {
  if (!pendingPrompt) {
    return false;
  }
  const prompt = pendingPrompt;
  pendingPrompt = null;
  void prompt.prompt();
  return true;
}
