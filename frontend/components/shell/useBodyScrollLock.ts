// frontend/components/shell/useBodyScrollLock.ts
"use client";

import { useEffect } from "react";

// Token-based lock registry (immune to React StrictMode double-mount & out-of-order unmounts)
const activeLocks = new Set<symbol>();

function applyLockState() {
  if (typeof document === "undefined") return;
  const { body, documentElement } = document;

  if (activeLocks.size > 0) {
    const scrollbarWidth = window.innerWidth - documentElement.clientWidth;
    body.style.overflow = "hidden";
    if (scrollbarWidth > 0) {
      body.style.paddingRight = `${scrollbarWidth}px`;
    }
    // Always clear any legacy touch-action lock that could stall trackpad/touch scrolling
    body.style.removeProperty("touch-action");
    body.setAttribute("data-scroll-locked", "true");
  } else {
    body.style.removeProperty("overflow");
    body.style.removeProperty("padding-right");
    body.style.removeProperty("touch-action");
    body.removeAttribute("data-scroll-locked");
  }
}

/** Emergency reset called on route changes so a stale overlay can never freeze scrolling. */
export function forceClearBodyScrollLocks() {
  activeLocks.clear();
  applyLockState();
}

/**
 * Token-safe body scroll lock for modals, drawers & bottom sheets.
 * Never captures "hidden" as a saved style and always cleans up inline styles on unlock.
 */
export function useBodyScrollLock(locked: boolean) {
  useEffect(() => {
    if (!locked || typeof document === "undefined") return;

    const token = Symbol("scroll-lock");
    activeLocks.add(token);
    applyLockState();

    return () => {
      activeLocks.delete(token);
      applyLockState();
    };
  }, [locked]);
}
