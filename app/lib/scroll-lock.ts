/**
 * CSP-safe scroll lock for overlay surfaces.
 *
 * It toggles a class on a host element (`document.body` in the app) so the
 * lock is expressed in CSS, never by mutating `element.style`/`cssText` or
 * writing a `style` attribute (which the production CSP would refuse).
 *
 * Locks are reference counted per element and class: nested overlays (for
 * example a modal opened from a drawer) each acquire their own lock, and the
 * class is only removed once the last holder releases it. If the element was
 * already locked by something else before we acquired, that pre-existing state
 * is preserved on release.
 */

export const SCROLL_LOCK_CLASS = "sofra-scroll-locked";

/**
 * Stronger lock for full-screen drawers: `position: fixed` is what actually
 * stops the document from scrolling (an overflow-hidden document is still
 * scrollable programmatically). Callers restore the scroll offset on release.
 */
export const FIXED_SCROLL_LOCK_CLASS = "sofra-scroll-locked-fixed";

export type ScrollLockTarget = {
  classList: {
    contains(token: string): boolean;
    add(token: string): void;
    remove(token: string): void;
  };
};

type LockState = {
  count: number;
  wasLocked: boolean;
};

const locks = new WeakMap<ScrollLockTarget, Map<string, LockState>>();

/**
 * Lock scrolling on `element` and return an idempotent release function.
 */
export function acquireScrollLock(
  element: ScrollLockTarget,
  className: string = SCROLL_LOCK_CLASS,
): () => void {
  let byClass = locks.get(element);
  if (!byClass) {
    byClass = new Map();
    locks.set(element, byClass);
  }
  let state = byClass.get(className);
  if (!state) {
    state = { count: 0, wasLocked: element.classList.contains(className) };
    byClass.set(className, state);
  }
  state.count += 1;
  element.classList.add(className);

  let released = false;
  return () => {
    if (released) return;
    released = true;
    const current = byClass?.get(className);
    if (!current) return;
    current.count -= 1;
    if (current.count > 0) return;
    byClass.delete(className);
    if (!current.wasLocked) element.classList.remove(className);
  };
}
