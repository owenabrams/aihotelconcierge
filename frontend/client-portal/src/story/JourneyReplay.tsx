import { useCallback, useEffect, useMemo, useState } from "react";
import type { ReactElement } from "react";

import type { SafariCase } from "../types";
import { JourneyStoryProvider, useJourneyStory } from "./JourneyStoryProvider";
import { JourneyReplay2D } from "./JourneyReplay2D";
import { JourneyReplay3D } from "./JourneyReplay3D";
import { DirectedReplay } from "./DirectedReplay";
import { nextReplayIndex, previousReplayIndex, replayDelay } from "./replayController";
import { useJourneySelection } from "./useJourneySelection";
import "./JourneyReplay.css";

type Props = {
  safariCase: SafariCase;
  proposalToken?: string | null;
  onBack: () => void;
  memoirDownloadUrl?: string | null;
};

const SPEEDS = [1, 1.5, 2] as const;

function useReducedMotion(): boolean {
  const [reduced, setReduced] = useState(() =>
    typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches,
  );

  useEffect(() => {
    const query = window.matchMedia("(prefers-reduced-motion: reduce)");
    const update = () => setReduced(query.matches);
    update();
    query.addEventListener("change", update);
    return () => query.removeEventListener("change", update);
  }, []);

  return reduced;
}

function JourneyReplayContent({ safariCase, proposalToken, onBack, memoirDownloadUrl }: Props): ReactElement {
  const state = useJourneyStory();
  const reducedMotion = useReducedMotion();
  const { selectedStop, selectedStopId, selectedDayId, days, selectStop, selectDay } = useJourneySelection(safariCase.id, state.stops);
  const stops = state.stops;
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState<(typeof SPEEDS)[number]>(1);
  const [completed, setCompleted] = useState(false);
  const [overview, setOverview] = useState(true);
  const selectedIndex = Math.max(0, stops.findIndex((stop) => stop.id === selectedStopId));

  const pause = useCallback(() => setPlaying(false), []);
  const selectReplayStop = useCallback((stopId: string) => {
    pause();
    setCompleted(false);
    setOverview(false);
    selectStop(stopId);
  }, [pause, selectStop]);
  const selectReplayDay = useCallback((dayId: string) => {
    pause();
    setCompleted(false);
    setOverview(false);
    selectDay(dayId);
  }, [pause, selectDay]);

  const stepTo = useCallback((index: number) => {
    const stop = stops[index];
    if (!stop) return;
    selectStop(stop.id);
    setOverview(false);
  }, [selectStop, stops]);

  const next = useCallback(() => {
    pause();
    const nextIndex = nextReplayIndex(selectedIndex, stops.length);
    if (nextIndex == null) {
      setCompleted(stops.length > 0);
      return;
    }
    setCompleted(false);
    stepTo(nextIndex);
  }, [pause, selectedIndex, stepTo, stops.length]);

  const previous = useCallback(() => {
    pause();
    const previousIndex = previousReplayIndex(selectedIndex, stops.length);
    if (previousIndex == null) return;
    setCompleted(false);
    stepTo(previousIndex);
  }, [pause, selectedIndex, stepTo, stops.length]);

  const restart = useCallback(() => {
    pause();
    setCompleted(false);
    if (stops[0]) stepTo(0);
  }, [pause, stepTo, stops]);

  useEffect(() => {
    if (!playing || reducedMotion || stops.length === 0) return undefined;
    const timer = window.setTimeout(() => {
      const nextIndex = nextReplayIndex(selectedIndex, stops.length);
      if (nextIndex == null) {
        setPlaying(false);
        setCompleted(true);
        return;
      }
      stepTo(nextIndex);
    }, replayDelay(speed));
    return () => window.clearTimeout(timer);
  }, [playing, reducedMotion, selectedIndex, speed, stepTo, stops.length]);

  useEffect(() => {
    const onVisibilityChange = () => {
      if (document.hidden) pause();
    };
    document.addEventListener("visibilitychange", onVisibilityChange);
    return () => document.removeEventListener("visibilitychange", onVisibilityChange);
  }, [pause]);

  useEffect(() => () => setPlaying(false), []);

  const progress = stops.length ? selectedIndex + 1 : 0;
  const progressLabel = completed
    ? "Journey replay complete. Restart to replay it again."
    : `${progress} of ${stops.length || 0} memories`;
  const replayAction = () => {
    if (completed) restart();
    else setPlaying((current) => !current);
  };

  const isPostTrip = safariCase.current_step === "POST_TRIP";
  const backLabel = isPostTrip ? "← Back to your memoir" : "← Back to your journey";
  const eyebrowLabel = isPostTrip ? "Trip complete · read-only" : "Interactive 3D Safari Globe";
  const headingLabel = isPostTrip ? "Your safari, remembered." : "Explore your journey in 3D.";
  const subtitleLabel = isPostTrip
    ? "Relive your journey in trip order. This replay is never live tracking."
    : "Fly along your safari corridor, inspect lodges & contacts, and replay every sighting.";

  return (
    <main className="journey-replay" aria-label={headingLabel}>
      <header className="journey-replay-header">
        <button type="button" className="journey-back" onClick={onBack} data-component-id="memoir-back">{backLabel}</button>
        <div>
          <p className="journey-eyebrow">{eyebrowLabel}</p>
          <h1>{headingLabel}</h1>
          <p>{subtitleLabel}</p>
        </div>
        <div className="journey-header-actions">
          <button type="button" onClick={() => { pause(); setOverview(true); }} data-component-id="journey-full-route">View full journey</button>
          {memoirDownloadUrl ? <a href={memoirDownloadUrl} download data-component-id="memoir-download">Download memoir</a> : null}
        </div>
      </header>

      {state.loading ? <p className="journey-loading" role="status">Loading your authorized journey story…</p> : null}
      {state.error ? (
        <section className="journey-error" role="status">
          <h2>Your journey story is unavailable right now.</h2>
          <p>The interactive route could not load. No location is requested or collected while you wait.</p>
          <button type="button" onClick={state.refresh}>Try again</button>
        </section>
      ) : null}
      {!state.loading && !state.error ? (
        <>
          {state.offlineSavedAt ? (
            <aside className="journey-offline-notice" role="status">
              <span>Offline — showing a saved private journey from {new Date(state.offlineSavedAt).toLocaleString()}.</span>
              <button type="button" onClick={state.clearSaved}>Clear saved story</button>
            </aside>
          ) : null}
          <JourneyReplay3D
            caseId={safariCase.id}
            proposalToken={proposalToken}
            clientName={safariCase.client?.name}
            selectedStop={selectedStop}
            segments={state.story?.segments ?? []}
            storyItems={state.story?.items ?? []}
            terrainProfile={state.story?.terrain_profile ?? null}
            autoLoad={true}
            onSelectStop={selectReplayStop}
            onClose={onBack}
          />
          <DirectedReplay
            caseId={safariCase.id}
            proposalToken={proposalToken}
            reducedMotion={reducedMotion}
            story={state.story}
            onSelectStop={selectReplayStop}
          />
          <JourneyReplay2D
            state={state}
            days={days}
            selectedDayId={selectedDayId}
            selectedStop={selectedStop}
            selectedStopId={selectedStopId}
            overview={overview}
            onSelectDay={selectReplayDay}
            onSelectStop={selectReplayStop}
            onInteraction={pause}
          />
          <section className="journey-controls" aria-label="Replay controls">
            <div className="journey-progress-copy">
              <strong>{overview ? "Full journey overview" : progressLabel}</strong>
              <span>{reducedMotion ? "Reduced motion is on. Step through the journey manually." : "Playback pauses when you interact, leave this tab, or reach the end."}</span>
            </div>
            <div className="journey-control-buttons">
              {!reducedMotion ? <button type="button" onClick={replayAction} disabled={!stops.length} data-component-id="journey-play">{completed ? "Replay again" : playing ? "Pause" : "Play"}</button> : null}
              <button type="button" onClick={previous} disabled={selectedIndex <= 0} data-component-id="journey-previous">Previous</button>
              <button type="button" onClick={next} disabled={!stops.length || completed} data-component-id="journey-next">Next</button>
              <button type="button" onClick={restart} disabled={!stops.length} data-component-id="journey-restart">Restart</button>
              <label>
                Speed
                <select value={speed} onChange={(event) => { pause(); setSpeed(Number(event.target.value) as (typeof SPEEDS)[number]); }} disabled={reducedMotion} aria-label="Replay speed" data-component-id="journey-speed">
                  {SPEEDS.map((value) => <option key={value} value={value}>{value}×</option>)}
                </select>
              </label>
            </div>
            <label className="journey-progress-slider">
              Journey progress: {progress} of {stops.length || 0}
              <input
                type="range"
                min="0"
                max={Math.max(0, stops.length - 1)}
                value={selectedIndex}
                disabled={!stops.length}
                onChange={(event) => { pause(); setCompleted(false); stepTo(Number(event.target.value)); }}
                data-component-id="journey-progress"
              />
            </label>
          </section>
          <p className="journey-live-region" aria-live="polite">{selectedStop ? `Selected ${selectedStop.title}. ${progressLabel}` : progressLabel}</p>
        </>
      ) : null}
    </main>
  );
}

export function JourneyReplay({ safariCase, proposalToken, onBack, memoirDownloadUrl }: Props): ReactElement {
  return (
    <JourneyStoryProvider caseId={safariCase.id} proposalToken={proposalToken}>
      <JourneyReplayContent safariCase={safariCase} proposalToken={proposalToken} onBack={onBack} memoirDownloadUrl={memoirDownloadUrl} />
    </JourneyStoryProvider>
  );
}
