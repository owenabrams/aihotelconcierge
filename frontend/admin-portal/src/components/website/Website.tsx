/**
 * Copyright 2026 Safari Client Onboarding
 * SPDX-License-Identifier: Apache-2.0
 *
 * Website module shell: loads the draft (falling back to published content when
 * no draft row exists), owns the single `LandingContent` under edit, autosaves
 * on any change (debounced, `If-Match`/ETag), and exposes the permission-gated
 * tab strip. Tabs are computed from the shared role→capability bundles:
 * - Viewer (view-only) sees every tab read-only.
 * - Contributor (`website:edit_people`) sees Overview + Our People + Reviews.
 * - Editor/Administrator (`website:edit`) see all content tabs.
 * Publish/request-publish/rollback live in the Overview and are gated there.
 */

import { useCallback, useEffect, useRef, useState } from "react";

import { fetchWebsiteDraft, fetchWebsitePublished } from "../../api";
import { hasPermission } from "@wanderlust/landing/roleCapabilities";
import type { LandingContent } from "@wanderlust/landing/schema";

import { BrandHeroEditor } from "./BrandHeroEditor";
import { ChaptersEditor } from "./ChaptersEditor";
import { GuidesEditor } from "./GuidesEditor";
import { ReviewsEditor } from "./ReviewsEditor";
import { StatsEditor } from "./StatsEditor";
import { useAutosave } from "./useAutosave";
import { WebsiteMediaLibrary } from "./WebsiteMediaLibrary";
import { WebsiteOverview } from "./WebsiteOverview";
import { ZuriPromptsEditor } from "./ZuriPromptsEditor";

type TabKey =
  | "overview"
  | "brand"
  | "chapters"
  | "people"
  | "reviews"
  | "stats"
  | "zuri"
  | "media";

interface TabDef {
  key: TabKey;
  label: string;
}

const BUILTIN_TABS: TabDef[] = [
  { key: "overview", label: "Overview" },
  { key: "brand", label: "Brand & Hero" },
  { key: "chapters", label: "Chapters" },
  { key: "people", label: "Our People" },
  { key: "reviews", label: "Reviews" },
  { key: "stats", label: "Stats" },
  { key: "zuri", label: "Zuri prompts" },
  { key: "media", label: "Media" },
];

function visibleTabs(
  canEdit: boolean,
  canEditPeople: boolean,
  isViewer: boolean,
  canManageMedia: boolean,
): TabDef[] {
  return BUILTIN_TABS.filter((tab) => {
    if (tab.key === "overview") return true;
    if (tab.key === "media") return canManageMedia;
    if (isViewer) return true;
    if (tab.key === "people" || tab.key === "reviews") return canEditPeople;
    return canEdit;
  });
}

interface WebsiteProps {
  permissions: string[];
}

export function Website({ permissions }: WebsiteProps) {
  const canEdit = hasPermission(permissions, "website:edit");
  const canEditPeople = hasPermission(permissions, "website:edit_people");
  const canManageMedia = hasPermission(permissions, "website:manage_media");
  const isViewer = !canEdit && !canEditPeople;

  const tabs = visibleTabs(canEdit, canEditPeople, isViewer, canManageMedia);
  const [tab, setTab] = useState<TabKey>("overview");

  const [content, setContent] = useState<LandingContent | null>(null);
  const [etag, setEtag] = useState<string | null>(null);
  const [loadPhase, setLoadPhase] = useState<"loading" | "ready" | "error">("loading");
  const [loadError, setLoadError] = useState<string | null>(null);
  const [baseSource, setBaseSource] = useState<"draft" | "published" | null>(null);
  const [conflict, setConflict] = useState(false);
  const [reloadToken, setReloadToken] = useState(0);

  const skipAutosaveRef = useRef(false);

  const autosave = useAutosave({
    getEtag: () => etag,
    onSaved: (next) => setEtag(next),
    onConflict: () => setConflict(true),
    onError: () => {
      /* surfaced via autosave.state/error in the header indicator */
    },
  });
  const { schedule, cancel, flush, state: saveState, error: saveError } = autosave;

  const loadContent = useCallback(async () => {
    setLoadPhase("loading");
    setLoadError(null);
    try {
      const draft = await fetchWebsiteDraft();
      if (draft) {
        skipAutosaveRef.current = true;
        setContent(draft.content);
        setEtag(draft.etag);
        setBaseSource("draft");
      } else {
        const pub = await fetchWebsitePublished();
        if (pub) {
          skipAutosaveRef.current = true;
          setContent(pub.content);
          setEtag(null);
          setBaseSource("published");
        } else {
          setLoadPhase("error");
          setLoadError("No website content has been created for this company yet.");
          return;
        }
      }
      setLoadPhase("ready");
    } catch (err) {
      setLoadPhase("error");
      setLoadError(err instanceof Error ? err.message : "Failed to load website content");
    }
  }, []);

  useEffect(() => {
    void loadContent();
  }, [loadContent, reloadToken]);

  // Autosave whenever the draft changes after the initial load. The
  // `skipAutosaveRef` one-shot suppresses saving the freshly loaded content.
  useEffect(() => {
    if (loadPhase !== "ready" || !content) return;
    if (skipAutosaveRef.current) {
      skipAutosaveRef.current = false;
      return;
    }
    schedule(content);
  }, [content, loadPhase, schedule]);

  function patch(updater: (current: LandingContent) => LandingContent) {
    setContent((prev) => (prev ? updater(prev) : prev));
  }

  async function handleConflictReload() {
    setConflict(false);
    cancel();
    await loadContent();
  }

  function handleConflictKeep() {
    setConflict(false);
    void (async () => {
      try {
        const draft = await fetchWebsiteDraft();
        if (draft) setEtag(draft.etag);
        // Keep our local edits and re-push them with the fresh ETag.
        if (content) schedule(content);
      } catch (err) {
        setLoadError(err instanceof Error ? err.message : "Failed to refresh version");
      }
    })();
  }

  function handleReload() {
    setReloadToken((n) => n + 1);
  }

  const saveLabel =
    saveState === "saving"
      ? "Saving…"
      : saveState === "dirty"
        ? "Unsaved changes"
        : saveState === "saved"
          ? "Saved"
          : "";

  return (
    <div className="ws-shell">
      <div className="ws-tabs" role="tablist" aria-label="Website sections">
        {tabs.map((t) => (
          <button
            key={t.key}
            role="tab"
            aria-selected={tab === t.key}
            className={`ws-tab${tab === t.key ? " active" : ""}`}
            onClick={() => setTab(t.key)}
            data-component-id={`tab-website-${t.key}`}
          >
            {t.label}
          </button>
        ))}
        <span className="spacer" />
        <span className={`ws-save-state ws-save-state-${saveState}`} data-component-id="website-save-state">
          {saveLabel || (isViewer ? "Read only" : "")}
        </span>
      </div>

      {saveError && !conflict && <div className="error-banner">{saveError}</div>}

      {loadPhase === "loading" && <div className="loading">Loading website…</div>}

      {loadPhase === "error" && (
        <div className="ws-load-error">
          <div className="error-banner">{loadError}</div>
          <button className="admin-btn-ghost" onClick={handleReload} data-component-id="btn-website-retry">
            Retry
          </button>
        </div>
      )}

      {loadPhase === "ready" && content && (
        <div className="ws-content">
          {tab === "overview" && (
            <WebsiteOverview
              permissions={permissions}
              baseSource={baseSource}
              onReload={handleReload}
              onBeforePublish={flush}
            />
          )}
          {tab === "brand" && (
            <BrandHeroEditor
              brand={content.brand}
              readOnly={isViewer}
              onChange={(brand) => patch((c) => ({ ...c, brand }))}
            />
          )}
          {tab === "chapters" && (
            <ChaptersEditor
              chapters={content.chapters}
              readOnly={isViewer}
              onChange={(chapters) => patch((c) => ({ ...c, chapters }))}
            />
          )}
          {tab === "people" && (
            <GuidesEditor
              guides={content.guideStories}
              readOnly={isViewer}
              onChange={(guideStories) => patch((c) => ({ ...c, guideStories }))}
            />
          )}
          {tab === "reviews" && (
            <ReviewsEditor
              reviews={content.reviews}
              readOnly={isViewer}
              onChange={(reviews) => patch((c) => ({ ...c, reviews }))}
            />
          )}
          {tab === "stats" && (
            <StatsEditor
              stats={content.stats}
              readOnly={isViewer}
              onChange={(stats) => patch((c) => ({ ...c, stats }))}
            />
          )}
          {tab === "zuri" && (
            <ZuriPromptsEditor
              chips={content.zuriSuggestedQuestions}
              readOnly={isViewer}
              onChange={(zuriSuggestedQuestions) => patch((c) => ({ ...c, zuriSuggestedQuestions }))}
            />
          )}
          {tab === "media" && <WebsiteMediaLibrary readOnly={false} />}
        </div>
      )}

      {conflict && (
        <div className="modal-overlay" data-component-id="website-conflict-overlay">
          <div className="modal-content ws-conflict-modal">
            <div className="modal-head">
              <h2>Someone else edited this content</h2>
            </div>
            <div className="modal-body">
              <p>
                Another editor saved changes while you were working. Choose how to
                continue:
              </p>
              <div className="modal-actions">
                <button
                  className="admin-btn-primary"
                  onClick={handleConflictReload}
                  data-component-id="btn-website-conflict-reload"
                >
                  Reload latest
                </button>
                <button
                  className="admin-btn-ghost"
                  onClick={handleConflictKeep}
                  data-component-id="btn-website-conflict-keep"
                >
                  Keep editing
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
