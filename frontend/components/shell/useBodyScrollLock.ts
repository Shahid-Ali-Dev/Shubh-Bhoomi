// frontend/components/shell/useBodyScrollLock.ts
"use client";

import { useEffect } from "react";

let lockCount = 0;
let savedOverflow = "";
let savedPaddingRight = "";
let savedTouchAction = "";

/**
 * Reference-counted body scroll lock for modals, drawers & bottom sheets.
 * Safe for nested overlays and compensates for scrollbar width to prevent layout shift.
 */
export function useBodyScrollLock(locked: boolean) {
  useEffect(() => {
    if (!locked || typeof document === "undefined") return;

    if (lockCount === 0) {
      const { body, documentElement } = document;
      savedOverflow = body.style.overflow;
      savedPaddingRight = body.style.paddingRight;
      savedTouchAction = body.style.touchAction;

      const scrollbarWidth = window.innerWidth - documentElement.clientWidth;
      body.style.overflow = "hidden";
      body.style.touchAction = "none";
      if (scrollbarWidth > 0) {
        body.style.paddingRight = `${scrollbarWidth}px`;
      }
    }
    lockCount += 1;

    return () => {
      lockCount = Math.max(0, lockCount - 1);
      if (lockCount === 0) {
        const { body } = document;
        body.style.overflow = savedOverflow;
        body.style.paddingRight = savedPaddingRight;
        body.style.touchAction = savedTouchAction;
      }
    };
  }, [locked]);
}
