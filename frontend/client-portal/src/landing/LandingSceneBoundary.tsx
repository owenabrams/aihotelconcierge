/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Error boundary around the lazy-loaded Three.js environmental layer
 * (`LandingScene.tsx`). `THREE.WebGLRenderer`'s constructor throws
 * synchronously when a WebGL context cannot be created (disabled GPU,
 * corporate policy, some headless/sandboxed browsers, low-power devices)
 * and that throw happens inside `LandingScene`'s `useEffect`. `Suspense`
 * only catches the lazy-import promise, not runtime errors, so without this
 * boundary the uncaught error unmounts the *entire* `LandingPage` tree,
 * leaving customers with a blank white page and no way to reach Zuri or the
 * classic start flow. This boundary contains the failure to the decorative
 * canvas layer only -- everything else (header, hero, chapters, CTAs, Zuri)
 * keeps rendering against the page's own CSS gradient background.
 */

import { Component } from "react";
import type { ReactNode } from "react";

type Props = { children: ReactNode };
type State = { hasError: boolean };

export class LandingSceneBoundary extends Component<Props, State> {
  state: State = { hasError: false };

  static getDerivedStateFromError(): State {
    return { hasError: true };
  }

  componentDidCatch(error: unknown): void {
    // eslint-disable-next-line no-console -- surfaced for debugging; the UI
    // itself degrades silently to the CSS background (see class doc comment).
    console.warn("LandingScene failed to initialize; falling back to static background.", error);
  }

  render(): ReactNode {
    if (this.state.hasError) return null;
    return this.props.children;
  }
}
