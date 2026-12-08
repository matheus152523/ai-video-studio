import { type FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { suggestSpeechCuts } from "./speechGaps.mjs";
import { invoke, isTauri } from "@tauri-apps/api/core";
import { buildClipExportPayload, formatBatchRefreshError } from "./batchExportPayload.mjs";
import { createApiSessionClient } from "./apiSession.mjs";
import { splitInterval, subtractInterval } from "./timelineCuts.mjs";
import { appendCaptionPreset, parseCaptionPresets, removeCaptionPreset, type CaptionPreset } from "./captionPresets.mjs";
import { isPlayerPresentationTimestampBasis, toPlayerPresentationSeconds } from "./mediaTimeline.mjs";

type HardwareReport = {
  operating_system: string;
  architecture: string;
  processor: string;
  logical_cpu_count: number;
  memory_total_bytes: number;
  memory_available_bytes: number;
  data_disk_free_bytes: number | null;
  nvidia_gpu_detected: boolean;
  gpus: { name: string; memory_total_bytes: number | null; driver_version: string | null }[];
  cuda_runtime_available: boolean | null;
  ai_task_concurrency_limit: number;
};

type ClipAspectRatio = "original" | "9:16" | "16:9" | "1:1";
type ClipFitMode = "fit" | "fill";
type ClipQualityPreset = "compact" | "standard" | "high";
type ClipTransition = "cut" | "crossfade";
type ClipFraming = { fitMode: ClipFitMode; focalX: number; focalY: number };
type CaptionStyle = { fontSize: number; position: "top" | "center" | "bottom"; color: string; highlightColor: string };
const DEFAULT_CAPTION_STYLE: CaptionStyle = { fontSize: 62, position: "bottom", color: "#ffffff", highlightColor: "#ffff00" };
const CAPTION_PRESETS_STORAGE_KEY = "ai-video-studio.caption-presets.v1";
const DEFAULT_FRAMING: ClipFraming = { fitMode: "fit", focalX: 0.5, focalY: 0.5 };
type AudioMix = { mediaId: string; start: number; timelineStart: number; duration: number | null; fadeIn: number; fadeOut: number; gain: number; sourceGain: number };
const DEFAULT_AUDIO_MIX: AudioMix = { mediaId: "", start: 0, timelineStart: 0, duration: null, fadeIn: 0, fadeOut: 0, gain: 0.5, sourceGain: 1 };
type QueuedClipRange = { key: string; mediaId: string; start: number; end: number; playbackSpeed: number; qualityPreset: ClipQualityPreset; transition: ClipTransition; transitionDuration: number; aspectRatio: ClipAspectRatio; framing: ClipFraming; burnCaptions: boolean; highlightWords: boolean; captionStyle: CaptionStyle; audioMix: AudioMix };
type ClipRange = { start: string; end: string };
type DraftStatus = "saving" | "saved" | "error";

type Collection = { id: string; name: string; created_at: string; project_ids: string[] };

type Project = {
  id: string;
  name: string;
  created_at: string;
  updated_at: string;
  is_favorite: boolean;
  is_archived: boolean;
  tags: string[];
};;

type Media = {
  id: string;
  project_id: string;
  original_name: string;
  size_bytes: number;
  sha256: string;
  duration_seconds: number;
  width: number;
  height: number;
  video_codec: string;
  audio_codec: string | null;
  imported_at: string;
};

type Clip = {
  id: string;
  project_id: string;
  media_id: string;
  start_seconds: number;
  end_seconds: number;
  duration_seconds: number;
  playback_speed: number;
  quality_preset: ClipQualityPreset;
  transition: ClipTransition;
  transition_duration_seconds: number;
  aspect_ratio: ClipAspectRatio;
  file_name: string;
  size_bytes: number;
  created_at: string;
};

type Task = {
  id: string;
  kind: string;
  media_id: string;
  status: string;
  progress: number;
  message: string;
  error_message: string | null;
  created_at: string;
};

type EditCommandPreview = {
  command: string;
  model_name: string;
  action: "increase_caption_size" | "set_aspect_ratio" | "enable_word_highlight" | "unsupported";
  amount: number;
  aspect_ratio: ClipAspectRatio;
  fit_mode: ClipFitMode;
  reason: string;
};

type TranscriptEditHistory = { segment_index: number; can_undo: boolean; can_redo: boolean };

type AudioSilenceInterval = { start_seconds: number; end_seconds: number; duration_seconds: number };
type AudioAnalysis = { media_id: string; duration_seconds: number; sample_rate_hz: number; threshold_dbfs: number; minimum_silence_seconds: number; rms_dbfs: number | null; peak_dbfs: number | null; silence_intervals: AudioSilenceInterval[]; analyzer_version: string; cached: boolean };
type VisualSceneEvent = { timestamp_seconds: number; event_type: "scene_change"; intensity: number; duration_seconds: number | null };
type TimelineEvidence = { canonical_domain: string; offset_to_canonical_seconds: number | null; offset_status: "measured" | "unknown" };
type VisualAnalysis = { media_id: string; duration_seconds: number; sensitivity: number; minimum_event_gap_seconds: number; events: VisualSceneEvent[]; analyzer_version: string; evidence: Record<string, unknown>; timeline_alignment: TimelineEvidence | null; limitations: string[]; cached: boolean };

type Transcript = {
  id: string;
  media_id: string;
  language: string | null;
  language_probability: number | null;
  model_name: string;
  segments: { start: number; end: number; text: string; words: { start: number; end: number; text: string }[] }[];
  created_at: string;
};

type LocalHighlight = {
  start_index: number;
  end_index: number;
  start_seconds: number;
  end_seconds: number;
  text: string;
  category: "overall" | "funny" | "emotional" | "surprising" | "informative" | "reaction" | "discussion" | "story" | "gameplay";
  score: number;
  rationale: string;
  duplicate_of_start_seconds?: number | null;
};
type ClipMetadata = {
  transcription_id: string;
  start_seconds: number;
  end_seconds: number;
  style: "balanced" | "curiosity" | "educational" | "playful";
  model_name: string;
  transcript_fingerprint: string;
  generated_at: string;
  cached: boolean;
  titles: string[];
  description: string;
  hashtags: string[];
  keywords: string[];
  thumbnail_idea: string;
  classification: string;
};
type LocalHighlights = {
  transcription_id: string;
  model_name: string;
  transcript_fingerprint: string;
  generated_at: string;
  cached: boolean;
  timestamp_basis: "transcript_local_seconds" | "player_presentation_seconds";
  highlights: LocalHighlight[];
};


const API = import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8765/api/v1";

const apiSession = createApiSessionClient({
  apiBase: API,
  fetchImpl: (input, init) => window.fetch(input, init),
  getBootstrapToken: () => invoke<string>("api_auth_token"),
  enabled: () => isTauri() && !import.meta.env.DEV,
});

async function apiFetch(input: RequestInfo | URL, init: RequestInit = {}): Promise<Response> {
  return apiSession.fetch(input, init);
}


async function errorMessage(response: Response, fallback: string) {
  const payload = await response.json().catch(() => ({}));
  return typeof payload.detail === "string" ? payload.detail : fallback;
}

function formatDuration(seconds: number) {
  const total = Math.floor(seconds);
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const remainder = total % 60;
  return hours
    ? `${hours}:${String(minutes).padStart(2, "0")}:${String(remainder).padStart(2, "0")}`
    : `${minutes}:${String(remainder).padStart(2, "0")}`;
}

function formatBytes(bytes: number) {
  const units = ["B", "KB", "MB", "GB"];
  let value = bytes;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${value.toFixed(unit ? 1 : 0)} ${units[unit]}`;
}

type HighlightSuggestion = {
  index: number;
  start: number;
  end: number;
  text: string;
  reasons: string[];
};

function suggestHighlights(segments: Transcript["segments"]): HighlightSuggestion[] {
  const hookPhrases = [
    "a verdade", "o segredo", "ninguém", "nunca", "como fazer", "por que",
    "descobri", "you won't", "the truth", "nobody", "never", "how to",
    "why", "the secret", "la verdad", "nadie", "cómo", "por qué",
  ];

  return segments
    .map((segment, index) => {
      const text = segment.text.trim();
      const normalized = text.toLocaleLowerCase();
      const reasons: string[] = [];
      if (/[?？¿]/u.test(text)) reasons.push("pergunta");
      if (/[!！¡]/u.test(text)) reasons.push("ênfase");
      if (hookPhrases.some((phrase) => normalized.includes(phrase))) {
        reasons.push("expressão de gancho");
      }
      return { index, start: segment.start, end: segment.end, text, reasons };
    })
    .filter((suggestion) => suggestion.reasons.length > 0)
    .sort((a, b) => b.reasons.length - a.reasons.length || a.start - b.start)
    .slice(0, 5);
}

export default function App() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [collections, setCollections] = useState<Collection[]>([]);
  const [selectedCollectionId, setSelectedCollectionId] = useState("");
  const [showArchivedProjects, setShowArchivedProjects] = useState(false);
  const [restoreFile, setRestoreFile] = useState<File | null>(null);
  const [restoringBackup, setRestoringBackup] = useState(false);
  const [restoreMessage, setRestoreMessage] = useState("");
  const [hardware, setHardware] = useState<HardwareReport | null>(null);
  const [searchQuery, setSearchQuery] = useState("");
  const [searchMode, setSearchMode] = useState<"literal" | "semantic">("literal");
  const [semanticJobId, setSemanticJobId] = useState<string | null>(null);
  const [searchProgress, setSearchProgress] = useState(0);
  const [searchResults, setSearchResults] = useState<{ transcription_id: string; media_id: string; media_name: string; project_id: string; project_name: string; language: string | null; start_seconds: number; end_seconds: number; text: string; similarity?: number }[]>([]);
  const [pendingSearchJump, setPendingSearchJump] = useState<{ mediaId: string; start: number; end: number } | null>(null);
  const [searchLoading, setSearchLoading] = useState(false);
  const [searchCompleted, setSearchCompleted] = useState(false);
  const [searchError, setSearchError] = useState("");
  const [hardwareLoading, setHardwareLoading] = useState(false);
  const [hardwareError, setHardwareError] = useState("");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [apiError, setApiError] = useState("");
  const [connection, setConnection] = useState<"checking" | "online" | "offline">("checking");
  const [activeProject, setActiveProject] = useState<Project | null>(null);
  const activeProjectIdRef = useRef<string | null>(null);
  const visualAnalysisStarts = useRef(new Set<string>());
  const audioAnalysisStarts = useRef(new Set<string>());
  const [media, setMedia] = useState<Media[]>([]);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [importing, setImporting] = useState(false);
  const [clips, setClips] = useState<Clip[]>([]);
  const [clipRanges, setClipRanges] = useState<Record<string, ClipRange>>({});
  const [clipPlaybackSpeed, setClipPlaybackSpeed] = useState<Record<string, number>>({});
  const [clipQualityPreset, setClipQualityPreset] = useState<Record<string, ClipQualityPreset>>({});
  const [clipTransition, setClipTransition] = useState<Record<string, ClipTransition>>({});
  const [clipTransitionDuration, setClipTransitionDuration] = useState<Record<string, number>>({});
  const [clipAspects, setClipAspects] = useState<Record<string, ClipAspectRatio>>({});
  const [clipFraming, setClipFraming] = useState<Record<string, ClipFraming>>({});
  const [clipBurnCaptions, setClipBurnCaptions] = useState<Record<string, boolean>>({});
  const [clipHighlightWords, setClipHighlightWords] = useState<Record<string, boolean>>({});
  const [captionStyles, setCaptionStyles] = useState<Record<string, CaptionStyle>>({});
  const [captionPresets, setCaptionPresets] = useState<CaptionPreset[]>(() => {
    try { return parseCaptionPresets(typeof window === "undefined" ? null : window.localStorage.getItem(CAPTION_PRESETS_STORAGE_KEY)); }
    catch { return []; }
  });
  const [captionPresetName, setCaptionPresetName] = useState("");
  const [selectedCaptionPresetId, setSelectedCaptionPresetId] = useState("");
  const [editCommandTexts, setEditCommandTexts] = useState<Record<string, string>>({});
  const [editCommandProposals, setEditCommandProposals] = useState<Record<string, EditCommandPreview | undefined>>({});
  const [editCommandLoading, setEditCommandLoading] = useState<Record<string, boolean>>({});
  const [clipAudioMix, setClipAudioMix] = useState<Record<string, AudioMix>>({});
  const [draftSaveStatus, setDraftSaveStatus] = useState<Record<string, DraftStatus | undefined>>({});
  const draftTimers = useRef<Record<string, number>>({});
  const videoPlayers = useRef<Record<string, HTMLVideoElement | null>>({});
  useEffect(() => {
    for (const [mediaId, speed] of Object.entries(clipPlaybackSpeed)) {
      const player = videoPlayers.current[mediaId];
      if (player && player.playbackRate !== speed) player.playbackRate = speed;
    }
  }, [clipPlaybackSpeed]);
  const [renderingId, setRenderingId] = useState<string | null>(null);
  const [batchRanges, setBatchRanges] = useState<QueuedClipRange[]>([]);
  const [batchBusy, setBatchBusy] = useState(false);
  const [batchProgress, setBatchProgress] = useState(0);
  const [batchTotal, setBatchTotal] = useState(0);
  const [transcripts, setTranscripts] = useState<Transcript[]>([]);
  const [transcriptEditHistory, setTranscriptEditHistory] = useState<Record<string, Record<number, TranscriptEditHistory>>>({});
  const [speechPauseThreshold, setSpeechPauseThreshold] = useState(1.5);
  const [speechCutPadding, setSpeechCutPadding] = useState(0.2);
  const [audioAnalyses, setAudioAnalyses] = useState<Record<string, AudioAnalysis>>({});
  const [audioAnalysisTasks, setAudioAnalysisTasks] = useState<Record<string, Task>>({});
  const [audioAnalysisErrors, setAudioAnalysisErrors] = useState<Record<string, string>>({});
  const [visualAnalyses, setVisualAnalyses] = useState<Record<string, VisualAnalysis>>({});
  const [visualAnalysisTasks, setVisualAnalysisTasks] = useState<Record<string, Task>>({});
  const [visualAnalysisErrors, setVisualAnalysisErrors] = useState<Record<string, string>>({});
  const [visualSensitivities, setVisualSensitivities] = useState<Record<string, number>>({});
  const [visualMinimumGaps, setVisualMinimumGaps] = useState<Record<string, number>>({});
  const [audioThresholds, setAudioThresholds] = useState<Record<string, number>>({});
  const [audioMinimumSilences, setAudioMinimumSilences] = useState<Record<string, number>>({});
  const [tasks, setTasks] = useState<Task[]>([]);
  const [transcribingId, setTranscribingId] = useState<string | null>(null);
  const [transcriptionTaskId, setTranscriptionTaskId] = useState<string | null>(null);
  const [transcriptionProgress, setTranscriptionProgress] = useState(0);
  const [transcriptionMessage, setTranscriptionMessage] = useState("");
  const [transcriptDrafts, setTranscriptDrafts] = useState<Record<string, string>>({});
  const [localHighlights, setLocalHighlights] = useState<Record<string, LocalHighlights>>({});
  const [clipMetadata, setClipMetadata] = useState<Record<string, ClipMetadata>>({});
  const [metadataTaskId, setMetadataTaskId] = useState<string | null>(null);
  const [metadataTargetKey, setMetadataTargetKey] = useState("");
  const [metadataMessage, setMetadataMessage] = useState("");
  const [metadataError, setMetadataError] = useState("");
  const [metadataStyle, setMetadataStyle] = useState<ClipMetadata["style"]>("balanced");
  const [highlightAnalysisTaskId, setHighlightAnalysisTaskId] = useState<string | null>(null);
  const [highlightAnalysisTranscriptId, setHighlightAnalysisTranscriptId] = useState<string | null>(null);
  const [highlightAnalysisMessage, setHighlightAnalysisMessage] = useState("");
  const [highlightAnalysisErrors, setHighlightAnalysisErrors] = useState<Record<string, string>>({});

  useEffect(() => {
    if (!isTauri() || import.meta.env.DEV) return;
    const renewSession = () => {
      void apiSession.ensure().catch((error: unknown) => {
        setApiError(error instanceof Error ? error.message : "Não foi possível renovar a sessão local.");
      });
    };
    const timer = window.setInterval(renewSession, 60_000);
    const onVisibilityChange = () => {
      if (document.visibilityState === "visible") renewSession();
    };
    const revokeSession = () => {
      void apiSession.revoke().catch((error: unknown) => {
        setApiError(error instanceof Error ? error.message : "Não foi possível revogar a sessão local.");
      });
    };
    document.addEventListener("visibilitychange", onVisibilityChange);
    window.addEventListener("pagehide", revokeSession);
    renewSession();
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisibilityChange);
      window.removeEventListener("pagehide", revokeSession);
    };
  }, []);

  const refreshCollections = useCallback(async () => {
    const response = await apiFetch(`${API}/collections`);
    if (!response.ok) throw new Error(await errorMessage(response, "Não foi possível carregar as coleções."));
    setCollections(await response.json());
  }, []);
  const refresh = useCallback(async () => {
    setConnection("checking");
    try {
      let response: Response | null = null;
      const attempts = isTauri() ? 40 : 1;
      for (let attempt = 0; attempt < attempts; attempt += 1) {
        try {
          response = await apiFetch(`${API}/projects`);
          break;
        } catch (error) {
          if (attempt + 1 === attempts) throw error;
          await new Promise((resolve) => window.setTimeout(resolve, 250));
        }
      }
      if (!response) throw new Error("A API local não ficou pronta.");
      if (!response.ok) throw new Error(await errorMessage(response, "A API local não respondeu corretamente."));
      const result: Project[] = await response.json();
      setProjects(result);
      await refreshCollections();
      setApiError("");
      setConnection("online");
      setActiveProject((current) => current ? result.find((item) => item.id === current.id) ?? null : null);
    } catch {
      setApiError("API local indisponível. Inicie o serviço para acessar seus projetos.");
      setConnection("offline");
    }
  }, [refreshCollections]);

  async function searchTranscripts(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (searchQuery.trim().length < 2 || searchLoading) return;
    setSearchLoading(true);
    setSearchError("");
    try {
      if (searchMode === "literal") {
        const response = await apiFetch(`${API}/search?q=${encodeURIComponent(searchQuery.trim())}&limit=100`);
        if (!response.ok) throw new Error(await errorMessage(response, "Não foi possível pesquisar as transcrições."));
        setSearchResults(await response.json());
      } else {
        const started = await apiFetch(`${API}/search/semantic`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ query: searchQuery.trim(), limit: 100 }),
        });
        if (!started.ok) throw new Error(await errorMessage(started, "Não foi possível iniciar a busca semântica local."));
        let job = await started.json();
        setSemanticJobId(job.id);
        for (let attempt = 0; attempt < 3600; attempt += 1) {
          setSearchProgress(job.progress ?? 0);
          if (job.status === "completed") {
            setSearchResults(job.results ?? []);
            break;
          }
          if (job.status === "failed") throw new Error(job.error_message || "A busca semântica local falhou.");
          if (job.status === "cancelled") {
            setSearchResults([]);
            break;
          }
          await new Promise((resolve) => window.setTimeout(resolve, 700));
          const status = await apiFetch(`${API}/search/semantic/${job.id}`);
          if (!status.ok) throw new Error(await errorMessage(status, "Não foi possível acompanhar a busca semântica."));
          job = await status.json();
          if (attempt === 3599) throw new Error("A busca semântica excedeu o tempo de espera. O cache local pode continuar sendo reutilizado.");
        }
      }
      setSearchCompleted(true);
    } catch (error) {
      setSearchError(error instanceof Error ? error.message : "Falha na busca local.");
    } finally {
      setSearchLoading(false);
      setSemanticJobId(null);
    }
  }

  async function cancelSemanticSearch() {
    if (!semanticJobId) return;
    try {
      const response = await apiFetch(`${API}/search/semantic/${semanticJobId}/cancel`, { method: "POST" });
      if (!response.ok) throw new Error(await errorMessage(response, "Não foi possível cancelar a busca local."));
    } catch (error) {
      setSearchError(error instanceof Error ? error.message : "Falha ao cancelar a busca.");
    }
  }

  const refreshHardware = useCallback(async () => {
    setHardwareLoading(true);
    setHardwareError("");
    try {
      const response = await apiFetch(`${API}/hardware`);
      if (!response.ok) throw new Error(await errorMessage(response, "Não foi possível consultar o hardware."));
      setHardware(await response.json());
    } catch (error) {
      setHardwareError(error instanceof Error ? error.message : "Falha ao consultar recursos locais.");
    } finally {
      setHardwareLoading(false);
    }
  }, []);

  const refreshMedia = useCallback(async (projectId: string) => {
    const response = await apiFetch(`${API}/projects/${projectId}/media`);
    if (!response.ok) throw new Error(await errorMessage(response, "Não foi possível carregar a mídia."));
    const loadedMedia: Media[] = await response.json();
    const drafts = await Promise.all(loadedMedia.map(async (item) => {
      const draftResponse = await apiFetch(`${API}/media/${item.id}/edit-draft`);
      if (!draftResponse.ok) throw new Error(await errorMessage(draftResponse, "Não foi possível carregar o rascunho de edição."));
      return await draftResponse.json() as { media_id: string; start_seconds: number; end_seconds: number; aspect_ratio: ClipAspectRatio; fit_mode: ClipFitMode; focal_x: number; focal_y: number; saved: boolean };
    }));
    setMedia(loadedMedia);
    setClipRanges((current) => ({
      ...current,
      ...Object.fromEntries(drafts.map((draft) => [draft.media_id, {
        start: String(draft.start_seconds),
        end: String(draft.end_seconds),
      }])),
    }));
    setClipAspects((current) => ({ ...current, ...Object.fromEntries(drafts.map((draft) => [draft.media_id, draft.aspect_ratio])) }));
    setClipFraming((current) => ({ ...current, ...Object.fromEntries(drafts.map((draft) => [draft.media_id, { fitMode: draft.fit_mode, focalX: draft.focal_x, focalY: draft.focal_y }])) }));
    setDraftSaveStatus((current) => ({
      ...current,
      ...Object.fromEntries(drafts.map((draft) => [draft.media_id, draft.saved ? "saved" : undefined])),
    }));
  }, []);

  const refreshClips = useCallback(async (projectId: string) => {
    const response = await apiFetch(`${API}/projects/${projectId}/clips`);
    if (!response.ok) throw new Error(await errorMessage(response, "Não foi possível carregar os cortes."));
    setClips(await response.json());
  }, []);

  const refreshTranscriptions = useCallback(async (projectId: string) => {
    const response = await apiFetch(`${API}/projects/${projectId}/transcriptions`);
    if (!response.ok) throw new Error(await errorMessage(response, "Não foi possível carregar as transcrições."));
    const loaded: Transcript[] = await response.json();
    setTranscripts(loaded);
    const histories = await Promise.all(loaded.map(async (transcript) => {
      const historyResponse = await apiFetch(API + "/transcriptions/" + transcript.id + "/edit-history");
      if (!historyResponse.ok) return [transcript.id, {}] as const;
      const rows: TranscriptEditHistory[] = await historyResponse.json();
      return [transcript.id, Object.fromEntries(rows.map((row) => [row.segment_index, row]))] as const;
    }));
    setTranscriptEditHistory(Object.fromEntries(histories));
  }, []);

  const refreshTasks = useCallback(async (projectId: string): Promise<Task[]> => {
    const response = await apiFetch(`${API}/projects/${projectId}/tasks`);
    if (!response.ok) throw new Error(await errorMessage(response, "Não foi possível carregar as tarefas."));
    const loadedTasks: Task[] = await response.json();
    setTasks(loadedTasks);
    return loadedTasks;
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  useEffect(() => {
    activeProjectIdRef.current = activeProject?.id ?? null;
  }, [activeProject?.id]);

  useEffect(() => {
    if (!pendingSearchJump || !media.some((item) => item.id === pendingSearchJump.mediaId)) return;
    const player = videoPlayers.current[pendingSearchJump.mediaId];
    if (!player) return;
    updateClipRange(pendingSearchJump.mediaId, {
      start: String(pendingSearchJump.start),
      end: String(pendingSearchJump.end),
    });
    player.currentTime = pendingSearchJump.start;
    player.scrollIntoView({ behavior: "smooth", block: "center" });
    setPendingSearchJump(null);
  }, [media, pendingSearchJump]);

  async function restoreProjectBackup(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!restoreFile || restoringBackup) return;
    setRestoringBackup(true);
    setRestoreMessage("");
    try {
      const payload = new FormData();
      payload.append("file", restoreFile);
      const response = await apiFetch(`${API}/projects/restore`, { method: "POST", body: payload });
      if (!response.ok) throw new Error(await errorMessage(response, "Não foi possível restaurar o backup."));
      const restored = await response.json() as Project;
      setRestoreFile(null);
      setRestoreMessage(`Projeto restaurado: ${restored.name}`);
      await refresh();
      await openProject(restored);
    } catch (error) {
      setRestoreMessage(error instanceof Error ? error.message : "Falha ao restaurar o backup.");
    } finally {
      setRestoringBackup(false);
    }
  }

  async function createProject(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const cleanName = name.trim();
    if (!cleanName || busy) return;
    setBusy(true);
    try {
      const response = await apiFetch(`${API}/projects`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: cleanName }),
      });
      if (!response.ok) throw new Error(await errorMessage(response, "Não foi possível criar o projeto."));
      setName("");
      await refresh();
    } catch (error) {
      setApiError(error instanceof Error ? error.message : "Falha ao criar projeto.");
      setConnection("offline");
    } finally {
      setBusy(false);
    }
  }

  async function openProject(project: Project) {
    activeProjectIdRef.current = project.id;
    setActiveProject(project);
    setMedia([]);
    setClips([]);
    setTranscripts([]);
    setTasks([]);
    setAudioAnalyses({});
    setAudioAnalysisTasks({});
    setAudioAnalysisErrors({});
    setVisualAnalyses({});
    setVisualAnalysisTasks({});
    setVisualAnalysisErrors({});
    setBatchRanges([]);
    setApiError("");
    try {
      const tasksPromise = refreshTasks(project.id);
      await Promise.all([
        refreshMedia(project.id),
        refreshClips(project.id),
        refreshTranscriptions(project.id),
        tasksPromise,
      ]);
      const projectTasks = await tasksPromise;
      if (activeProjectIdRef.current !== project.id) return;

      setVisualAnalysisTasks(Object.fromEntries(
        projectTasks
          .filter((task) => task.kind === "visual_analysis" && ["queued", "running", "cancel_requested"].includes(task.status))
          .map((task) => [task.media_id, task]),
      ));

      const latestCompleted = new Map<string, Task>();
      const latestVisualCompleted = new Map<string, Task>();
      for (const task of projectTasks) {
        if (task.kind === "audio_analysis" && task.status === "completed" && !latestCompleted.has(task.media_id)) {
          latestCompleted.set(task.media_id, task);
        }
        if (task.kind === "visual_analysis" && task.status === "completed" && !latestVisualCompleted.has(task.media_id)) {
          latestVisualCompleted.set(task.media_id, task);
        }
      }
      const restored = await Promise.all(Array.from(latestCompleted, async ([mediaId, task]) => {
        const response = await apiFetch(`${API}/tasks/${task.id}/audio-analysis`);
        if (!response.ok) return null;
        const payload: { analysis: AudioAnalysis | null } = await response.json();
        return payload.analysis ? [mediaId, payload.analysis] as const : null;
      }));
      if (activeProjectIdRef.current !== project.id) return;
      setAudioAnalyses((current) => ({ ...current, ...Object.fromEntries(restored.filter((item): item is readonly [string, AudioAnalysis] => item !== null)) }));
      const restoredVisual = await Promise.all(Array.from(latestVisualCompleted, async ([mediaId, task]) => {
        const response = await apiFetch(`${API}/tasks/${task.id}/visual-analysis`);
        if (!response.ok) return null;
        const payload: { analysis: VisualAnalysis | null } = await response.json();
        return payload.analysis ? [mediaId, payload.analysis] as const : null;
      }));
      if (activeProjectIdRef.current !== project.id) return;
      setVisualAnalyses((current) => ({ ...current, ...Object.fromEntries(restoredVisual.filter((item): item is readonly [string, VisualAnalysis] => item !== null)) }));
    } catch (error) {
      setApiError(error instanceof Error ? error.message : "Falha ao abrir projeto.");
    }
  }

  function openSearchResult(result: (typeof searchResults)[number]) {
    const project = projects.find((entry) => entry.id === result.project_id);
    if (!project) {
      setSearchError("Este projeto não está mais disponível.");
      return;
    }
    setPendingSearchJump({ mediaId: result.media_id, start: result.start_seconds, end: result.end_seconds });
    if (activeProject?.id !== project.id) void openProject(project);
  }

  async function renameProject(project: Project) {
    const nextName = window.prompt("Novo nome do projeto", project.name)?.trim();
    if (!nextName || nextName === project.name) return;
    try {
      const response = await apiFetch(`${API}/projects/${project.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: nextName }),
      });
      if (!response.ok) throw new Error(await errorMessage(response, "Não foi possível renomear o projeto."));
      await refresh();
    } catch (error) {
      setApiError(error instanceof Error ? error.message : "Falha ao renomear projeto.");
      setConnection("offline");
    }
  }

  async function createCollection() {
    const name = window.prompt("Nome da coleção");
    if (name === null || !name.trim()) return;
    try {
      const response = await apiFetch(`${API}/collections`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name }) });
      if (!response.ok) throw new Error(await errorMessage(response, "Não foi possível criar a coleção."));
      const created: Collection = await response.json();
      await refreshCollections();
      setSelectedCollectionId(created.id);
    } catch (error) { setApiError(error instanceof Error ? error.message : "Falha ao criar coleção."); }
  }

  async function renameSelectedCollection() {
    const collection = collections.find((item) => item.id === selectedCollectionId);
    if (!collection) return;
    const name = window.prompt("Novo nome da coleção", collection.name);
    if (name === null || !name.trim()) return;
    try {
      const response = await apiFetch(`${API}/collections/${collection.id}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name }) });
      if (!response.ok) throw new Error(await errorMessage(response, "Não foi possível renomear a coleção."));
      await refreshCollections();
    } catch (error) { setApiError(error instanceof Error ? error.message : "Falha ao renomear coleção."); }
  }

  async function deleteSelectedCollection() {
    const collection = collections.find((item) => item.id === selectedCollectionId);
    if (!collection || !window.confirm(`Excluir a coleção “${collection.name}”? Os projetos e arquivos serão preservados.`)) return;
    try {
      const response = await apiFetch(`${API}/collections/${collection.id}`, { method: "DELETE" });
      if (!response.ok) throw new Error(await errorMessage(response, "Não foi possível excluir a coleção."));
      setSelectedCollectionId("");
      await refreshCollections();
    } catch (error) { setApiError(error instanceof Error ? error.message : "Falha ao excluir coleção."); }
  }

  async function addProjectToCollection(projectId: string, collectionId: string) {
    if (!collectionId) return;
    try {
      const response = await apiFetch(`${API}/collections/${collectionId}/projects/${projectId}`, { method: "POST" });
      if (!response.ok) throw new Error(await errorMessage(response, "Não foi possível incluir o projeto."));
      await refreshCollections();
    } catch (error) { setApiError(error instanceof Error ? error.message : "Falha ao incluir projeto."); }
  }

  async function removeProjectFromCollection(projectId: string, collectionId: string) {
    try {
      const response = await apiFetch(`${API}/collections/${collectionId}/projects/${projectId}`, { method: "DELETE" });
      if (!response.ok) throw new Error(await errorMessage(response, "Não foi possível remover o projeto da coleção."));
      await refreshCollections();
    } catch (error) { setApiError(error instanceof Error ? error.message : "Falha ao remover projeto da coleção."); }
  }
  async function updateProjectOrganization(project: Project, patch: { is_favorite?: boolean; is_archived?: boolean; tags?: string[] }) {
    try {
      const response = await apiFetch(`${API}/projects/${project.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(patch),
      });
      if (!response.ok) throw new Error(await errorMessage(response, "Não foi possível atualizar o projeto."));
      await refresh();
    } catch (error) {
      setApiError(error instanceof Error ? error.message : "Falha ao atualizar projeto.");
      setConnection("offline");
    }
  }

  function editProjectTags(project: Project) {
    const value = window.prompt("Tags do projeto, separadas por vírgulas", project.tags.join(", "));
    if (value === null) return;
    void updateProjectOrganization(project, { tags: value.split(",").map((tag) => tag.trim()).filter(Boolean) });
  }
  async function deleteProject(project: Project) {
    if (!window.confirm(`Excluir o projeto “${project.name}” e a mídia importada? Essa ação não pode ser desfeita.`)) return;
    try {
      const response = await apiFetch(`${API}/projects/${project.id}`, { method: "DELETE" });
      if (!response.ok) throw new Error(await errorMessage(response, "Não foi possível excluir o projeto."));
      if (activeProject?.id === project.id) {
        setActiveProject(null);
        setMedia([]);
        setClips([]);
        setTranscripts([]);
      }
      await refresh();
    } catch (error) {
      setApiError(error instanceof Error ? error.message : "Falha ao excluir projeto.");
      setConnection("offline");
    }
  }

  async function importVideo(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedFile || !activeProject || importing) return;
    setImporting(true);
    setApiError("");
    try {
      const form = new FormData();
      form.append("file", selectedFile);
      const response = await apiFetch(`${API}/projects/${activeProject.id}/media`, {
        method: "POST",
        body: form,
      });
      if (!response.ok) throw new Error(await errorMessage(response, "Não foi possível importar o vídeo."));
      setSelectedFile(null);
      await refreshMedia(activeProject.id);
      await refreshClips(activeProject.id);
      await refreshTranscriptions(activeProject.id);
      await refreshTasks(activeProject.id);
      await refresh();
    } catch (error) {
      setApiError(error instanceof Error ? error.message : "Falha ao importar vídeo.");
    } finally {
      setImporting(false);
    }
  }

  function selectClipRange(mediaId: string, start: number, end: number) {
    updateClipRange(mediaId, { start: String(start), end: String(end) });
    const player = videoPlayers.current[mediaId];
    if (player) player.currentTime = start;
  }

  function updateClipFraming(mediaId: string, patch: Partial<ClipFraming>) {
    const next = { ...(clipFraming[mediaId] ?? DEFAULT_FRAMING), ...patch };
    setClipFraming((current) => ({ ...current, [mediaId]: next }));
    updateClipRange(mediaId, clipRanges[mediaId] ?? { start: "0", end: "30" }, clipAspects[mediaId] ?? "original", next);
  }

  function updateClipRange(mediaId: string, range: ClipRange, aspectRatio: ClipAspectRatio = clipAspects[mediaId] ?? "original", framing: ClipFraming = clipFraming[mediaId] ?? DEFAULT_FRAMING) {
    setClipRanges((current) => ({ ...current, [mediaId]: range }));
    setDraftSaveStatus((current) => ({ ...current, [mediaId]: "saving" }));
    const pending = draftTimers.current[mediaId];
    if (pending) window.clearTimeout(pending);
    draftTimers.current[mediaId] = window.setTimeout(async () => {
      const start = Number(range.start);
      const end = Number(range.end);
      if (!Number.isFinite(start) || !Number.isFinite(end) || start < 0 || end <= start) {
        setDraftSaveStatus((current) => ({ ...current, [mediaId]: "error" }));
        delete draftTimers.current[mediaId];
        return;
      }
      try {
        const response = await apiFetch(`${API}/media/${mediaId}/edit-draft`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ start_seconds: start, end_seconds: end, aspect_ratio: aspectRatio, fit_mode: framing.fitMode, focal_x: framing.focalX, focal_y: framing.focalY }),
        });
        if (!response.ok) throw new Error(await errorMessage(response, "Não foi possível salvar o rascunho."));
        setDraftSaveStatus((current) => ({ ...current, [mediaId]: "saved" }));
      } catch {
        setDraftSaveStatus((current) => ({ ...current, [mediaId]: "error" }));
      } finally {
        delete draftTimers.current[mediaId];
      }
    }, 600);
  }

  useEffect(() => () => {
    Object.values(draftTimers.current).forEach((timer) => window.clearTimeout(timer));
  }, []);

  function queuedClipRange(item: Media, start: number, end: number): QueuedClipRange {
    return { key: crypto.randomUUID(), mediaId: item.id, start, end, playbackSpeed: clipPlaybackSpeed[item.id] ?? 1, qualityPreset: clipQualityPreset[item.id] ?? "standard", transition: clipTransition[item.id] ?? "cut", transitionDuration: clipTransitionDuration[item.id] ?? 0.25,
      aspectRatio: clipAspects[item.id] ?? "original", framing: clipFraming[item.id] ?? DEFAULT_FRAMING,
      burnCaptions: clipBurnCaptions[item.id] ?? false, highlightWords: clipHighlightWords[item.id] ?? false,
      captionStyle: captionStyles[item.id] ?? DEFAULT_CAPTION_STYLE, audioMix: clipAudioMix[item.id] ?? DEFAULT_AUDIO_MIX };
  }

  function splitClipAtPlayhead(item: Media) {
    const selected = clipRanges[item.id] ?? { start: "0", end: String(Math.min(item.duration_seconds, 30)) };
    const start = Number(selected.start);
    const end = Number(selected.end);
    const position = videoPlayers.current[item.id]?.currentTime;
    if (!Number.isFinite(start) || !Number.isFinite(end) || start < 0 || end <= start || end > item.duration_seconds || position === undefined) {
      setApiError("Selecione um intervalo válido e posicione o player antes de dividi-lo.");
      return;
    }
    try {
      const parts = splitInterval(start, end, position);
      setBatchRanges((current) => [...current, ...parts.map((part) => queuedClipRange(item, part.start, part.end))]);
      setApiError("");
    } catch (error) {
      setApiError(error instanceof Error ? error.message === "The split position must leave two usable intervals"
        ? "A posição atual precisa deixar pelo menos 0,05 s em cada parte do corte."
        : "Não foi possível dividir o intervalo selecionado." : "Não foi possível dividir o intervalo selecionado.");
    }
  }

  function addClipRangeToBatch(item: Media, override?: { start: number; end: number }) {
    const range = clipRanges[item.id] ?? { start: "0", end: String(Math.min(item.duration_seconds, 30)) };
    const start = override?.start ?? Number(range.start);
    const end = override?.end ?? Number(range.end);
    if (!Number.isFinite(start) || !Number.isFinite(end) || start < 0 || end <= start || end > item.duration_seconds) {
      setApiError("Informe um intervalo válido dentro da duração do vídeo.");
      return;
    }
    setBatchRanges((current) => [...current, queuedClipRange(item, start, end)]);
    setApiError("");
  }

  function removeTranscriptSegmentFromSequence(item: Media, segment: Transcript["segments"][number]) {
    const selected = clipRanges[item.id] ?? { start: "0", end: String(Math.min(item.duration_seconds, 30)) };
    const selectedStart = Number(selected.start);
    const selectedEnd = Number(selected.end);
    if (!Number.isFinite(selectedStart) || !Number.isFinite(selectedEnd) || selectedStart < 0 || selectedEnd <= selectedStart || selectedEnd > item.duration_seconds) {
      setApiError("Selecione um intervalo válido antes de remover uma frase.");
      return;
    }

    const affected = batchRanges.filter((entry) => entry.mediaId === item.id && segment.start < entry.end && segment.end > entry.start);
    const sources = affected.length ? affected : [{
      key: "draft", mediaId: item.id, start: selectedStart, end: selectedEnd,
      playbackSpeed: clipPlaybackSpeed[item.id] ?? 1, qualityPreset: clipQualityPreset[item.id] ?? "standard", transition: clipTransition[item.id] ?? "cut", transitionDuration: clipTransitionDuration[item.id] ?? 0.25, aspectRatio: clipAspects[item.id] ?? "original", framing: clipFraming[item.id] ?? DEFAULT_FRAMING,
      burnCaptions: clipBurnCaptions[item.id] ?? false, highlightWords: clipHighlightWords[item.id] ?? false,
      captionStyle: captionStyles[item.id] ?? DEFAULT_CAPTION_STYLE, audioMix: clipAudioMix[item.id] ?? DEFAULT_AUDIO_MIX,
    }];
    let removedDuration = 0;
    const replacements = new Map<string, QueuedClipRange[]>();
    for (const source of sources) {
      const cut = subtractInterval(source.start, source.end, segment.start, segment.end);
      if (cut.overlap <= 0) continue;
      removedDuration += cut.overlap;
      replacements.set(source.key, cut.intervals.map((interval) => ({
        ...source, key: crypto.randomUUID(), start: interval.start, end: interval.end,
      })));
    }
    if (removedDuration <= 0) {
      setApiError("A frase não cruza o intervalo selecionado nem os itens da sequência.");
      return;
    }
    if (affected.length) {
      const nextQueue = batchRanges.flatMap((entry) => replacements.get(entry.key) ?? [entry]);
      if (nextQueue.length === 0) {
        setApiError("A frase ocupa todos os itens da sequência; escolha um trecho menor para preservar vídeo.");
        return;
      }
      if (nextQueue.length === 1 && nextQueue[0].mediaId === item.id) {
        const remaining = nextQueue[0];
        setBatchRanges([]);
        setClipAspects((current) => ({ ...current, [item.id]: remaining.aspectRatio }));
        setClipFraming((current) => ({ ...current, [item.id]: remaining.framing }));
        setClipBurnCaptions((current) => ({ ...current, [item.id]: remaining.burnCaptions }));
        setClipHighlightWords((current) => ({ ...current, [item.id]: remaining.highlightWords }));
        setCaptionStyles((current) => ({ ...current, [item.id]: remaining.captionStyle }));
        setClipAudioMix((current) => ({ ...current, [item.id]: remaining.audioMix }));
        updateClipRange(item.id, { start: String(remaining.start), end: String(remaining.end) }, remaining.aspectRatio, remaining.framing);
      } else {
        setBatchRanges(nextQueue);
      }
    } else {
      const parts = replacements.get("draft") ?? [];
      if (parts.length === 0) {
        setApiError("A frase ocupa todo o intervalo selecionado; escolha um trecho maior para preservar vídeo.");
        return;
      }
      if (parts.length === 1) {
        updateClipRange(item.id, { start: String(parts[0].start), end: String(parts[0].end) }, parts[0].aspectRatio, parts[0].framing);
      } else {
        setBatchRanges((current) => [...current, ...parts]);
      }
    }
    setApiError("");
  }

  async function exportMontageBatch() {
    if (!activeProject || batchBusy || batchRanges.length < 2) return;
    const queue = [...batchRanges];
    if (new Set(queue.map((entry) => entry.mediaId)).size !== 1 ||
        queue.some((entry) => entry.playbackSpeed !== queue[0].playbackSpeed || entry.qualityPreset !== queue[0].qualityPreset || entry.transition !== queue[0].transition || entry.transitionDuration !== queue[0].transitionDuration || entry.aspectRatio !== queue[0].aspectRatio || entry.framing.fitMode !== queue[0].framing.fitMode || entry.framing.focalX !== queue[0].framing.focalX || entry.framing.focalY !== queue[0].framing.focalY || entry.burnCaptions !== queue[0].burnCaptions || entry.highlightWords !== queue[0].highlightWords || JSON.stringify(entry.captionStyle) !== JSON.stringify(queue[0].captionStyle) || JSON.stringify(entry.audioMix) !== JSON.stringify(queue[0].audioMix))) {
      setApiError("Para combinar, use intervalos do mesmo vídeo e do mesmo formato de saída.");
      return;
    }
    const projectId = activeProject.id;
    const mediaId = queue[0].mediaId;
    setBatchBusy(true);
    setBatchProgress(0);
    setBatchTotal(1);
    setApiError("");
    try {
      const response = await apiFetch(`${API}/projects/${projectId}/media/${mediaId}/montages`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          segments: queue.map(({ start, end }) => ({ start_seconds: start, end_seconds: end })),
          playback_speed: queue[0].playbackSpeed,
          quality_preset: queue[0].qualityPreset,
          transition: queue[0].transition,
          transition_duration_seconds: queue[0].transitionDuration,
          aspect_ratio: queue[0].aspectRatio,
          fit_mode: queue[0].framing.fitMode,
          focal_x: queue[0].framing.focalX,
          focal_y: queue[0].framing.focalY,
          burn_captions: queue[0].burnCaptions,
          caption_word_highlight: queue[0].highlightWords,
          caption_font_size: queue[0].captionStyle.fontSize,
          caption_position: queue[0].captionStyle.position,
          caption_color: queue[0].captionStyle.color,
          caption_highlight_color: queue[0].captionStyle.highlightColor,
          audio_media_id: queue[0].audioMix.mediaId || null,
          audio_start_seconds: queue[0].audioMix.start,
          audio_timeline_start_seconds: queue[0].audioMix.timelineStart,
          audio_duration_seconds: queue[0].audioMix.duration,
          audio_fade_in_seconds: queue[0].audioMix.fadeIn,
          audio_fade_out_seconds: queue[0].audioMix.fadeOut,
          audio_gain: queue[0].audioMix.gain,
          source_audio_gain: queue[0].audioMix.sourceGain,
        }),
      });
      if (!response.ok) throw new Error(await errorMessage(response, "Não foi possível combinar os intervalos."));
      setBatchProgress(1);
      setBatchRanges([]);
    } catch (error) {
      setApiError(error instanceof Error ? error.message : "Falha ao combinar os intervalos.");
    } finally {
      try {
        await refreshClips(projectId);
      } catch (error) {
        setApiError((current) => formatBatchRefreshError(current, error));
      }
      setBatchBusy(false);
    }
  }

  async function exportClipBatch() {
    if (!activeProject || batchBusy || batchRanges.length === 0) return;
    const projectId = activeProject.id;
    const queue = [...batchRanges];
    setBatchBusy(true);
    setBatchProgress(0);
    setBatchTotal(queue.length);
    setApiError("");
    let completed = 0;
    try {
      for (const queued of queue) {
        const response = await apiFetch(`${API}/projects/${projectId}/media/${queued.mediaId}/clips`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(buildClipExportPayload(queued)),
        });
        if (!response.ok) throw new Error(await errorMessage(response, "Não foi possível renderizar um dos cortes."));
        completed += 1;
        setBatchProgress(completed);
        setBatchRanges((current) => current.filter((entry) => entry.key !== queued.key));
      }
      setBatchRanges([]);
    } catch (error) {
      const detail = error instanceof Error ? error.message : "Falha ao exportar o lote.";
      setApiError(`Lote interrompido: ${completed} de ${queue.length} corte(s) concluído(s). ${detail}`);
    } finally {
      try {
        await refreshClips(projectId);
      } catch (error) {
        setApiError((current) => formatBatchRefreshError(current, error));
      }
      setBatchBusy(false);
    }
  }

  async function deleteClip(clip: Clip) {
    if (!activeProject) return;
    if (!window.confirm("Excluir o MP4 exportado '" + clip.file_name + "'? A mídia original será preservada.")) return;
    try {
      const response = await apiFetch(`${API}/clips/${clip.id}`, { method: "DELETE" });
      if (!response.ok) throw new Error(await errorMessage(response, "Não foi possível excluir o corte."));
      await refreshClips(activeProject.id);
    } catch (error) {
      setApiError(error instanceof Error ? error.message : "Falha ao excluir o corte.");
    }
  }

  async function renderClip(item: Media) {
    if (!activeProject || renderingId || batchBusy) return;
    const range = clipRanges[item.id] ?? { start: "0", end: String(Math.min(item.duration_seconds, 30)) };
    const start = Number(range.start);
    const end = Number(range.end);
    if (!Number.isFinite(start) || !Number.isFinite(end) || start < 0 || end <= start || end > item.duration_seconds) {
      setApiError("Informe um intervalo válido dentro da duração do vídeo.");
      return;
    }
    setRenderingId(item.id);
    setApiError("");
    try {
      const response = await apiFetch(`${API}/projects/${activeProject.id}/media/${item.id}/clips`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ start_seconds: start, end_seconds: end, playback_speed: clipPlaybackSpeed[item.id] ?? 1, quality_preset: clipQualityPreset[item.id] ?? "standard", aspect_ratio: clipAspects[item.id] ?? "original", fit_mode: (clipFraming[item.id] ?? DEFAULT_FRAMING).fitMode, focal_x: (clipFraming[item.id] ?? DEFAULT_FRAMING).focalX, focal_y: (clipFraming[item.id] ?? DEFAULT_FRAMING).focalY, burn_captions: clipBurnCaptions[item.id] ?? false, caption_word_highlight: clipHighlightWords[item.id] ?? false, caption_font_size: (captionStyles[item.id] ?? DEFAULT_CAPTION_STYLE).fontSize, caption_position: (captionStyles[item.id] ?? DEFAULT_CAPTION_STYLE).position, caption_color: (captionStyles[item.id] ?? DEFAULT_CAPTION_STYLE).color, caption_highlight_color: (captionStyles[item.id] ?? DEFAULT_CAPTION_STYLE).highlightColor, audio_media_id: (clipAudioMix[item.id] ?? DEFAULT_AUDIO_MIX).mediaId || null, audio_start_seconds: (clipAudioMix[item.id] ?? DEFAULT_AUDIO_MIX).start, audio_timeline_start_seconds: (clipAudioMix[item.id] ?? DEFAULT_AUDIO_MIX).timelineStart, audio_duration_seconds: (clipAudioMix[item.id] ?? DEFAULT_AUDIO_MIX).duration, audio_fade_in_seconds: (clipAudioMix[item.id] ?? DEFAULT_AUDIO_MIX).fadeIn, audio_fade_out_seconds: (clipAudioMix[item.id] ?? DEFAULT_AUDIO_MIX).fadeOut, audio_gain: (clipAudioMix[item.id] ?? DEFAULT_AUDIO_MIX).gain, source_audio_gain: (clipAudioMix[item.id] ?? DEFAULT_AUDIO_MIX).sourceGain }),
      });
      if (!response.ok) throw new Error(await errorMessage(response, "Não foi possível renderizar o corte."));
      await refreshClips(activeProject.id);
    } catch (error) {
      setApiError(error instanceof Error ? error.message : "Falha ao renderizar o corte.");
    } finally {
      setRenderingId(null);
    }
  }

  async function analyzeTranscriptHighlights(transcriptionId: string) {
    if (highlightAnalysisTaskId) return;
    setHighlightAnalysisTranscriptId(transcriptionId);
    setHighlightAnalysisErrors((current) => ({ ...current, [transcriptionId]: "" }));
    setHighlightAnalysisMessage("Calculando sugestões determinísticas locais…");
    try {
      const cachedResponse = await apiFetch(API + "/transcriptions/" + transcriptionId + "/highlights");
      if (cachedResponse.ok) {
        const cached: LocalHighlights = await cachedResponse.json();
        setLocalHighlights((current) => ({ ...current, [transcriptionId]: cached }));
        setHighlightAnalysisMessage("Sugestões determinísticas carregadas do cache local.");
        return;
      }
      if (cachedResponse.status !== 404) {
        throw new Error(await errorMessage(cachedResponse, "Não foi possível carregar o resultado salvo."));
      }
      const started = await apiFetch(API + "/transcriptions/" + transcriptionId + "/highlights", { method: "POST" });
      if (!started.ok) throw new Error(await errorMessage(started, "Não foi possível iniciar a análise local."));
      const task: Task = await started.json();
      setHighlightAnalysisTaskId(task.id);
      let state = task;
      while (state.status !== "completed" && state.status !== "cancelled" && state.status !== "failed") {
        setHighlightAnalysisMessage(state.message + " · " + Math.round(state.progress) + "%");
        await new Promise((resolve) => window.setTimeout(resolve, 1000));
        const response = await apiFetch(API + "/tasks/" + task.id);
        if (!response.ok) throw new Error(await errorMessage(response, "Não foi possível consultar a análise local."));
        state = await response.json() as Task;
        if (activeProject) await refreshTasks(activeProject.id);
      }
      if (state.status === "failed") throw new Error(state.error_message ?? "A análise local falhou.");
      if (state.status === "cancelled") {
        setHighlightAnalysisMessage("Análise cancelada.");
        return;
      }
      const resultResponse = await apiFetch(API + "/transcriptions/" + transcriptionId + "/highlights");
      if (!resultResponse.ok) throw new Error(await errorMessage(resultResponse, "Não foi possível carregar as sugestões locais."));
      const result: LocalHighlights = await resultResponse.json();
      setLocalHighlights((current) => ({ ...current, [transcriptionId]: result }));
      if (activeProject) await refreshTasks(activeProject.id);
    } catch (error) {
      setHighlightAnalysisErrors((current) => ({
        ...current,
        [transcriptionId]: error instanceof Error ? error.message : "Falha ao gerar sugestões locais.",
      }));
    } finally {
      setHighlightAnalysisTaskId(null);
      setHighlightAnalysisTranscriptId(null);
    }
  }

  function clipMetadataKey(transcriptionId: string, start: number, end: number, style: ClipMetadata["style"]) {
    return transcriptionId + ":" + start.toFixed(3) + ":" + end.toFixed(3) + ":" + style;
  }

  async function generateClipMetadata(transcriptionId: string, start: number, end: number) {
    if (metadataTaskId) return;
    const style = metadataStyle;
    const key = clipMetadataKey(transcriptionId, start, end, style);
    const params = new URLSearchParams({
      start_seconds: start.toFixed(3),
      end_seconds: end.toFixed(3),
      style,
    });
    setMetadataTargetKey(key);
    setMetadataError("");
    setMetadataMessage("Verificando propostas salvas…");
    try {
      setMetadataMessage("Conectando ao modelo local…");
      const started = await apiFetch(API + "/transcriptions/" + transcriptionId + "/metadata", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ start_seconds: start, end_seconds: end, style }),
      });
      if (!started.ok) throw new Error(await errorMessage(started, "Não foi possível gerar metadados locais."));
      const task: Task = await started.json();
      if (task.status === "completed") {
        const cached = await apiFetch(API + "/transcriptions/" + transcriptionId + "/metadata?" + params);
        if (!cached.ok) throw new Error(await errorMessage(cached, "Não foi possível carregar os metadados em cache."));
        const cachedMetadata: ClipMetadata = await cached.json();
        setClipMetadata((current) => ({ ...current, [key]: cachedMetadata }));
        setMetadataMessage("Proposta carregada do cache local.");
        return;
      }
      setMetadataTaskId(task.id);
      let state = task;
      while (state.status !== "completed" && state.status !== "cancelled" && state.status !== "failed") {
        setMetadataMessage(state.message + " · " + Math.round(state.progress) + "%");
        await new Promise((resolve) => window.setTimeout(resolve, 1000));
        const response = await apiFetch(API + "/tasks/" + task.id);
        if (!response.ok) throw new Error(await errorMessage(response, "Não foi possível acompanhar a geração de metadados."));
        state = await response.json() as Task;
        if (activeProject) await refreshTasks(activeProject.id);
      }
      if (state.status === "failed") throw new Error(state.error_message ?? "A geração local falhou.");
      if (state.status === "cancelled") {
        setMetadataMessage("Geração cancelada; nenhuma proposta foi salva.");
        return;
      }
      const resultResponse = await apiFetch(API + "/transcriptions/" + transcriptionId + "/metadata?" + params);
      if (!resultResponse.ok) throw new Error(await errorMessage(resultResponse, "Não foi possível carregar a proposta gerada."));
      const result: ClipMetadata = await resultResponse.json();
      setClipMetadata((current) => ({ ...current, [key]: result }));
      setMetadataMessage("Propostas locais prontas para revisão.");
      if (activeProject) await refreshTasks(activeProject.id);
    } catch (error) {
      setMetadataError(error instanceof Error ? error.message : "Falha ao gerar metadados locais.");
    } finally {
      setMetadataTaskId(null);
    }
  }

  async function cancelMetadataGeneration() {
    if (!metadataTaskId) return;
    try {
      const response = await apiFetch(API + "/tasks/" + metadataTaskId + "/cancel", { method: "POST" });
      if (!response.ok) throw new Error(await errorMessage(response, "Não foi possível cancelar a tarefa."));
      setMetadataMessage("Cancelamento solicitado; a resposta local em andamento será descartada.");
    } catch (error) {
      setMetadataError(error instanceof Error ? error.message : "Não foi possível cancelar a geração.");
    }
  }

  async function cancelHighlightAnalysis() {
    if (!highlightAnalysisTaskId) return;
    try {
      const response = await apiFetch(API + "/tasks/" + highlightAnalysisTaskId + "/cancel", { method: "POST" });
      if (!response.ok) throw new Error(await errorMessage(response, "Não foi possível cancelar a análise."));
      setHighlightAnalysisMessage("Cancelamento solicitado; a tarefa para entre trechos.");
    } catch (error) {
      if (highlightAnalysisTranscriptId) {
        setHighlightAnalysisErrors((current) => ({
          ...current,
          [highlightAnalysisTranscriptId]: error instanceof Error ? error.message : "Não foi possível cancelar a análise.",
        }));
      }
    }
  }

  async function saveTranscriptSegment(transcriptId: string, segmentIndex: number) {
    const key = `${transcriptId}:${segmentIndex}`;
    const text = transcriptDrafts[key];
    if (text === undefined || !activeProject) return;
    try {
      const response = await apiFetch(`${API}/transcriptions/${transcriptId}/segments/${segmentIndex}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text }),
      });
      if (!response.ok) throw new Error(await errorMessage(response, "Não foi possível salvar o texto."));
      await refreshTranscriptions(activeProject.id);
      setLocalHighlights((current) => { const next = { ...current }; delete next[transcriptId]; return next; });
      setHighlightAnalysisErrors((current) => { const next = { ...current }; delete next[transcriptId]; return next; });
      setTranscriptDrafts((current) => {
        const next = { ...current };
        delete next[key];
        return next;
      });
    } catch (error) {
      setApiError(error instanceof Error ? error.message : "Falha ao salvar o texto.");
    }
  }

  async function moveTranscriptSegmentHistory(transcriptId: string, segmentIndex: number, direction: "undo" | "redo") {
    if (!activeProject) return;
    try {
      const response = await apiFetch(API + "/transcriptions/" + transcriptId + "/segments/" + segmentIndex + "/" + direction, { method: "POST" });
      if (!response.ok) throw new Error(await errorMessage(response, direction === "undo" ? "Não foi possível desfazer a correção." : "Não foi possível refazer a correção."));
      const key = transcriptId + ":" + segmentIndex;
      setTranscriptDrafts((current) => { const next = { ...current }; delete next[key]; return next; });
      await refreshTranscriptions(activeProject.id);
      setLocalHighlights((current) => { const next = { ...current }; delete next[transcriptId]; return next; });
    } catch (error) {
      setApiError(error instanceof Error ? error.message : "Falha ao alterar o histórico da transcrição.");
    }
  }

  async function previewEditCommand(mediaId: string) {
    const command = (editCommandTexts[mediaId] ?? "").trim();
    if (command.length < 2 || command.length > 300) {
      setApiError("Escreva um comando de 2 a 300 caracteres.");
      return;
    }
    setEditCommandLoading((current) => ({ ...current, [mediaId]: true }));
    setEditCommandProposals((current) => ({ ...current, [mediaId]: undefined }));
    try {
      const response = await apiFetch(API + "/edit-command/preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ command }),
      });
      if (!response.ok) throw new Error(await errorMessage(response, "Não foi possível interpretar o comando no modelo local."));
      const proposal: EditCommandPreview = await response.json();
      setEditCommandProposals((current) => ({ ...current, [mediaId]: proposal }));
      setApiError("");
    } catch (error) {
      setApiError(error instanceof Error ? error.message : "Falha ao interpretar o comando local.");
    } finally {
      setEditCommandLoading((current) => ({ ...current, [mediaId]: false }));
    }
  }

  function applyEditCommand(item: Media, transcript: Transcript | undefined) {
    const proposal = editCommandProposals[item.id];
    if (!proposal || proposal.action === "unsupported") return;
    if (proposal.action === "increase_caption_size") {
      if (!transcript) {
        setApiError("Aumentar legendas exige uma transcrição local. Transcreva o vídeo antes de aplicar a proposta.");
        return;
      }
      const current = captionStyles[item.id] ?? DEFAULT_CAPTION_STYLE;
      const fontSize = current.fontSize + proposal.amount;
      if (fontSize > 100) {
        setApiError("A proposta ultrapassa o limite de 100 px. Ajuste o tamanho atual ou peça um aumento menor.");
        return;
      }
      setCaptionStyles((styles) => ({ ...styles, [item.id]: { ...current, fontSize } }));
      setClipBurnCaptions((currentBurn) => ({ ...currentBurn, [item.id]: true }));
      setApiError("");
    } else if (proposal.action === "set_aspect_ratio") {
      const range = clipRanges[item.id] ?? { start: "0", end: String(Math.min(item.duration_seconds, 30)) };
      const framing = { ...(clipFraming[item.id] ?? DEFAULT_FRAMING), fitMode: proposal.fit_mode };
      setClipAspects((current) => ({ ...current, [item.id]: proposal.aspect_ratio }));
      setClipFraming((current) => ({ ...current, [item.id]: framing }));
      updateClipRange(item.id, range, proposal.aspect_ratio, framing);
      setApiError("");
    } else if (proposal.action === "enable_word_highlight") {
      const hasWordTimestamps = transcript?.segments.some((segment) => segment.words.length > 0) ?? false;
      if (!hasWordTimestamps) {
        setApiError("A proposta precisa de timestamps por palavra. Gere ou atualize a transcrição local antes de aplicar.");
        return;
      }
      setClipBurnCaptions((current) => ({ ...current, [item.id]: true }));
      setClipHighlightWords((current) => ({ ...current, [item.id]: true }));
      setApiError("");
    }
    setEditCommandProposals((current) => ({ ...current, [item.id]: undefined }));
  }

  function persistCaptionPresets(next: CaptionPreset[]) {
    try {
      window.localStorage.setItem(CAPTION_PRESETS_STORAGE_KEY, JSON.stringify(next));
      setCaptionPresets(next);
      return true;
    } catch {
      setApiError("Não foi possível salvar os estilos de legenda neste dispositivo.");
      return false;
    }
  }

  function saveCaptionPreset(item: Media) {
    const preset: CaptionPreset = {
      id: crypto.randomUUID(), name: captionPresetName,
      style: captionStyles[item.id] ?? DEFAULT_CAPTION_STYLE,
      highlightWords: clipHighlightWords[item.id] ?? false,
    };
    try {
      const next = appendCaptionPreset(captionPresets, preset);
      if (!persistCaptionPresets(next)) return;
      setSelectedCaptionPresetId(preset.id);
      setCaptionPresetName("");
      setApiError("");
    } catch (error) {
      setApiError(error instanceof Error ? error.message : "Não foi possível salvar o estilo de legenda.");
    }
  }

  function applyCaptionPreset(item: Media, transcript: Transcript | undefined) {
    const preset = captionPresets.find((value) => value.id === selectedCaptionPresetId);
    if (!preset) return;
    const hasWordTimestamps = transcript?.segments.some((segment) => segment.words.length > 0) ?? false;
    setCaptionStyles((current) => ({ ...current, [item.id]: { ...preset.style } }));
    setClipHighlightWords((current) => ({ ...current, [item.id]: preset.highlightWords && hasWordTimestamps }));
    if (transcript) setClipBurnCaptions((current) => ({ ...current, [item.id]: true }));
    setApiError(preset.highlightWords && !hasWordTimestamps
      ? "Estilo aplicado. O destaque por palavra precisa de timestamps de palavras na transcrição."
      : "");
  }

  function deleteCaptionPreset() {
    if (!selectedCaptionPresetId) return;
    const next = removeCaptionPreset(captionPresets, selectedCaptionPresetId);
    if (persistCaptionPresets(next)) setSelectedCaptionPresetId("");
  }

  async function cancelTranscription() {
    if (!transcriptionTaskId) return;
    try {
      const response = await apiFetch(`${API}/tasks/${transcriptionTaskId}/cancel`, { method: "POST" });
      if (!response.ok) throw new Error(await errorMessage(response, "Não foi possível cancelar a transcrição."));
      setTranscriptionMessage("Cancelamento solicitado…");
      if (activeProject) await refreshTasks(activeProject.id);
    } catch (error) {
      setApiError(error instanceof Error ? error.message : "Falha ao cancelar a transcrição.");
    }
  }


  async function startAudioAnalysis(item: Media) {
    if (!activeProject || audioAnalysisStarts.current.has(item.id)) return;
    audioAnalysisStarts.current.add(item.id);
    const previous = audioAnalysisTasks[item.id];
    if (previous && ["queued", "running", "cancel_requested"].includes(previous.status)) {
      audioAnalysisStarts.current.delete(item.id);
      return;
    }
    setAudioAnalysisErrors((current) => ({ ...current, [item.id]: "" }));
    try {
      const started = await apiFetch(`${API}/projects/${activeProject.id}/media/${item.id}/audio-analysis`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          threshold_dbfs: audioThresholds[item.id] ?? -42,
          min_silence_seconds: audioMinimumSilences[item.id] ?? 0.25,
        }),
      });
      if (!started.ok) throw new Error(await errorMessage(started, "Não foi possível iniciar a análise de áudio."));
      let task: Task = await started.json();
      setAudioAnalysisTasks((current) => ({ ...current, [item.id]: task }));
      while (task.status === "queued" || task.status === "running" || task.status === "cancel_requested") {
        await new Promise((resolve) => window.setTimeout(resolve, 500));
        const response = await apiFetch(`${API}/tasks/${task.id}`);
        if (!response.ok) throw new Error(await errorMessage(response, "Não foi possível consultar a análise de áudio."));
        task = await response.json();
        setAudioAnalysisTasks((current) => ({ ...current, [item.id]: task }));
        await refreshTasks(activeProject.id);
      }
      if (task.status === "completed") {
        const response = await apiFetch(`${API}/tasks/${task.id}/audio-analysis`);
        if (!response.ok) throw new Error(await errorMessage(response, "Não foi possível carregar o resultado de áudio."));
        const payload: { analysis: AudioAnalysis | null } = await response.json();
        if (!payload.analysis) throw new Error("A análise terminou sem resultado disponível.");
        setAudioAnalyses((current) => ({ ...current, [item.id]: payload.analysis! }));
      } else if (task.status === "failed") {
        throw new Error(task.error_message ?? "A análise local de áudio falhou.");
      }
    } catch (error) {
      setAudioAnalysisErrors((current) => ({ ...current, [item.id]: error instanceof Error ? error.message : "Falha na análise local de áudio." }));
    } finally {
      audioAnalysisStarts.current.delete(item.id);
    }
  }

  async function cancelAudioAnalysis(mediaId: string) {
    const task = audioAnalysisTasks[mediaId];
    if (!task || !["queued", "running"].includes(task.status)) return;
    try {
      const response = await apiFetch(`${API}/tasks/${task.id}/cancel`, { method: "POST" });
      if (!response.ok) throw new Error(await errorMessage(response, "Não foi possível cancelar a análise de áudio."));
      const updated: Task = await response.json();
      setAudioAnalysisTasks((current) => ({ ...current, [mediaId]: updated }));
    } catch (error) {
      setAudioAnalysisErrors((current) => ({ ...current, [mediaId]: error instanceof Error ? error.message : "Falha ao cancelar a análise de áudio." }));
    }
  }

  async function startVisualAnalysis(item: Media) {
    if (!activeProject || visualAnalysisStarts.current.has(item.id)) return;
    visualAnalysisStarts.current.add(item.id);
    const projectId = activeProject.id;
    const previous = visualAnalysisTasks[item.id];
    if (previous && ["queued", "running", "cancel_requested"].includes(previous.status)) {
      visualAnalysisStarts.current.delete(item.id);
      return;
    }
    setVisualAnalysisErrors((current) => ({ ...current, [item.id]: "" }));
    try {
      const started = await apiFetch(`${API}/projects/${projectId}/media/${item.id}/visual-analysis`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          sensitivity: visualSensitivities[item.id] ?? 0.6,
          minimum_event_gap_seconds: visualMinimumGaps[item.id] ?? 1,
        }),
      });
      if (!started.ok) throw new Error(await errorMessage(started, "Não foi possível iniciar a análise visual."));
      let task: Task = await started.json();
      if (activeProjectIdRef.current === projectId) setVisualAnalysisTasks((current) => ({ ...current, [item.id]: task }));
      while (["queued", "running", "cancel_requested"].includes(task.status)) {
        await new Promise((resolve) => window.setTimeout(resolve, 500));
        const response = await apiFetch(`${API}/tasks/${task.id}`);
        if (!response.ok) throw new Error(await errorMessage(response, "Não foi possível consultar a análise visual."));
        task = await response.json();
        if (activeProjectIdRef.current === projectId) {
          setVisualAnalysisTasks((current) => ({ ...current, [item.id]: task }));
          await refreshTasks(projectId);
        }
      }
      if (task.status === "completed") {
        const response = await apiFetch(`${API}/tasks/${task.id}/visual-analysis`);
        if (!response.ok) throw new Error(await errorMessage(response, "Não foi possível carregar o resultado visual."));
        const payload: { analysis: VisualAnalysis | null } = await response.json();
        if (!payload.analysis) throw new Error("A análise visual terminou sem resultado disponível.");
        if (activeProjectIdRef.current === projectId) setVisualAnalyses((current) => ({ ...current, [item.id]: payload.analysis! }));
      } else if (task.status === "failed") {
        throw new Error(task.error_message ?? "A análise visual local falhou.");
      }
    } catch (error) {
      if (activeProjectIdRef.current === projectId) setVisualAnalysisErrors((current) => ({ ...current, [item.id]: error instanceof Error ? error.message : "Falha na análise visual local." }));
    } finally {
      visualAnalysisStarts.current.delete(item.id);
    }
  }

  async function cancelVisualAnalysis(mediaId: string) {
    const task = visualAnalysisTasks[mediaId];
    if (!task || !["queued", "running"].includes(task.status)) return;
    try {
      const response = await apiFetch(`${API}/tasks/${task.id}/cancel`, { method: "POST" });
      if (!response.ok) throw new Error(await errorMessage(response, "Não foi possível cancelar a análise visual."));
      const updated: Task = await response.json();
      setVisualAnalysisTasks((current) => ({ ...current, [mediaId]: updated }));
    } catch (error) {
      setVisualAnalysisErrors((current) => ({ ...current, [mediaId]: error instanceof Error ? error.message : "Falha ao cancelar a análise visual." }));
    }
  }

  async function startTranscription(item: Media) {
    if (!activeProject || transcribingId) return;
    setTranscribingId(item.id);
    setTranscriptionProgress(0);
    setTranscriptionMessage("Iniciando transcrição local…");
    setApiError("");
    try {
      const started = await apiFetch(`${API}/projects/${activeProject.id}/media/${item.id}/transcriptions`, {
        method: "POST",
      });
      if (!started.ok) throw new Error(await errorMessage(started, "Não foi possível iniciar a transcrição."));
      const task: { id: string } = await started.json();
      setTranscriptionTaskId(task.id);
      await refreshTasks(activeProject.id);
      while (true) {
        await new Promise((resolve) => window.setTimeout(resolve, 1000));
        const response = await apiFetch(`${API}/tasks/${task.id}`);
        if (!response.ok) throw new Error(await errorMessage(response, "Não foi possível consultar a transcrição."));
        const state: { status: string; progress: number; message: string; error_message: string | null; result_id: string | null } = await response.json();
        setTranscriptionProgress(state.progress);
        setTranscriptionMessage(state.message);
        await refreshTasks(activeProject.id);
        if (state.status === "completed") {
          await refreshTranscriptions(activeProject.id);
          break;
        }
        if (state.status === "cancelled") break;
        if (state.status === "failed") throw new Error(state.error_message ?? "A transcrição local falhou.");
      }
    } catch (error) {
      setApiError(error instanceof Error ? error.message : "Falha na transcrição local.");
    } finally {
      setTranscribingId(null);
      setTranscriptionTaskId(null);
      setTranscriptionMessage("");
    }
  }

  const connectionLabel = {
    checking: "Verificando API…",
    online: "API conectada",
    offline: "API desconectada",
  }[connection];

  return (
    <div className="app-shell">
      <aside className="sidebar" aria-label="Navegação principal">
        <a className="brand" href="#overview" aria-label="AI Video Studio, início">
          <span className="brand-mark" aria-hidden="true">AV</span>
          <span>AI Video Studio</span>
        </a>
        <nav>
          <a className="nav-link active" href="#overview" aria-current="page">Visão geral</a>
          <a className="nav-link" href="#library">Biblioteca</a>
          <a className="nav-link" href="#search">Busca</a>
          <a className="nav-link" href="#diagnostics">Diagnóstico</a>
        </nav>
      </aside>

      <main className="main-content" id="overview">
        <header className="topbar">
          <div>
            <p className="eyebrow">ESTÚDIO LOCAL</p>
            <h1>Seus projetos</h1>
          </div>
          <span className={`connection ${connection}`} role="status">
            <span className="status-dot" aria-hidden="true" />
            {connectionLabel}
          </span>
        </header>

        {apiError && <div className="notice" role="alert">{apiError}</div>}

        <section className="create-panel" aria-labelledby="create-title">
          <div>
            <p className="eyebrow">COMECE POR AQUI</p>
            <h2 id="create-title">Crie um espaço para seu próximo corte</h2>
            <p>Projetos e arquivos ficam neste dispositivo. A mídia é analisada localmente por FFmpeg.</p>
          </div>
          <form className="create-form" onSubmit={createProject}>
            <label htmlFor="project-name">Nome do projeto</label>
            <div className="form-row">
              <input
                id="project-name"
                value={name}
                onChange={(event) => setName(event.target.value)}
                maxLength={120}
                placeholder="Ex.: Episódio de estreia"
                required
              />
              <button className="button primary" type="submit" disabled={busy || !name.trim()}>
                {busy ? "Criando…" : "Novo projeto"}
              </button>
            </div>
          </form>
        </section>

        <section className="diagnostics-panel" id="search" aria-labelledby="search-title">
          <div className="section-heading">
            <div>
              <p className="eyebrow">TRANSCRIÇÕES SALVAS</p>
              <h2 id="search-title">Busca local por frase</h2>
            </div>
          </div>
          <form className="search-form" onSubmit={searchTranscripts}>
            <label htmlFor="search-mode">Modo de busca</label>
            <select id="search-mode" value={searchMode} disabled={searchLoading} onChange={(event) => {
              setSearchMode(event.target.value as "literal" | "semantic");
              setSearchResults([]);
              setSearchCompleted(false);
              setSearchError("");
            }}>
              <option value="literal">Literal (rápida, sem modelo)</option>
              <option value="semantic">Semântica (Ollama local)</option>
            </select>
            <label htmlFor="transcript-search">Frase ou assunto (mínimo 2 caracteres)</label>
            <div className="form-row">
              <input id="transcript-search" value={searchQuery} disabled={searchLoading} onChange={(event) => { setSearchQuery(event.target.value); setSearchResults([]); setSearchCompleted(false); setSearchError(""); }} maxLength={120} placeholder="Ex.: conversa sobre viagem" />
              <button className="button primary" type="submit" disabled={searchLoading || searchQuery.trim().length < 2}>{searchLoading ? (searchMode === "semantic" ? "Indexando e pesquisando…" : "Pesquisando…") : "Pesquisar"}</button>
              {semanticJobId && <button className="button quiet" type="button" onClick={() => void cancelSemanticSearch()}>Cancelar</button>}
            </div>
          </form>
          {searchError && <p className="diagnostics-error" role="alert">{searchError}</p>}
          {searchLoading && searchMode === "semantic" && <p className="muted search-summary" role="status">Busca semântica local · {Math.round(searchProgress)}%</p>}
          {searchCompleted && !searchLoading && !searchError && <p className="muted search-summary">{searchResults.length ? (searchMode === "semantic" ? `${searchResults.length} resultado(s), ordenados por similaridade.` : `${searchResults.length} correspondência(s) literal(is).`) : (searchMode === "semantic" ? "Nenhuma transcrição disponível para pesquisar." : "Nenhuma correspondência literal nas transcrições já salvas.")}</p>}
          {searchCompleted && searchResults.length > 0 && <ul className="search-results">{searchResults.map((result, index) => <li key={`${result.transcription_id}-${index}`}><div><strong>{result.project_name} · {result.media_name}</strong><p>{result.text}</p>{searchMode === "semantic" && result.similarity !== undefined && <p>Similaridade cosseno: {result.similarity.toFixed(2)}</p>}<button className="button quiet" type="button" onClick={() => openSearchResult(result)}>Abrir trecho no editor</button></div><time>{formatDuration(result.start_seconds)}–{formatDuration(result.end_seconds)}</time></li>)}</ul>}
          <p className="muted">{searchMode === "semantic" ? "Busca semântica opcional: o Ollama local cria embeddings do texto já transcrito, guarda-os no SQLite local por conteúdo e digest do modelo e reutiliza o cache. Não envia vídeos ou transcrições para serviços externos." : "Busca literal local sobre transcrições já salvas. Não envia vídeos ou texto para serviços externos."}</p>
        </section>

        <section className="diagnostics-panel" id="diagnostics" aria-labelledby="diagnostics-title">
          <div className="section-heading">
            <div>
              <p className="eyebrow">RECURSOS DESTE DISPOSITIVO</p>
              <h2 id="diagnostics-title">Diagnóstico do sistema</h2>
            </div>
            <button className="button quiet" type="button" onClick={() => void refreshHardware()} disabled={hardwareLoading}>
              {hardwareLoading ? "Consultando…" : hardware ? "Atualizar diagnóstico" : "Consultar recursos"}
            </button>
          </div>
          {hardwareError && <p className="diagnostics-error" role="alert">{hardwareError}</p>}
          {!hardware && !hardwareError && <p className="muted">A consulta é local e só ocorre quando você solicita. Não executa benchmark nem envia dados.</p>}
          {hardware && <>
            <dl className="diagnostics-grid">
              <div><dt>Sistema</dt><dd>{hardware.operating_system} · {hardware.architecture}</dd></div>
              <div><dt>Processador</dt><dd>{hardware.processor} · {hardware.logical_cpu_count} núcleos lógicos</dd></div>
              <div><dt>Memória disponível</dt><dd>{formatBytes(hardware.memory_available_bytes)} de {formatBytes(hardware.memory_total_bytes)}</dd></div>
              <div><dt>Espaço livre no disco de dados</dt><dd>{hardware.data_disk_free_bytes === null ? "Indisponível" : formatBytes(hardware.data_disk_free_bytes)}</dd></div>
              <div><dt>GPU NVIDIA</dt><dd>{hardware.nvidia_gpu_detected ? hardware.gpus.map((gpu) => `${gpu.name}${gpu.memory_total_bytes ? ` (${formatBytes(gpu.memory_total_bytes)})` : ""}`).join(", ") : "Não detectada pelo nvidia-smi"}</dd></div>
              <div><dt>CUDA</dt><dd>{hardware.cuda_runtime_available === null ? "Backend CUDA não verificado; o runtime atual da transcrição usa CPU." : hardware.cuda_runtime_available ? "Disponível" : "Não disponível"}</dd></div>
              <div><dt>Tarefas de IA simultâneas</dt><dd>{hardware.ai_task_concurrency_limit}</dd></div>
            </dl>
            <p className="muted">Leitura informativa, sem benchmark. Nenhum uso de GPU é iniciado pela consulta.</p>
          </>}
        </section>

        <section className="project-section" id="library" aria-labelledby="project-list-title">
          <div className="section-heading">
            <div>
              <p className="eyebrow">BIBLIOTECA LOCAL</p>
              <h2 id="project-list-title">Projetos recentes</h2>
            </div>
            <label><input type="checkbox" checked={showArchivedProjects} onChange={(event) => setShowArchivedProjects(event.target.checked)} /> Mostrar arquivados</label>
<label>
              Coleção
              <select value={selectedCollectionId} onChange={(event) => setSelectedCollectionId(event.target.value)}>
                <option value="">Todos os projetos</option>
                {collections.map((collection) => <option key={collection.id} value={collection.id}>{collection.name}</option>)}
              </select>
            </label>
            <button className="button quiet" type="button" onClick={() => void createCollection()}>Nova coleção</button>
            <button className="button quiet" type="button" disabled={!selectedCollectionId} onClick={() => void renameSelectedCollection()}>Renomear coleção</button>
            <button className="button quiet" type="button" disabled={!selectedCollectionId} onClick={() => void deleteSelectedCollection()}>Excluir coleção</button>
            <button className="button quiet" type="button" onClick={() => void refresh()}>Atualizar</button>
          </div>

          <form className="restore-form" onSubmit={(event) => void restoreProjectBackup(event)}>
            <label htmlFor="project-backup-file">Restaurar backup ZIP como um novo projeto</label>
            <div className="form-row">
              <input id="project-backup-file" type="file" accept=".zip,application/zip"
                onChange={(event) => setRestoreFile(event.target.files?.[0] ?? null)} />
              <button className="button quiet" type="submit" disabled={!restoreFile || restoringBackup}>
                {restoringBackup ? "Validando e restaurando…" : "Restaurar backup"}
              </button>
            </div>
            {restoreMessage && <p role="status">{restoreMessage}</p>}
          </form>
          {connection === "checking" && projects.length === 0 ? (
            <div className="empty-state" role="status"><p>Carregando projetos locais…</p></div>
          ) : projects.filter((project) => (showArchivedProjects || !project.is_archived) && (!selectedCollectionId || collections.some((collection) => collection.id === selectedCollectionId && collection.project_ids.includes(project.id)))).length === 0 ? (
            <div className="empty-state">
              <div className="empty-icon" aria-hidden="true">＋</div>
              <h3>{projects.length > 0 ? "Nenhum projeto ativo na biblioteca" : "Nenhum projeto por enquanto"}</h3>
              <p>{projects.length > 0 ? "Ative Mostrar arquivados para restaurar um projeto à biblioteca." : "Crie um projeto acima. A biblioteca mostra somente os dados salvos neste dispositivo."}</p>
            </div>
          ) : (
            <ul className="project-list">
              {projects.filter((project) => (showArchivedProjects || !project.is_archived) && (!selectedCollectionId || collections.some((collection) => collection.id === selectedCollectionId && collection.project_ids.includes(project.id)))).map((project) => (
                <li className={`project-card ${activeProject?.id === project.id ? "selected" : ""}`} key={project.id}>
                  <div className="project-icon" aria-hidden="true">▶</div>
                  <div className="project-meta">
                    <h3>{project.name}</h3>
                    <p>Projeto local · atualizado {new Date(project.updated_at).toLocaleString()}{project.is_archived ? " · Arquivado" : ""}</p>
                    {project.tags.length > 0 && <p className="project-tags">{project.tags.map((tag) => <span key={tag}>{tag}</span>)}</p>}
                    {collections.some((collection) => collection.project_ids.includes(project.id)) && <div className="project-tags">{collections.filter((collection) => collection.project_ids.includes(project.id)).map((collection) => <span key={collection.id}>{collection.name} <button type="button" className="button quiet" aria-label={`Remover ${project.name} da coleção ${collection.name}`} onClick={() => void removeProjectFromCollection(project.id, collection.id)}>×</button></span>)}</div>}
                  </div>
                  <div className="project-actions">
                    <button className="button quiet" type="button" onClick={() => void updateProjectOrganization(project, { is_favorite: !project.is_favorite })} aria-label={project.is_favorite ? "Remover dos favoritos" : "Adicionar aos favoritos"}>{project.is_favorite ? "★ Favorito" : "☆ Favoritar"}</button>
                    <button className="button quiet" type="button" onClick={() => editProjectTags(project)}>Tags</button>
                    <select aria-label={`Adicionar ${project.name} a uma coleção`} value="" onChange={(event) => void addProjectToCollection(project.id, event.target.value)}><option value="">Adicionar à coleção…</option>{collections.map((collection) => <option key={collection.id} value={collection.id} disabled={collection.project_ids.includes(project.id)}>{collection.name}</option>)}</select>
                    <button className="button quiet" type="button" onClick={() => void updateProjectOrganization(project, { is_archived: !project.is_archived })}>{project.is_archived ? "Desarquivar" : "Arquivar"}</button>
                    <button className="button quiet" type="button" onClick={() => void openProject(project)}>Abrir</button>
                    <a className="button quiet" href={`${API}/projects/${project.id}/backup`}>Backup ZIP</a>
                    <button className="button quiet" type="button" onClick={() => void renameProject(project)}>Renomear</button>
                    <button className="button danger-quiet" type="button" onClick={() => void deleteProject(project)}>Excluir</button>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>

        {activeProject && (
          <section className="media-panel" aria-labelledby="media-title">
            <div className="section-heading">
              <div>
                <p className="eyebrow">PROJETO</p>
                <h2 id="media-title">{activeProject.name}</h2>
              </div>
              <button className="button quiet" type="button" onClick={() => setActiveProject(null)}>Fechar</button>
            </div>

            <form className="import-form" onSubmit={importVideo}>
              <label htmlFor="video-file">Importar arquivo de vídeo</label>
              <div className="form-row">
                <input
                  key={selectedFile?.name ?? "no-file"}
                  id="video-file"
                  type="file"
                  accept=".mp4,.mkv,.mov,.webm,.m4v,.avi,video/*"
                  onChange={(event) => setSelectedFile(event.target.files?.[0] ?? null)}
                />
                <button className="button primary" type="submit" disabled={!selectedFile || importing}>
                  {importing ? "Verificando e importando…" : "Importar vídeo"}
                </button>
              </div>
              <p>MP4, MKV, MOV, WebM, M4V ou AVI · até 5 GiB · requer FFmpeg com ffprobe instalado.</p>
              <p>Transcrição opcional: instale o extra faster-whisper e configure um modelo local; o app não baixa modelos nem envia mídia.</p>
            </form>

            {batchRanges.length > 0 && <section className="clip-results batch-panel" aria-labelledby="batch-title">
            <div className="section-heading">
              <div><h3 id="batch-title">Fila de exportação</h3><p className="muted">{batchBusy ? `Exportando ${batchProgress} de ${batchTotal}…` : `${batchRanges.length} intervalo(s) na fila · combine de 2 a 30 intervalos do mesmo vídeo/formato, até 5 minutos.`}</p></div>
              <div className="batch-actions">
                <button className="button primary" type="button" onClick={() => void exportClipBatch()} disabled={batchBusy}>{batchBusy ? "Lote em andamento…" : "Exportar cada corte"}</button>
                <button className="button quiet" type="button" onClick={() => void exportMontageBatch()} disabled={batchBusy || batchRanges.length < 2 || batchRanges.length > 30 || batchRanges.reduce((sum, entry) => sum + entry.end - entry.start, 0) > 300 || new Set(batchRanges.map((entry) => entry.mediaId)).size !== 1 || batchRanges.some((entry) => entry.aspectRatio !== batchRanges[0].aspectRatio || entry.framing.fitMode !== batchRanges[0].framing.fitMode || entry.framing.focalX !== batchRanges[0].framing.focalX || entry.framing.focalY !== batchRanges[0].framing.focalY)}>Combinar em um MP4</button>
                <button className="button quiet" type="button" onClick={() => setBatchRanges([])} disabled={batchBusy}>Limpar fila</button>
              </div>
            </div>
            <ol className="batch-list">{batchRanges.map((queued, index) => {
              const source = media.find((entry) => entry.id === queued.mediaId);
              return <li key={queued.key}>
                <span>{index + 1}. {source?.original_name ?? "Mídia"} · {formatDuration(queued.start)}–{formatDuration(queued.end)}</span>
                <div>
                  <button className="button quiet" type="button" onClick={() => setBatchRanges((current) => {
                    if (index < 1) return current;
                    const next = [...current];
                    [next[index - 1], next[index]] = [next[index], next[index - 1]];
                    return next;
                  })} disabled={batchBusy || index === 0} aria-label={`Mover intervalo ${index + 1} para cima`}>↑</button>
                  <button className="button quiet" type="button" onClick={() => setBatchRanges((current) => {
                    if (index >= current.length - 1) return current;
                    const next = [...current];
                    [next[index], next[index + 1]] = [next[index + 1], next[index]];
                    return next;
                  })} disabled={batchBusy || index === batchRanges.length - 1} aria-label={`Mover intervalo ${index + 1} para baixo`}>↓</button>
                  <button className="button quiet" type="button" onClick={() => setBatchRanges((current) => current.filter((entry) => entry.key !== queued.key))} disabled={batchBusy} aria-label={`Remover intervalo ${index + 1}`}>Remover</button>
                </div>
              </li>;
            })}</ol>
          </section>}

          <div className="media-list" aria-live="polite">
              {media.length === 0 ? (
                <div className="empty-state compact"><p>Nenhum vídeo importado neste projeto.</p></div>
              ) : (
                <ul className="project-list">
                  {media.map((item) => {
                    const range = clipRanges[item.id] ?? {
                      start: "0",
                      end: String(Math.min(item.duration_seconds, 30)),
                    };
                    const transcriptForMedia = transcripts.find((transcript) => transcript.media_id === item.id);
                    const metadataKeyForRange = transcriptForMedia
                      ? clipMetadataKey(transcriptForMedia.id, Number(range.start), Number(range.end), metadataStyle)
                      : "";
                    return (
                      <li className="media-card" key={item.id}>
                        <div className="project-icon" aria-hidden="true">▶</div>
                        <div className="media-content">
                          <div className="project-meta">
                            <h3>{item.original_name}</h3>
                            <p>{item.width} × {item.height} · {formatDuration(item.duration_seconds)} · {item.video_codec}{item.audio_codec ? ` / ${item.audio_codec}` : ""} · {formatBytes(item.size_bytes)}</p>
                          </div>
                          <div
                            className="preview-frame"
                            data-aspect={clipAspects[item.id] ?? "original"}
                            style={{
                              aspectRatio: (clipAspects[item.id] ?? "original") === "9:16" ? "9 / 16"
                                : (clipAspects[item.id] ?? "original") === "16:9" ? "16 / 9"
                                : (clipAspects[item.id] ?? "original") === "1:1" ? "1 / 1" : undefined,
                            }}
                          >
                            <video
                              ref={(player) => {
                                videoPlayers.current[item.id] = player;
                                if (player) player.playbackRate = clipPlaybackSpeed[item.id] ?? 1;
                              }}
                              className="preview-player"
                              style={(clipAspects[item.id] ?? "original") === "original" ? undefined : {
                                objectFit: (clipFraming[item.id] ?? DEFAULT_FRAMING).fitMode === "fill" ? "cover" : "contain",
                                objectPosition: `${(clipFraming[item.id] ?? DEFAULT_FRAMING).focalX * 100}% ${(clipFraming[item.id] ?? DEFAULT_FRAMING).focalY * 100}%`,
                              }}
                              controls
                              preload="metadata"
                              crossOrigin="use-credentials"
                              src={`${API}/media/${item.id}/file`}
                              aria-label={`Prévia de ${item.original_name}`} />
                          </div>
                          {(() => {
                            const saved = visualAnalyses[item.id];
                            const sensitivity = visualSensitivities[item.id] ?? 0.6;
                            const minimumGap = visualMinimumGaps[item.id] ?? 1;
                            const current = Boolean(saved && saved.sensitivity === sensitivity && saved.minimum_event_gap_seconds === minimumGap);
                            const task = visualAnalysisTasks[item.id];
                            const active = Boolean(task && ["queued", "running", "cancel_requested"].includes(task.status));
                            const audio = audioAnalyses[item.id];
                            return (
                              <section className="local-ai-panel visual-analysis-panel" aria-label="Análise visual local de mudanças de cena">
                                <h3>Mudanças de cena</h3>
                                <p>Detecta limites visuais no primeiro stream de vídeo. Uma mudança de cena não indica que o trecho seja interessante. O processamento é local e não altera a fonte.</p>
                                <div className="transcription-action">
                                  <label>
                                    Sensibilidade ({sensitivity.toFixed(2)})
                                    <input aria-label="Sensibilidade da análise visual" type="range" min="0.1" max="0.9" step="0.05" value={sensitivity}
                                      onChange={(event) => setVisualSensitivities((values) => ({ ...values, [item.id]: Number(event.target.value) }))} />
                                  </label>
                                  <label>
                                    Intervalo mínimo entre eventos (s)
                                    <input type="number" min="0.1" max="30" step="0.1" value={minimumGap}
                                      onChange={(event) => setVisualMinimumGaps((values) => ({ ...values, [item.id]: Number(event.target.value) }))} />
                                  </label>
                                  <button className="button quiet" type="button" onClick={() => void startVisualAnalysis(item)} disabled={active}>
                                    {saved && current ? "Atualizar análise visual" : "Analisar mudanças de cena"}
                                  </button>
                                  {active && <button className="button quiet" type="button" onClick={() => void cancelVisualAnalysis(item.id)} disabled={task?.status === "cancel_requested"}>Cancelar análise</button>}
                                </div>
                                {task && <p role="status">{task.message}{task.status === "running" ? " FFmpeg está analisando localmente." : ""}</p>}
                                {visualAnalysisErrors[item.id] && <p role="alert">{visualAnalysisErrors[item.id]}</p>}
                                {current && saved && (
                                  <>
                                    <p>{saved.events.length} mudança(s) detectada(s){saved.cached ? " · resultado do cache local" : ""}. {audio ? `${audio.silence_intervals.length} silêncio(s) medido(s) disponíveis para comparar.` : "A análise de áudio ainda não está disponível para comparação."}{transcriptForMedia ? ` A transcrição tem ${transcriptForMedia.segments.length} segmentos.` : " Ainda não há transcrição para comparar."}</p>
                                    {saved.events.length === 0 ? <p>Nenhuma mudança de cena passou pelo limiar configurado.</p> : (
                                      <details>
                                        <summary>Revisar primeiros {Math.min(30, saved.events.length)} eventos ({saved.events.length} no total)</summary>
                                        <ol className="transcript-segments">
                                          {saved.events.slice(0, 30).map((scene, index) => {
                                            const playerSeconds = toPlayerPresentationSeconds(scene.timestamp_seconds, saved.timeline_alignment);
                                            return (
                                              <li key={`${scene.timestamp_seconds}-${index}`}>
                                                <time>{playerSeconds === null ? `Tempo local ${formatDuration(scene.timestamp_seconds)}` : formatDuration(playerSeconds)}</time>
                                                <small>Intensidade visual {(scene.intensity * 100).toFixed(0)}%</small>
                                                <button className="button quiet" type="button" disabled={playerSeconds === null} title={playerSeconds === null ? "Offset para a linha do tempo do player desconhecido." : undefined} onClick={() => {
                                                  const player = videoPlayers.current[item.id];
                                                  if (player && playerSeconds !== null) { player.currentTime = playerSeconds; player.focus(); }
                                                }}>Ir para a mudança</button>
                                              </li>
                                            );
                                          })}
                                        </ol>
                                      </details>
                                    )}
                                    <ul>{saved.limitations.map((limitation) => <li key={limitation}>{limitation}</li>)}</ul>
                                  </>
                                )}
                              </section>
                            );
                          })()}
                          {transcripts.find((transcript) => transcript.media_id === item.id) && (
                            <details className="transcript-details">
                              <summary>
                                Transcrição · {transcripts.find((transcript) => transcript.media_id === item.id)?.language ?? "idioma não detectado"} · {transcripts.find((transcript) => transcript.media_id === item.id)?.segments.length ?? 0} segmentos
                              </summary>
                              {(() => {
                                const transcript = transcripts.find((entry) => entry.media_id === item.id);
                                if (!transcript) return null;
                                return (
                                  <>
                                    <div className="subtitle-actions">
                                      <a className="button quiet" href={`${API}/transcriptions/${transcript.id}/subtitles?format=srt`}>Baixar SRT</a>
                                      <a className="button quiet" href={`${API}/transcriptions/${transcript.id}/subtitles?format=vtt`}>Baixar VTT</a>
                                    </div>

                                    {(() => {
                                      const savedAudioAnalysis = audioAnalyses[item.id];
                                      const selectedAudioThreshold = audioThresholds[item.id] ?? -42;
                                      const selectedMinimumSilence = audioMinimumSilences[item.id] ?? 0.25;
                                      const audioAnalysisCurrent = Boolean(savedAudioAnalysis
                                        && savedAudioAnalysis.threshold_dbfs === selectedAudioThreshold
                                        && savedAudioAnalysis.minimum_silence_seconds === selectedMinimumSilence);
                                      const speechCuts = suggestSpeechCuts(
                                        transcript.segments,
                                        item.duration_seconds,
                                        speechPauseThreshold,
                                        speechCutPadding,
                                        audioAnalysisCurrent ? savedAudioAnalysis!.silence_intervals : null,
                                      );
                                      const audioTask = audioAnalysisTasks[item.id];
                                      const audioTaskActive = Boolean(audioTask && ["queued", "running", "cancel_requested"].includes(audioTask.status));
                                      const tooManyCuts = speechCuts.length > 30;
                                      return (
                                        <section className="local-ai-panel" aria-label="Sugestões de corte por pausas na fala">
                                          <h3>Reduzir pausas longas da fala</h3>
                                          <p>{audioAnalysisCurrent
                                            ? "As sugestões só separam grupos quando há silêncio acústico medido entre os timestamps da fala; compare os intervalos antes de montar."
                                            : "Sem uma análise de áudio atual, a referência usa apenas os timestamps da transcrição. A análise local mede RMS, pico e silêncios sem enviar o arquivo para fora do computador."}</p>
                                          <div className="transcription-action">
                                            <label>
                                              Limiar de silêncio (dBFS)
                                              <input type="number" min="-80" max="-10" step="1" value={selectedAudioThreshold}
                                                onChange={(event) => setAudioThresholds((current) => ({ ...current, [item.id]: Number(event.target.value) }))} />
                                            </label>
                                            <label>
                                              Silêncio mínimo (s)
                                              <input type="number" min="0.1" max="30" step="0.05" value={selectedMinimumSilence}
                                                onChange={(event) => setAudioMinimumSilences((current) => ({ ...current, [item.id]: Number(event.target.value) }))} />
                                            </label>
                                            <button className="button quiet" type="button" onClick={() => void startAudioAnalysis(item)} disabled={audioTaskActive}>
                                              {savedAudioAnalysis && audioAnalysisCurrent ? "Atualizar análise do áudio" : "Medir energia e silêncios"}
                                            </button>
                                            {audioTaskActive && <button className="button quiet" type="button" onClick={() => void cancelAudioAnalysis(item.id)} disabled={audioTask?.status === "cancel_requested"}>Cancelar análise</button>}
                                          
                                          {audioTask && <p role="status">{audioTask.message}{audioTask.status === "running" ? " A análise ocorre localmente." : ""}</p>}
                                          {audioAnalysisErrors[item.id] && <p role="alert">{audioAnalysisErrors[item.id]}</p>}
                                          {savedAudioAnalysis && <p>Último resultado{savedAudioAnalysis.cached ? " (cache local)" : ""}: {savedAudioAnalysis.silence_intervals.length} silêncios; RMS geral {savedAudioAnalysis.rms_dbfs === null ? "indisponível" : `${savedAudioAnalysis.rms_dbfs.toFixed(1)} dBFS`}; pico {savedAudioAnalysis.peak_dbfs === null ? "indisponível" : `${savedAudioAnalysis.peak_dbfs.toFixed(1)} dBFS`}</p>}
                                            <label>
                                              Separar quando a pausa passar de (s)
                                              <input type="number" min="0.3" max="30" step="0.1" value={speechPauseThreshold}
                                                onChange={(event) => setSpeechPauseThreshold(Number(event.target.value))} />
                                            </label>
                                            <label>
                                              Margem de contexto (s)
                                              <input type="number" min="0" max="2" step="0.05" value={speechCutPadding}
                                                onChange={(event) => setSpeechCutPadding(Number(event.target.value))} />
                                            </label>
                                          </div>
                                          {audioAnalysisCurrent && savedAudioAnalysis!.silence_intervals.length > 0 && (
                                            <details>
                                              <summary>Revisar os primeiros {Math.min(20, savedAudioAnalysis!.silence_intervals.length)} silêncios medidos ({savedAudioAnalysis!.silence_intervals.length} no total)</summary>
                                              <ol className="transcript-segments">
                                                {savedAudioAnalysis!.silence_intervals.slice(0, 20).map((silence, index) => (
                                                  <li key={index}><time>{formatDuration(silence.start_seconds)}–{formatDuration(silence.end_seconds)}</time><small>{silence.duration_seconds.toFixed(2)} s abaixo de {savedAudioAnalysis!.threshold_dbfs} dBFS</small></li>
                                                ))}
                                              </ol>
                                            </details>
                                          )}
                                          {speechCuts.length === 0 ? (
                                            <p>Nenhum segmento de fala válido foi encontrado.</p>
                                          ) : tooManyCuts ? (
                                            <p role="alert">Foram sugeridos {speechCuts.length} intervalos. A montagem aceita até 30; aumente o limiar de pausa para agrupar mais fala.</p>
                                          ) : (
                                            <>
                                              <ol className="transcript-segments">
                                                {speechCuts.map((cut, index) => (
                                                  <li key={index}>
                                                    <time>{formatDuration(cut.start)}–{formatDuration(cut.end)}</time>
                                                    <div className="transcript-segment-content">
                                                      <p>{cut.text}</p>
                                                      <small>{cut.segmentCount} segmentos de transcrição{audioAnalysisCurrent ? cut.verifiedPauseCount > 0 ? `; ${cut.verifiedPauseCount} pausa(s) confirmada(s) pelo áudio` : "; agrupamento baseado no áudio" : "; agrupamento baseado nos timestamps"}</small>
                                                      <button className="button quiet" type="button"
                                                        onClick={() => selectClipRange(item.id, cut.start, cut.end)}>
                                                        Conferir intervalo
                                                      </button>
                                                    </div>
                                                  </li>
                                                ))}
                                              </ol>
                                              {speechCuts.length === 1 ? (
                                                <button className="button quiet" type="button"
                                                  onClick={() => selectClipRange(item.id, speechCuts[0].start, speechCuts[0].end)}>
                                                  Usar este intervalo no editor
                                                </button>
                                              ) : (
                                                <button className="button quiet" type="button"
                                                  disabled={batchRanges.length + speechCuts.length > 30}
                                                  onClick={() => {
                                                    if (batchRanges.length + speechCuts.length > 30) {
                                                      setApiError("A fila de montagem aceita até 30 intervalos.");
                                                      return;
                                                    }
                                                    speechCuts.forEach((cut) => addClipRangeToBatch(item, { start: cut.start, end: cut.end }));
                                                  }}>
                                                  Adicionar {speechCuts.length} partes revisadas à montagem
                                                </button>
                                              )}
                                            </>
                                          )}
                                        </section>
                                      );
                                    })()}

                                    <section className="local-ai-panel" aria-label="Análise contextual com modelo local">
                                      <h3>Análise contextual local</h3>
                                      <p>Opcional: usa um modelo já instalado no Ollama local. As sugestões são estimativas editoriais; confira o vídeo e o contexto antes de cortar.</p>
                                      <div className="transcription-action">
                                        <button
                                          className="button quiet"
                                          type="button"
                                          disabled={highlightAnalysisTaskId !== null}
                                          onClick={() => void analyzeTranscriptHighlights(transcript.id)}
                                        >
                                          {highlightAnalysisTranscriptId === transcript.id
                                            ? highlightAnalysisMessage || "Analisando…"
                                            : "Carregar resultado ou analisar localmente"}
                                        </button>
                                        {highlightAnalysisTranscriptId === transcript.id && highlightAnalysisTaskId && (
                                          <button className="button quiet" type="button" onClick={() => void cancelHighlightAnalysis()}>
                                            Cancelar análise
                                          </button>
                                        )}
                                      </div>
                                      {highlightAnalysisTranscriptId === transcript.id && <p role="status">{highlightAnalysisMessage}</p>}
                                      {highlightAnalysisErrors[transcript.id] && <p role="alert">{highlightAnalysisErrors[transcript.id]}</p>}
                                      {localHighlights[transcript.id] && (
                                        <div>
                                          <p>Modelo local: {localHighlights[transcript.id].model_name}{localHighlights[transcript.id].cached ? " · resultado em cache" : ""}. A pontuação não prevê visualizações.</p>
                                          {!isPlayerPresentationTimestampBasis(localHighlights[transcript.id].timestamp_basis) && (
                                            <p role="status">Offset da transcrição desconhecido: os tempos estão no relógio local e não podem ser enviados ao player ou à montagem.</p>
                                          )}
                                          {localHighlights[transcript.id].highlights.length === 0 ? (
                                            <p>O modelo não encontrou sugestões neste material.</p>
                                          ) : (
                                            <ol className="transcript-segments">
                                              {localHighlights[transcript.id].highlights.map((suggestion, index) => (
                                                <li key={suggestion.start_index + ":" + suggestion.end_index + ":" + index}>
                                                  <time>{formatDuration(suggestion.start_seconds)}</time>
                                                  <div className="transcript-segment-content">
                                                    <p>{suggestion.text}</p>
                                                    <p>{suggestion.category} · estimativa editorial {suggestion.score}/100</p>
                                                    <p>{suggestion.rationale}</p>
                                                    {suggestion.duplicate_of_start_seconds != null && (
                                                      <p role="status">Texto semelhante ao corte sugerido em {formatDuration(suggestion.duplicate_of_start_seconds)}. Revise ambos antes de exportar.</p>
                                                    )}
                                                    <button
                                                      className="button quiet"
                                                      type="button"
                                                      disabled={!isPlayerPresentationTimestampBasis(localHighlights[transcript.id].timestamp_basis)}
                                                      onClick={() => selectClipRange(item.id, suggestion.start_seconds, suggestion.end_seconds)}
                                                    >
                                                      Conferir trecho no editor
                                                    </button>
                                                    <button
                                                      className="button quiet"
                                                      type="button"
                                                      disabled={!isPlayerPresentationTimestampBasis(localHighlights[transcript.id].timestamp_basis)}
                                                      onClick={() => addClipRangeToBatch(item, { start: suggestion.start_seconds, end: suggestion.end_seconds })}
                                                    >
                                                      Adicionar à sequência
                                                    </button>
                                                    <label>
                                                      Estilo dos metadados
                                                      <select value={metadataStyle} onChange={(event) => setMetadataStyle(event.target.value as ClipMetadata["style"])}>
                                                        <option value="balanced">Claro</option>
                                                        <option value="curiosity">Curiosidade sem clickbait</option>
                                                        <option value="educational">Informativo</option>
                                                        <option value="playful">Leve quando o trecho permitir</option>
                                                      </select>
                                                    </label>
                                                    <button className="button quiet" type="button"
                                                      disabled={metadataTaskId !== null || !isPlayerPresentationTimestampBasis(localHighlights[transcript.id].timestamp_basis)}
                                                      onClick={() => void generateClipMetadata(transcript.id, suggestion.start_seconds, suggestion.end_seconds)}>
                                                      {metadataTargetKey === clipMetadataKey(transcript.id, suggestion.start_seconds, suggestion.end_seconds, metadataStyle) && metadataMessage
                                                        ? metadataMessage : "Gerar títulos e metadados locais"}
                                                    </button>
                                                    {metadataTaskId && metadataTargetKey === clipMetadataKey(transcript.id, suggestion.start_seconds, suggestion.end_seconds, metadataStyle) && (
                                                      <button className="button quiet" type="button" onClick={() => void cancelMetadataGeneration()}>Cancelar geração</button>
                                                    )}
                                                    {metadataError && metadataTargetKey === clipMetadataKey(transcript.id, suggestion.start_seconds, suggestion.end_seconds, metadataStyle) && <p role="alert">{metadataError}</p>}
                                                    {clipMetadata[clipMetadataKey(transcript.id, suggestion.start_seconds, suggestion.end_seconds, metadataStyle)] && (
                                                      <details>
                                                        <summary>Revisar títulos, descrição e hashtags</summary>
                                                        <p>Modelo local: {clipMetadata[clipMetadataKey(transcript.id, suggestion.start_seconds, suggestion.end_seconds, metadataStyle)].model_name}. Confira antes de usar; nada é publicado automaticamente.</p>
                                                        <ol>{clipMetadata[clipMetadataKey(transcript.id, suggestion.start_seconds, suggestion.end_seconds, metadataStyle)].titles.map((title) => <li key={title}>{title}</li>)}</ol>
                                                        <p>{clipMetadata[clipMetadataKey(transcript.id, suggestion.start_seconds, suggestion.end_seconds, metadataStyle)].description}</p>
                                                        <p>{clipMetadata[clipMetadataKey(transcript.id, suggestion.start_seconds, suggestion.end_seconds, metadataStyle)].hashtags.map((tag) => "#" + tag).join(" ")}</p>
                                                        <p>Palavras-chave: {clipMetadata[clipMetadataKey(transcript.id, suggestion.start_seconds, suggestion.end_seconds, metadataStyle)].keywords.join(", ")}</p>
                                                        <p>Classificação: {clipMetadata[clipMetadataKey(transcript.id, suggestion.start_seconds, suggestion.end_seconds, metadataStyle)].classification}</p>
                                                        <p>Ideia de thumbnail: {clipMetadata[clipMetadataKey(transcript.id, suggestion.start_seconds, suggestion.end_seconds, metadataStyle)].thumbnail_idea}</p>
                                                      </details>
                                                    )}
                                                  </div>
                                                </li>
                                              ))}
                                            </ol>
                                          )}
                                        </div>
                                      )}
                                    </section>
                                    {(() => {
                                      const suggestions = suggestHighlights(transcript.segments);
                                      return (
                                        <section aria-label="Sugestões locais de trechos">
                                          <h3>Sugestões experimentais por regras de texto</h3>
                                          <p>Triagem local por perguntas, ênfase e expressões de gancho. Revise o contexto antes de cortar.</p>
                                          {suggestions.length === 0 ? (
                                            <p>Nenhum sinal textual encontrado nesta transcrição.</p>
                                          ) : (
                                            <ol className="transcript-segments">
                                              {suggestions.map((suggestion) => (
                                                <li key={suggestion.index}>
                                                  <time>{formatDuration(suggestion.start)}</time>
                                                  <div className="transcript-segment-content">
                                                    <p>{suggestion.text}</p>
                                                    <p>{suggestion.reasons.join(" · ")}</p>
                                                    <button
                                                      className="button quiet"
                                                      type="button"
                                                      onClick={() => selectClipRange(item.id, suggestion.start, suggestion.end)}
                                                    >
                                                      Usar intervalo no corte
                                                    </button>
                                                    <button
                                                      className="button quiet"
                                                      type="button"
                                                      onClick={() => addClipRangeToBatch(item, { start: suggestion.start, end: suggestion.end })}
                                                    >
                                                      Adicionar à sequência
                                                    </button>
                                                  </div>
                                                </li>
                                              ))}
                                            </ol>
                                          )}
                                        </section>
                                      );
                                    })()}
                                    <ol className="transcript-segments">
                                      {transcript.segments.map((segment, index) => {
                                        const key = `${transcript.id}:${index}`;
                                        const draft = transcriptDrafts[key];
                                        return (
                                          <li key={index}>
                                            <time>{formatDuration(segment.start)}</time>
                                            <div className="transcript-segment-content">
                                              <textarea
                                                rows={2}
                                                maxLength={500}
                                                aria-label={`Texto da legenda em ${formatDuration(segment.start)}`}
                                                value={draft ?? segment.text}
                                                onChange={(event) => setTranscriptDrafts((current) => ({
                                                  ...current,
                                                  [key]: event.target.value,
                                                }))}
                                              />
                                              <small>A correção remove os timestamps por palavra desta frase. Refaça a transcrição para reativar o destaque palavra por palavra.</small>
                                              <div className="transcript-segment-actions">
                                                <button
                                                  className="button quiet"
                                                  type="button"
                                                  disabled={draft === undefined || draft.trim() === segment.text}
                                                  onClick={() => void saveTranscriptSegment(transcript.id, index)}
                                                >
                                                  Salvar texto
                                                </button>
                                                <button className="button quiet" type="button"
                                                  title="Exclui o intervalo de fala dos itens correspondentes da sequência; o vídeo original não é alterado."
                                                  onClick={() => removeTranscriptSegmentFromSequence(item, segment)}>Remover frase da sequência</button>
                                                <button className="button quiet" type="button"
                                                  disabled={!transcriptEditHistory[transcript.id]?.[index]?.can_undo}
                                                  onClick={() => void moveTranscriptSegmentHistory(transcript.id, index, "undo")}>Desfazer</button>
                                                <button className="button quiet" type="button"
                                                  disabled={!transcriptEditHistory[transcript.id]?.[index]?.can_redo}
                                                  onClick={() => void moveTranscriptSegmentHistory(transcript.id, index, "redo")}>Refazer</button>
                                                <button
                                                  className="button quiet"
                                                  type="button"
                                                  onClick={() => selectClipRange(item.id, segment.start, segment.end)}
                                                >
                                                  Usar intervalo no corte
                                                </button>
                                                <button
                                                  className="button quiet"
                                                  type="button"
                                                  onClick={() => addClipRangeToBatch(item, { start: segment.start, end: segment.end })}
                                                >
                                                  Adicionar à sequência
                                                </button>
                                              </div>
                                            </div>
                                          </li>
                                        );
                                      })}
                                    </ol>
                                  </>
                                );
                              })()}
                            </details>
                          )}
                          <div className="transcription-action">
                            <button
                              className="button quiet"
                              type="button"
                              disabled={transcribingId !== null}
                              onClick={() => void startTranscription(item)}
                            >
                              {transcribingId === item.id
                                ? `Transcrevendo · ${Math.round(transcriptionProgress)}%`
                                : "Transcrever localmente"}
                            </button>
                            {transcribingId === item.id && (
                              <>
                                <button
                                  className="button quiet"
                                  type="button"
                                  disabled={!transcriptionTaskId}
                                  onClick={() => void cancelTranscription()}
                                >
                                  Cancelar transcrição
                                </button>
                                <span role="status">{transcriptionMessage}</span>
                              </>
                            )}
                          </div>
                          <div className="trim-controls">
                            <label>
                              Formato de saída
                              <select
                                value={clipAspects[item.id] ?? "original"}
                                onChange={(event) => {
                                  const aspect = event.target.value as ClipAspectRatio;
                                  setClipAspects((current) => ({ ...current, [item.id]: aspect }));
                                  updateClipRange(item.id, range, aspect);
                                }}
                              >
                                <option value="original">Original</option>
                                <option value="9:16">Vertical · 9:16</option>
                                <option value="16:9">Horizontal · 16:9</option>
                                <option value="1:1">Quadrado · 1:1</option>
                              </select>
                              <span>{(clipFraming[item.id] ?? DEFAULT_FRAMING).fitMode === "fit" ? "Ajustar: preserva o quadro todo e completa com barras." : "Preencher: recorta para ocupar o formato. Ajuste o ponto focal."}</span>
                            </label>
                            <label>
                              Enquadramento
                              <select
                                value={(clipFraming[item.id] ?? DEFAULT_FRAMING).fitMode}
                                onChange={(event) => updateClipFraming(item.id, { fitMode: event.target.value as ClipFitMode })}
                              >
                                <option value="fit">Ajustar</option>
                                <option value="fill">Preencher</option>
                              </select>
                              <span>O ponto focal se aplica ao modo preencher em formatos diferentes do original; é manual, sem rastreamento automático.</span>
                            </label>
                            <label>
                              Ponto focal horizontal
                              <input type="range" min="0" max="1" step="0.01" value={(clipFraming[item.id] ?? DEFAULT_FRAMING).focalX}
                                disabled={(clipFraming[item.id] ?? DEFAULT_FRAMING).fitMode !== "fill" || (clipAspects[item.id] ?? "original") === "original"}
                                onChange={(event) => updateClipFraming(item.id, { focalX: Number(event.target.value) })} />
                            </label>
                            <label>
                              Ponto focal vertical
                              <input type="range" min="0" max="1" step="0.01" value={(clipFraming[item.id] ?? DEFAULT_FRAMING).focalY}
                                disabled={(clipFraming[item.id] ?? DEFAULT_FRAMING).fitMode !== "fill" || (clipAspects[item.id] ?? "original") === "original"}
                                onChange={(event) => updateClipFraming(item.id, { focalY: Number(event.target.value) })} />
                            </label>
                            <label className="caption-export-toggle" style={{ display: "flex", alignItems: "center", gap: 8 }}>
                              <input type="checkbox" style={{ width: "auto" }} checked={clipBurnCaptions[item.id] ?? false}
                                onChange={(event) => setClipBurnCaptions((current) => ({ ...current, [item.id]: event.target.checked }))} />
                              Queimar legendas no MP4
                              <span>Usa a transcrição local salva, com texto branco e contorno escuro.</span>
                            </label>
                            <label className="caption-export-toggle" style={{ display: "flex", alignItems: "center", gap: 8 }}>
                              <input type="checkbox" style={{ width: "auto" }} checked={clipHighlightWords[item.id] ?? false}
                                disabled={!(clipBurnCaptions[item.id] ?? false)}
                                onChange={(event) => setClipHighlightWords((current) => ({ ...current, [item.id]: event.target.checked }))} />
                              Destacar palavra ativa
                              <span>Realça cada palavra conforme o timestamp da transcrição; precisa de legendas queimadas e timestamps de palavras.</span>
                            </label>
                            <label>
                              Tamanho da legenda ({(captionStyles[item.id] ?? DEFAULT_CAPTION_STYLE).fontSize}px)
                              <input type="range" min="24" max="100" step="1" disabled={!(clipBurnCaptions[item.id] ?? false)}
                                value={(captionStyles[item.id] ?? DEFAULT_CAPTION_STYLE).fontSize}
                                onChange={(event) => setCaptionStyles((current) => ({ ...current, [item.id]: { ...(current[item.id] ?? DEFAULT_CAPTION_STYLE), fontSize: Number(event.target.value) } }))} />
                            </label>
                            <label>
                              Posição da legenda
                              <select disabled={!(clipBurnCaptions[item.id] ?? false)} value={(captionStyles[item.id] ?? DEFAULT_CAPTION_STYLE).position}
                                onChange={(event) => setCaptionStyles((current) => ({ ...current, [item.id]: { ...(current[item.id] ?? DEFAULT_CAPTION_STYLE), position: event.target.value as CaptionStyle["position"] } }))}>
                                <option value="bottom">Inferior</option><option value="center">Centro</option><option value="top">Superior</option>
                              </select>
                            </label>
                            <label>
                              Cor do texto
                              <input type="color" disabled={!(clipBurnCaptions[item.id] ?? false)} value={(captionStyles[item.id] ?? DEFAULT_CAPTION_STYLE).color}
                                onChange={(event) => setCaptionStyles((current) => ({ ...current, [item.id]: { ...(current[item.id] ?? DEFAULT_CAPTION_STYLE), color: event.target.value } }))} />
                            </label>
                            <label>
                              Cor de destaque
                              <input type="color" disabled={!(clipBurnCaptions[item.id] ?? false)} value={(captionStyles[item.id] ?? DEFAULT_CAPTION_STYLE).highlightColor}
                                onChange={(event) => setCaptionStyles((current) => ({ ...current, [item.id]: { ...(current[item.id] ?? DEFAULT_CAPTION_STYLE), highlightColor: event.target.value } }))} />
                            </label>
                            <label>
                              Modelo de legenda salvo neste dispositivo
                              <select value={selectedCaptionPresetId} onChange={(event) => setSelectedCaptionPresetId(event.target.value)}>
                                <option value="">Escolha um modelo</option>
                                {captionPresets.map((preset) => <option key={preset.id} value={preset.id}>{preset.name}</option>)}
                              </select>
                            </label>
                            <label>
                              Nome do modelo de legenda
                              <input type="text" maxLength={40} value={captionPresetName} onChange={(event) => setCaptionPresetName(event.target.value)} placeholder="Ex.: Alto contraste" />
                            </label>
                            <button className="button quiet" type="button" disabled={!captionPresetName.trim()} onClick={() => saveCaptionPreset(item)}>Salvar estilo atual</button>
                            <button className="button quiet" type="button" disabled={!selectedCaptionPresetId} onClick={() => applyCaptionPreset(item, transcriptForMedia)}>Aplicar modelo</button>
                            <button className="button quiet" type="button" disabled={!selectedCaptionPresetId} onClick={deleteCaptionPreset}>Excluir modelo</button>
                            <label>
                              Comando de edição em linguagem natural
                              <input type="text" maxLength={300} value={editCommandTexts[item.id] ?? ""}
                                placeholder="Ex.: Aumente as legendas ou crie uma versão vertical"
                                onChange={(event) => {
                                  setEditCommandTexts((current) => ({ ...current, [item.id]: event.target.value }));
                                  setEditCommandProposals((current) => ({ ...current, [item.id]: undefined }));
                                }} />
                              <small>O modelo Ollama local propõe uma mudança revisável. Só o comando é enviado ao serviço local; vídeo e transcrição não são enviados.</small>
                            </label>
                            <button className="button quiet" type="button" disabled={editCommandLoading[item.id] ?? false}
                              onClick={() => void previewEditCommand(item.id)}>
                              {editCommandLoading[item.id] ? "Interpretando localmente…" : "Pré-visualizar comando"}
                            </button>
                            {editCommandProposals[item.id] && (
                              <div className="local-command-proposal" role="status">
                                <strong>Proposta de {editCommandProposals[item.id]!.model_name}</strong>
                                <p>{editCommandProposals[item.id]!.action === "increase_caption_size"
                                  ? "Aumentar o tamanho da legenda em " + editCommandProposals[item.id]!.amount + " px."
                                  : editCommandProposals[item.id]!.action === "set_aspect_ratio"
                                    ? "Mudar o formato para " + editCommandProposals[item.id]!.aspect_ratio + " (" + (editCommandProposals[item.id]!.fit_mode === "fill" ? "preencher" : "ajustar") + ")."
                                    : editCommandProposals[item.id]!.action === "enable_word_highlight"
                                      ? "Ativar o destaque palavra por palavra."
                                      : "Nenhuma ação suportada foi proposta."}</p>
                                <p>{editCommandProposals[item.id]!.reason}</p>
                                <button className="button quiet" type="button"
                                  disabled={editCommandProposals[item.id]!.action === "unsupported"}
                                  onClick={() => applyEditCommand(item, transcriptForMedia)}>Aplicar proposta</button>
                              </div>
                            )}
                            <label>
                              Faixa de áudio adicional
                              <select value={(clipAudioMix[item.id] ?? DEFAULT_AUDIO_MIX).mediaId}
                                onChange={(event) => setClipAudioMix((current) => ({ ...current, [item.id]: { ...(current[item.id] ?? DEFAULT_AUDIO_MIX), mediaId: event.target.value, start: 0 } }))}>
                                <option value="">Sem faixa adicional</option>
                                {media.filter((candidate) => candidate.audio_codec !== null).map((candidate) => <option key={candidate.id} value={candidate.id}>{candidate.original_name}</option>)}
                              </select>
                              <span>Mixagem local com o áudio original; os dois volumes podem ser ajustados.</span>
                            </label>
                            {(clipAudioMix[item.id] ?? DEFAULT_AUDIO_MIX).mediaId && (
                              <>
                                <label>
                                  Início da faixa de áudio (s)
                                  <input type="number" min="0" step="0.1" max={media.find((candidate) => candidate.id === (clipAudioMix[item.id] ?? DEFAULT_AUDIO_MIX).mediaId)?.duration_seconds}
                                    value={(clipAudioMix[item.id] ?? DEFAULT_AUDIO_MIX).start}
                                    onChange={(event) => setClipAudioMix((current) => ({ ...current, [item.id]: { ...(current[item.id] ?? DEFAULT_AUDIO_MIX), start: Number(event.target.value) } }))} />
                                </label>
                                <label>
                                  Posição na timeline (s)
                                  <input type="number" min="0" step="0.1" value={(clipAudioMix[item.id] ?? DEFAULT_AUDIO_MIX).timelineStart}
                                    onChange={(event) => setClipAudioMix((current) => ({ ...current, [item.id]: { ...(current[item.id] ?? DEFAULT_AUDIO_MIX), timelineStart: Number(event.target.value) } }))} />
                                </label>
                                <label>
                                  Duração da faixa (s; vazio até o fim)
                                  <input type="number" min="0.1" step="0.1" value={(clipAudioMix[item.id] ?? DEFAULT_AUDIO_MIX).duration ?? ""}
                                    onChange={(event) => setClipAudioMix((current) => ({ ...current, [item.id]: { ...(current[item.id] ?? DEFAULT_AUDIO_MIX), duration: event.target.value === "" ? null : Number(event.target.value) } }))} />
                                </label>
                                <label>
                                  Fade de entrada (s)
                                  <input type="number" min="0" step="0.05" value={(clipAudioMix[item.id] ?? DEFAULT_AUDIO_MIX).fadeIn}
                                    onChange={(event) => setClipAudioMix((current) => ({ ...current, [item.id]: { ...(current[item.id] ?? DEFAULT_AUDIO_MIX), fadeIn: Number(event.target.value) } }))} />
                                </label>
                                <label>
                                  Fade de saída (s)
                                  <input type="number" min="0" step="0.05" value={(clipAudioMix[item.id] ?? DEFAULT_AUDIO_MIX).fadeOut}
                                    onChange={(event) => setClipAudioMix((current) => ({ ...current, [item.id]: { ...(current[item.id] ?? DEFAULT_AUDIO_MIX), fadeOut: Number(event.target.value) } }))} />
                                  <span>A soma dos fades precisa caber na duração selecionada.</span>
                                </label>
                                <label>
                                  Volume da faixa adicional ({(clipAudioMix[item.id] ?? DEFAULT_AUDIO_MIX).gain.toFixed(2)})
                                  <input type="range" min="0" max="2" step="0.05" value={(clipAudioMix[item.id] ?? DEFAULT_AUDIO_MIX).gain}
                                    onChange={(event) => setClipAudioMix((current) => ({ ...current, [item.id]: { ...(current[item.id] ?? DEFAULT_AUDIO_MIX), gain: Number(event.target.value) } }))} />
                                </label>
                                <label>
                                  Volume do áudio original ({(clipAudioMix[item.id] ?? DEFAULT_AUDIO_MIX).sourceGain.toFixed(2)})
                                  <input type="range" min="0" max="2" step="0.05" value={(clipAudioMix[item.id] ?? DEFAULT_AUDIO_MIX).sourceGain}
                                    onChange={(event) => setClipAudioMix((current) => ({ ...current, [item.id]: { ...(current[item.id] ?? DEFAULT_AUDIO_MIX), sourceGain: Number(event.target.value) } }))} />
                                </label>
                              </>
                            )}
                            <label>
                              Velocidade de reprodução ({(clipPlaybackSpeed[item.id] ?? 1).toFixed(2)}×)
                              <input type="range" min="0.5" max="2" step="0.25" value={clipPlaybackSpeed[item.id] ?? 1}
                                onChange={(event) => setClipPlaybackSpeed((current) => ({ ...current, [item.id]: Number(event.target.value) }))} />
                              <span>A prévia do player acompanha a seleção. O vídeo, o áudio e as legendas queimadas do export permanecem sincronizados; a duração final muda com a velocidade.</span>
                            </label>
                            <label>
                              Qualidade do export
                              <select value={clipQualityPreset[item.id] ?? "standard"} onChange={(event) => setClipQualityPreset((current) => ({ ...current, [item.id]: event.target.value as ClipQualityPreset }))}>
                                <option value="compact">Menor arquivo</option><option value="standard">Equilibrada</option><option value="high">Maior qualidade</option>
                              </select>
                              <span>H.264 local: menor arquivo usa mais compressão; maior qualidade gera arquivos maiores.</span>
                            </label>
                            <label>
                              Transição da montagem
                              <select value={clipTransition[item.id] ?? "cut"} onChange={(event) => setClipTransition((current) => ({ ...current, [item.id]: event.target.value as ClipTransition }))}>
                                <option value="cut">Corte seco</option><option value="crossfade">Dissolvência</option>
                              </select>
                              <span>Corte seco mantém a duração original. A dissolvência sobrepõe imagem e áudio.</span>
                            </label>
                            {(clipTransition[item.id] ?? "cut") === "crossfade" && <label>
                              Duração da dissolvência (s)
                              <input type="number" min="0.05" max="1" step="0.05" value={clipTransitionDuration[item.id] ?? 0.25} onChange={(event) => setClipTransitionDuration((current) => ({ ...current, [item.id]: Number(event.target.value) }))} />
                              <span>De 0,05 a 1 segundo e menor que cada intervalo da fila.</span>
                            </label>}
                            <label>
                              Início (s)
                              <input
                                type="number"
                                min="0"
                                max={item.duration_seconds}
                                step="0.1"
                                value={range.start}
                                onChange={(event) => updateClipRange(item.id, { ...range, start: event.target.value })}
                              />
                            </label>
                            <button className="button quiet" type="button" onClick={() => splitClipAtPlayhead(item)}>
                              Dividir no playhead e adicionar à sequência
                            </button>
                            <label>
                              Fim (s)
                              <input
                                type="number"
                                min="0"
                                max={item.duration_seconds}
                                step="0.1"
                                value={range.end}
                                onChange={(event) => updateClipRange(item.id, { ...range, end: event.target.value })}
                              />
                            </label>
                            {transcriptForMedia && (
                              <>
                                <label>
                                  Estilo dos metadados
                                  <select value={metadataStyle} onChange={(event) => setMetadataStyle(event.target.value as ClipMetadata["style"])}>
                                    <option value="balanced">Claro</option>
                                    <option value="curiosity">Curiosidade sem clickbait</option>
                                    <option value="educational">Informativo</option>
                                    <option value="playful">Leve quando o trecho permitir</option>
                                  </select>
                                </label>
                                <button className="button quiet" type="button" disabled={metadataTaskId !== null}
                                  onClick={() => void generateClipMetadata(transcriptForMedia.id, Number(range.start), Number(range.end))}>
                                  {metadataTargetKey === metadataKeyForRange && metadataMessage ? metadataMessage : "Gerar metadados para este intervalo"}
                                </button>
                                {metadataTaskId && metadataTargetKey === metadataKeyForRange && (
                                  <button className="button quiet" type="button" onClick={() => void cancelMetadataGeneration()}>Cancelar geração</button>
                                )}
                                {metadataError && metadataTargetKey === metadataKeyForRange && <p role="alert">{metadataError}</p>}
                                {clipMetadata[metadataKeyForRange] && (
                                  <details>
                                    <summary>Revisar metadados gerados localmente</summary>
                                    <pre>{JSON.stringify(clipMetadata[metadataKeyForRange], null, 2)}</pre>
                                  </details>
                                )}
                              </>
                            )}
                            <button
                              className="button quiet"
                              type="button"
                              disabled={renderingId !== null || batchBusy}
                              onClick={() => addClipRangeToBatch(item)}
                            >
                              Adicionar intervalo ao lote
                            </button>
                            <button
                              className="button primary"
                              type="button"
                              disabled={renderingId !== null || batchBusy}
                              onClick={() => void renderClip(item)}
                            >
                              {renderingId === item.id ? "Renderizando…" : "Gerar corte MP4"}
                            </button>
                            {draftSaveStatus[item.id] && <span className="draft-save-status" role="status">
                              {draftSaveStatus[item.id] === "saving" ? "Salvando rascunho…" : draftSaveStatus[item.id] === "saved" ? "Rascunho salvo" : "Não foi possível salvar o rascunho"}
                            </span>}
                          </div>
                        </div>
                      </li>
                    );
                  })}
                </ul>
              )}
            </div>

            {tasks.length > 0 && (
              <section className="clip-results" aria-labelledby="task-history-title">
                <h3 id="task-history-title">Tarefas recentes</h3>
                <ul className="clip-list">
                  {tasks.map((task) => {
                    const statusLabel: Record<string, string> = {
                      queued: "Na fila",
                      running: "Em andamento",
                      cancel_requested: "Cancelamento solicitado",
                      cancelled: "Cancelada",
                      completed: "Concluída",
                      failed: "Falhou",
                    };
                    return (
                      <li key={task.id}>
                        <span>
                          {task.kind === "transcription" ? "Transcrição" : task.kind === "highlight_analysis" ? "Análise contextual" : task.kind === "metadata_generation" ? "Metadados de corte" : task.kind}
                          {" · "}{statusLabel[task.status] ?? task.status}
                          {task.status === "running" ? " · " + Math.round(task.progress) + "%" : ""}
                          {" · "}{task.message}
                          {task.error_message ? " · " + task.error_message : ""}
                        </span>
                      </li>
                    );
                  })}
                </ul>
              </section>
            )}

            <div className="clip-results">
              <h3>Cortes exportados</h3>
              {clips.length === 0 ? (
                <p className="muted">Os cortes gerados neste projeto aparecerão aqui.</p>
              ) : (
                <ul className="clip-list">
                  {clips.map((clip) => (
                    <li key={clip.id}>
                      <span>{formatDuration(clip.duration_seconds)} · {clip.aspect_ratio} · {formatBytes(clip.size_bytes)}</span>
                      <details className="clip-preview">
                        <summary>Pré-visualizar MP4</summary>
                        <video controls preload="none" crossOrigin="use-credentials" src={`${API}/clips/${clip.id}/preview`} aria-label="Pré-visualização do corte exportado" />
                      </details>
                      <button className="button quiet" type="button" onClick={() => void deleteClip(clip)}>
                        Excluir MP4
                      </button>
                      <a className="button quiet" href={`${API}/clips/${clip.id}/file`} download={clip.file_name}>
                        Baixar MP4
                      </a>
                      {transcripts.some((transcript) => transcript.media_id === clip.media_id) ? (
                        <>
                          <a className="button quiet" href={`${API}/clips/${clip.id}/subtitles?format=srt`} download>
                            SRT do corte
                          </a>
                          <a className="button quiet" href={`${API}/clips/${clip.id}/subtitles?format=vtt`} download>
                            VTT do corte
                          </a>
                        </>
                      ) : (
                        <span className="muted">Transcreva a mídia para exportar as legendas deste corte.</span>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </section>
        )}
        <footer>Processamento local · sem projetos de demonstração</footer>
      </main>
    </div>
  );
}

