from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_serializer


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Project name cannot be blank")
        return value


class ProjectRename(ProjectCreate):
    pass


class ProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    is_favorite: bool | None = None
    is_archived: bool | None = None
    tags: list[str] | None = Field(default=None, max_length=20)

    @field_validator("name")
    @classmethod
    def clean_optional_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("Project name cannot be blank")
        return value

    @field_validator("tags")
    @classmethod
    def clean_tags(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        cleaned: list[str] = []
        seen: set[str] = set()
        for item in value:
            tag = item.strip()
            if not tag:
                continue
            if len(tag) > 32:
                raise ValueError("Project tags must be at most 32 characters")
            key = tag.casefold()
            if key not in seen:
                seen.add(key)
                cleaned.append(tag)
        if len(cleaned) > 20:
            raise ValueError("A project may have at most 20 tags")
        return cleaned


class CollectionCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Collection name cannot be blank")
        return value


class CollectionRead(BaseModel):
    id: str
    name: str
    created_at: str
    project_ids: list[str] = Field(default_factory=list)


class TimelineStreamRead(BaseModel):
    stream_index: int
    time_base: str | None = None
    start_pts: int | None = None
    first_presentation_pts: int | None = None
    first_presentation_seconds: float | None = Field(default=None, allow_inf_nan=False)
    offset_seconds: float | None = Field(default=None, allow_inf_nan=False)
    timestamp_basis: str


class MediaTimelineAlignmentRead(BaseModel):
    contract_version: str
    canonical_domain: str
    media_origin_seconds: float | None = Field(default=None, allow_inf_nan=False)
    media_origin_basis: str
    audio_offset_seconds: float | None = Field(default=None, allow_inf_nan=False)
    video_offset_seconds: float | None = Field(default=None, allow_inf_nan=False)
    transcript_offset_seconds: float | None = Field(default=None, allow_inf_nan=False)
    transcript_timestamp_basis: str
    streams: dict[str, TimelineStreamRead | None]


class TimelineEvidenceRead(BaseModel):
    contract_version: str
    source: Literal["audio", "video", "transcript"]
    source_time_domain: str
    canonical_domain: str
    offset_to_canonical_seconds: float | None = Field(default=None, allow_inf_nan=False)
    offset_status: Literal["measured", "unknown"]
    timestamp_basis: str
    media_origin_seconds: float | None = Field(default=None, allow_inf_nan=False)

class ProjectRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    created_at: str
    updated_at: str
    is_favorite: bool = False
    is_archived: bool = False
    tags: list[str] = Field(default_factory=list)


class MediaRead(BaseModel):
    id: str
    project_id: str
    original_name: str
    size_bytes: int
    sha256: str
    duration_seconds: float
    width: int
    height: int
    video_codec: str
    audio_codec: str | None
    imported_at: str
    timeline_alignment: MediaTimelineAlignmentRead | None = None


class HealthRead(BaseModel):
    status: str
    database: str



ClipAspectRatio = Literal["original", "9:16", "16:9", "1:1"]
ClipQualityPreset = Literal["compact", "standard", "high"]
ClipFitMode = Literal["fit", "fill"]
ClipTransition = Literal["cut", "crossfade"]
ClipCaptionPosition = Literal["top", "center", "bottom"]
HighlightCategory = Literal["overall", "funny", "emotional", "surprising", "informative", "reaction", "discussion", "story", "gameplay"]


class ClipSequenceSegment(BaseModel):
    start_seconds: float = Field(ge=0, allow_inf_nan=False)
    end_seconds: float = Field(gt=0, allow_inf_nan=False)

    @field_validator("end_seconds")
    @classmethod
    def validate_end(cls, value: float, info):
        start = info.data.get("start_seconds")
        if start is not None and value <= start:
            raise ValueError("Clip segment end must be after its start")
        return value


class ClipSequenceCreate(BaseModel):
    segments: list[ClipSequenceSegment] = Field(min_length=2, max_length=30)
    quality_preset: ClipQualityPreset = "standard"
    transition: ClipTransition = "cut"
    transition_duration_seconds: float = Field(default=0.25, ge=0.05, le=1.0, allow_inf_nan=False)
    playback_speed: float = Field(default=1.0, ge=0.5, le=2.0, allow_inf_nan=False)
    aspect_ratio: ClipAspectRatio = "original"
    fit_mode: ClipFitMode = "fit"
    focal_x: float = Field(default=0.5, ge=0, le=1, allow_inf_nan=False)
    focal_y: float = Field(default=0.5, ge=0, le=1, allow_inf_nan=False)
    burn_captions: bool = False
    caption_word_highlight: bool = False
    caption_font_size: int = Field(default=62, ge=24, le=100)
    caption_position: ClipCaptionPosition = "bottom"
    caption_color: str = Field(default="#FFFFFF", pattern=r"^#[0-9A-Fa-f]{6}$")
    caption_highlight_color: str = Field(default="#FFFF00", pattern=r"^#[0-9A-Fa-f]{6}$")
    audio_media_id: str | None = None
    audio_start_seconds: float = Field(default=0, ge=0, allow_inf_nan=False)
    audio_timeline_start_seconds: float = Field(default=0, ge=0, allow_inf_nan=False)
    audio_duration_seconds: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    audio_fade_in_seconds: float = Field(default=0, ge=0, le=60, allow_inf_nan=False)
    audio_fade_out_seconds: float = Field(default=0, ge=0, le=60, allow_inf_nan=False)
    audio_gain: float = Field(default=0.5, ge=0, le=2, allow_inf_nan=False)
    source_audio_gain: float = Field(default=1, ge=0, le=2, allow_inf_nan=False)


class ClipCreate(BaseModel):
    start_seconds: float = Field(ge=0)
    end_seconds: float = Field(gt=0)
    quality_preset: ClipQualityPreset = "standard"
    playback_speed: float = Field(default=1.0, ge=0.5, le=2.0, allow_inf_nan=False)
    aspect_ratio: ClipAspectRatio = "original"
    fit_mode: ClipFitMode = "fit"
    focal_x: float = Field(default=0.5, ge=0, le=1, allow_inf_nan=False)
    focal_y: float = Field(default=0.5, ge=0, le=1, allow_inf_nan=False)
    burn_captions: bool = False
    caption_word_highlight: bool = False
    caption_font_size: int = Field(default=62, ge=24, le=100)
    caption_position: ClipCaptionPosition = "bottom"
    caption_color: str = Field(default="#FFFFFF", pattern=r"^#[0-9A-Fa-f]{6}$")
    caption_highlight_color: str = Field(default="#FFFF00", pattern=r"^#[0-9A-Fa-f]{6}$")
    audio_media_id: str | None = None
    audio_start_seconds: float = Field(default=0, ge=0, allow_inf_nan=False)
    audio_timeline_start_seconds: float = Field(default=0, ge=0, allow_inf_nan=False)
    audio_duration_seconds: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    audio_fade_in_seconds: float = Field(default=0, ge=0, le=60, allow_inf_nan=False)
    audio_fade_out_seconds: float = Field(default=0, ge=0, le=60, allow_inf_nan=False)
    audio_gain: float = Field(default=0.5, ge=0, le=2, allow_inf_nan=False)
    source_audio_gain: float = Field(default=1, ge=0, le=2, allow_inf_nan=False)


class ClipRead(BaseModel):
    id: str
    project_id: str
    media_id: str
    start_seconds: float
    end_seconds: float
    duration_seconds: float
    playback_speed: float = Field(default=1.0, ge=0.5, le=2.0, allow_inf_nan=False)
    quality_preset: ClipQualityPreset = "standard"
    transition: ClipTransition = "cut"
    transition_duration_seconds: float = Field(default=0, ge=0, le=1, allow_inf_nan=False)
    aspect_ratio: ClipAspectRatio
    fit_mode: ClipFitMode
    focal_x: float
    focal_y: float
    file_name: str
    size_bytes: int
    created_at: str
    segments: list[ClipSequenceSegment] = Field(default_factory=list)


class TranscriptWord(BaseModel):
    start: float
    end: float
    text: str
    probability: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False)

    @model_serializer(mode="wrap")
    def serialize_optional_probability(self, handler):
        value = handler(self)
        if "probability" not in self.model_fields_set:
            value.pop("probability", None)
        return value


class ASRSegmentEvidenceRead(BaseModel):
    schema_version: Literal[1]
    source_text_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    timestamp_domain: Literal["transcription_audio_relative_seconds"]
    raw_timing: dict[str, float]
    # This map intentionally preserves omitted keys, explicit null, and numeric zero.
    signals: dict[str, float | None]
    word_evidence: list[dict[str, object]] = Field(default_factory=list)
    text_matches_source: bool
    source_words: list[dict[str, object]] | None = None


class ASRProvenanceRead(BaseModel):
    schema_version: Literal[1]
    provider: Literal["faster-whisper"]
    provider_version: str | None
    model: dict[str, object]
    model_load_parameters: dict[str, object]
    decode_parameters: dict[str, object]
    timestamp_domain: Literal["transcription_audio_relative_seconds"]
    language: str | None = None
    language_probability: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False)


class TranscriptSegment(BaseModel):
    start: float
    end: float
    text: str
    words: list[TranscriptWord] = Field(default_factory=list)
    asr_metadata: ASRSegmentEvidenceRead | None = None


class TranscriptRead(BaseModel):
    id: str
    media_id: str
    language: str | None
    language_probability: float | None
    model_name: str
    segments: list[TranscriptSegment]
    created_at: str
    timeline_alignment: MediaTimelineAlignmentRead | None = None
    asr_provenance: ASRProvenanceRead | None = None


class TaskRead(BaseModel):
    id: str
    kind: str
    project_id: str
    media_id: str
    status: str
    progress: float
    message: str
    error_message: str | None
    result_id: str | None
    created_at: str
    updated_at: str



class AudioAnalysisCreate(BaseModel):
    threshold_dbfs: float = Field(default=-42.0, ge=-80, le=-10, allow_inf_nan=False)
    min_silence_seconds: float = Field(default=0.25, ge=0.1, le=30, allow_inf_nan=False)
    window_seconds: float = Field(default=1.0, ge=0.25, le=5.0, allow_inf_nan=False)


class AudioSilenceInterval(BaseModel):
    start_seconds: float = Field(ge=0, allow_inf_nan=False)
    end_seconds: float = Field(gt=0, allow_inf_nan=False)
    duration_seconds: float = Field(gt=0, allow_inf_nan=False)


class AudioEnergyWindow(BaseModel):
    start_seconds: float = Field(allow_inf_nan=False)
    end_seconds: float = Field(allow_inf_nan=False)
    rms_dbfs: float = Field(ge=-120, allow_inf_nan=False)
    peak_dbfs: float = Field(ge=-120, allow_inf_nan=False)
    relative_change_db: float | None = Field(default=None, allow_inf_nan=False)
    change_direction: str | None = Field(default=None, pattern=r"^(increase|decrease|steady)$")


class AudioAnalysisRead(BaseModel):
    media_id: str
    duration_seconds: float = Field(gt=0, allow_inf_nan=False)
    sample_rate_hz: int = Field(gt=0)
    threshold_dbfs: float = Field(ge=-80, le=-10, allow_inf_nan=False)
    minimum_silence_seconds: float = Field(ge=0.1, le=30, allow_inf_nan=False)
    window_seconds: float = Field(default=1.0, ge=0.25, le=5.0, allow_inf_nan=False)
    timestamp_basis: str = "audio timestamps normalized to the first decoded sample"
    timeline_alignment: TimelineEvidenceRead | None = None
    energy_windows: list[AudioEnergyWindow] = Field(default_factory=list)
    rms_dbfs: float | None = Field(default=None, allow_inf_nan=False)
    peak_dbfs: float | None = Field(default=None, allow_inf_nan=False)
    silence_intervals: list[AudioSilenceInterval] = Field(default_factory=list)
    analyzer_version: str
    cached: bool = False


class AudioAnalysisTaskRead(BaseModel):
    task: TaskRead
    analysis: AudioAnalysisRead | None = None


class VisualAnalysisCreate(BaseModel):
    sensitivity: float = Field(default=0.6, ge=0.1, le=0.9, allow_inf_nan=False)
    minimum_event_gap_seconds: float = Field(default=1.0, ge=0.1, le=30, allow_inf_nan=False)


class VisualSceneEvent(BaseModel):
    timestamp_seconds: float = Field(ge=0, allow_inf_nan=False)
    event_type: Literal["scene_change"]
    intensity: float = Field(ge=0, le=1, allow_inf_nan=False)
    duration_seconds: float | None = Field(default=None, gt=0, allow_inf_nan=False)


class VisualAnalysisRead(BaseModel):
    media_id: str
    duration_seconds: float = Field(gt=0, allow_inf_nan=False)
    sensitivity: float = Field(ge=0.1, le=0.9, allow_inf_nan=False)
    minimum_event_gap_seconds: float = Field(ge=0.1, le=30, allow_inf_nan=False)
    events: list[VisualSceneEvent] = Field(default_factory=list)
    analyzer_version: str
    evidence: dict[str, object]
    timeline_alignment: TimelineEvidenceRead | None = None
    limitations: list[str] = Field(default_factory=list)
    cached: bool = False


class VisualAnalysisTaskRead(BaseModel):
    task: TaskRead
    analysis: VisualAnalysisRead | None = None

class TranscriptSegmentEdit(BaseModel):
    text: str = Field(min_length=1, max_length=500)

    @field_validator("text")
    @classmethod
    def clean_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Transcript text cannot be blank")
        return value


class HardwareGpuRead(BaseModel):
    name: str
    memory_total_bytes: int | None
    driver_version: str | None


class HardwareRead(BaseModel):
    operating_system: str
    architecture: str
    processor: str
    logical_cpu_count: int
    memory_total_bytes: int
    memory_available_bytes: int
    data_disk_free_bytes: int | None
    nvidia_gpu_detected: bool
    gpus: list[HardwareGpuRead]
    cuda_runtime_available: bool | None
    ai_task_concurrency_limit: int = Field(ge=1, le=8)


class TranscriptSearchHit(BaseModel):
    transcription_id: str
    media_id: str
    media_name: str
    project_id: str
    project_name: str
    language: str | None
    start_seconds: float
    end_seconds: float
    text: str


class SemanticSearchCreate(BaseModel):
    query: str = Field(min_length=2, max_length=120)
    limit: int = Field(default=100, ge=1, le=250)

    @field_validator("query")
    @classmethod
    def clean_query(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 2:
            raise ValueError("Search text must contain at least two characters")
        return value


class EditCommandCreate(BaseModel):
    command: str = Field(min_length=2, max_length=300)

    @field_validator("command")
    @classmethod
    def clean_command(cls, value: str) -> str:
        value = " ".join(value.split())
        if len(value) < 2:
            raise ValueError("Editor command must contain at least two characters")
        return value


class EditCommandPreviewRead(BaseModel):
    command: str
    model_name: str
    action: Literal["increase_caption_size", "set_aspect_ratio", "enable_word_highlight", "unsupported"]
    amount: int = Field(ge=0, le=25)
    aspect_ratio: ClipAspectRatio
    fit_mode: ClipFitMode
    reason: str = Field(min_length=1, max_length=160)


class SemanticSearchHit(TranscriptSearchHit):
    similarity: float = Field(ge=-1, le=1)


class SemanticSearchJobRead(BaseModel):
    id: str
    status: Literal["queued", "running", "cancel_requested", "completed", "failed", "cancelled"]
    progress: float = Field(ge=0, le=100)
    error_message: str | None
    results: list[SemanticSearchHit] = Field(default_factory=list)


class ClipDraftUpdate(BaseModel):
    start_seconds: float = Field(ge=0)
    end_seconds: float = Field(gt=0)
    aspect_ratio: ClipAspectRatio = "original"
    fit_mode: ClipFitMode = "fit"
    focal_x: float = Field(default=0.5, ge=0, le=1, allow_inf_nan=False)
    focal_y: float = Field(default=0.5, ge=0, le=1, allow_inf_nan=False)


class ClipDraftRead(BaseModel):
    media_id: str
    start_seconds: float
    end_seconds: float
    aspect_ratio: ClipAspectRatio
    fit_mode: ClipFitMode
    focal_x: float
    focal_y: float
    saved: bool
    updated_at: str | None


class LocalHighlight(BaseModel):
    start_index: int
    end_index: int
    start_seconds: float
    end_seconds: float
    text: str
    category: HighlightCategory
    score: int = Field(ge=0, le=100)
    rationale: str = Field(min_length=5, max_length=280)
    duplicate_of_start_seconds: float | None = None


class LocalHighlightsRead(BaseModel):
    transcription_id: str
    model_name: str
    ranker: Literal["deterministic", "legacy"] = "deterministic"
    transcript_fingerprint: str
    generated_at: str
    cached: bool = False
    timestamp_basis: str = "transcript_local_seconds"
    timeline_alignment: MediaTimelineAlignmentRead | None = None
    highlights: list[LocalHighlight]


class ClipMetadataCreate(BaseModel):
    start_seconds: float = Field(ge=0, allow_inf_nan=False)
    end_seconds: float = Field(gt=0, allow_inf_nan=False)
    style: Literal["balanced", "curiosity", "educational", "playful"] = "balanced"

    @field_validator("end_seconds")
    @classmethod
    def validate_end(cls, value: float, info):
        start = info.data.get("start_seconds")
        if start is not None and value <= start:
            raise ValueError("Metadata interval end must be after its start")
        return value


class ClipMetadataRead(BaseModel):
    transcription_id: str
    start_seconds: float
    end_seconds: float
    style: Literal["balanced", "curiosity", "educational", "playful"]
    model_name: str
    transcript_fingerprint: str
    generated_at: str
    cached: bool = False
    timeline_alignment: MediaTimelineAlignmentRead | None = None
    titles: list[str] = Field(min_length=3, max_length=3)
    description: str
    hashtags: list[str] = Field(max_length=8)
    keywords: list[str] = Field(max_length=10)
    thumbnail_idea: str
    classification: str


class TranscriptSegmentRevisionRead(BaseModel):
    revision: int = Field(ge=0)
    text: str
    created_at: str


class TranscriptSegmentHistoryRead(BaseModel):
    transcription_id: str
    segment_index: int = Field(ge=0)
    current_revision: int = Field(ge=0)
    can_undo: bool
    can_redo: bool
    revisions: list[TranscriptSegmentRevisionRead]

