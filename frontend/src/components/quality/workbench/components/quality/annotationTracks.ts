import {
    entryMatchesEpisode,
    type Episode,
    type FilterStageId,
    type LabelTimeline,
    type NormalizedEventEntry,
} from '../../api';
import type {
    AnnotationClock,
    ClockIntervalInput,
} from '../../composables/useAnnotationClock';
import {
    selectionFromNormalizedEvent,
    selectionFromTimelineAnnotation,
    type EvidenceSelection,
    type TimelineSelectionInput,
    type TimelineSelectionKind,
} from './evidenceSelection';

export type AnnotationTrackKind =
    | 'stage'
    | 'subgoal'
    | 'mistake'
    | 'recovery'
    | 'instruction'
    | 'event';

export interface AnnotationTrackItem {
    key: string;
    kind: AnnotationTrackKind;
    label: string;
    selection: EvidenceSelection;
    interval: ClockIntervalInput;
    camera: string | null;
    frame: number | null;
    stageId: FilterStageId | null;
}

export interface AnnotationTrack {
    key: AnnotationTrackKind;
    label: string;
    items: AnnotationTrackItem[];
}

function cameraAndFrame(
    selection: EvidenceSelection,
): { camera: string; frame: number } | null {
    if (selection.frame) return selection.frame;
    for (const item of selection.evidenceItems) {
        if (item.kind === 'frame')
            return { camera: item.camera, frame: item.frame };
        if (item.kind === 'artifact' && item.camera && item.frame !== null) {
            return { camera: item.camera, frame: item.frame };
        }
    }
    return null;
}

function intervalFromSelection(
    selection: EvidenceSelection,
): ClockIntervalInput {
    return {
        startSeconds: selection.interval.startSeconds,
        endSeconds: selection.interval.endSeconds,
        startFrame: selection.interval.startFrame,
        endFrame: selection.interval.endFrame,
    };
}

function makeItem(
    key: string,
    kind: AnnotationTrackKind,
    label: string,
    selection: EvidenceSelection,
    interval: ClockIntervalInput,
): AnnotationTrackItem {
    const location = cameraAndFrame(selection);
    return {
        key,
        kind,
        label: label || selection.summary || key,
        selection,
        interval,
        camera: location?.camera ?? null,
        frame: location?.frame ?? null,
        stageId: selection.stageId,
    };
}

export function buildAnnotationTracks(options: {
    timeline: LabelTimeline | null;
    events: NormalizedEventEntry[];
    projectId: string;
    episode: Episode | null;
    labels: Record<AnnotationTrackKind, string>;
}): AnnotationTrack[] {
    const { timeline, events, projectId, episode, labels } = options;
    const tracks: AnnotationTrack[] = [];
    if (timeline) {
        const annotationItem = (
            kind: Exclude<TimelineSelectionKind, 'outcome'>,
            item: TimelineSelectionInput,
            index: number,
            label: string,
        ) => {
            const selection = selectionFromTimelineAnnotation(
                kind,
                item,
                timeline,
                index,
            );
            return makeItem(
                `${kind}-${index}`,
                kind,
                label,
                selection,
                intervalFromSelection(selection),
            );
        };
        tracks.push({
            key: 'stage',
            label: labels.stage,
            items: timeline.stages.map((item, index) =>
                annotationItem('stage', item, index, item.name),
            ),
        });
        tracks.push({
            key: 'subgoal',
            label: labels.subgoal,
            items: timeline.subgoals.map((item, index) =>
                annotationItem('subgoal', item, index, item.name),
            ),
        });
        const mistakes = timeline.mistakes.map((item, index) =>
            annotationItem('mistake', item, index, item.type),
        );
        tracks.push({ key: 'mistake', label: labels.mistake, items: mistakes });
        const recoveryItems = timeline.mistakes.flatMap((item, index) => {
            if (!item.recovery) return [];
            const selection = selectionFromTimelineAnnotation(
                'mistake',
                item,
                timeline,
                index,
            );
            return [
                makeItem(
                    `mistake-${index}-recovery`,
                    'recovery',
                    `${item.type} · recovery`,
                    selection,
                    {
                        startSeconds: item.recovery.start_seconds,
                        endSeconds: item.recovery.end_seconds,
                        startFrame: item.recovery.start_frame,
                        endFrame: item.recovery.end_frame,
                    },
                ),
            ];
        });
        tracks.push({
            key: 'recovery',
            label: labels.recovery,
            items: recoveryItems,
        });
        tracks.push({
            key: 'instruction',
            label: labels.instruction,
            items: timeline.instruction_verifications.map((item, index) =>
                annotationItem('instruction', item, index, item.reference),
            ),
        });
    } else {
        for (const key of [
            'stage',
            'subgoal',
            'mistake',
            'recovery',
            'instruction',
        ] as const) {
            tracks.push({ key, label: labels[key], items: [] });
        }
    }

    const episodeIndex = episode?.episode_index;
    const eventItems =
        episodeIndex === undefined
            ? []
            : events
                  .filter((entry) =>
                      entryMatchesEpisode(entry, projectId, episodeIndex),
                  )
                  .map((entry) => {
                      const selection = selectionFromNormalizedEvent(entry);
                      const label =
                          'summary' in entry.event && entry.event.summary
                              ? entry.event.summary
                              : selection.summary;
                      return makeItem(
                          selection.eventId ?? selection.key,
                          'event',
                          label,
                          selection,
                          intervalFromSelection(selection),
                      );
                  });
    tracks.push({ key: 'event', label: labels.event, items: eventItems });
    return tracks;
}

export function resolveItemCamera(
    item: AnnotationTrackItem,
    episode: Episode | null,
): string | null {
    if (
        item.camera &&
        episode?.video_files &&
        item.camera in episode.video_files
    )
        return item.camera;
    const declared = Object.keys(episode?.video_files ?? {});
    return declared.length === 1 ? (declared[0] ?? null) : null;
}

export function cameraStart(
    item: AnnotationTrackItem,
    episode: Episode | null,
): number {
    const camera = resolveItemCamera(item, episode);
    if (!camera) return 0;
    const value = episode?.video_start_seconds?.[camera];
    return typeof value === 'number' && Number.isFinite(value) && value >= 0
        ? value
        : 0;
}

export function locateItem(
    item: AnnotationTrackItem,
    episode: Episode | null,
    clock: AnnotationClock,
) {
    const camera = resolveItemCamera(item, episode);
    const offset = cameraStart(item, episode);
    const range = clock.resolveRange(item.interval, offset);
    return {
        camera,
        frame: item.frame,
        range: range.range,
        reason:
            range.reason ?? (camera ? null : ('camera-unavailable' as const)),
    };
}
