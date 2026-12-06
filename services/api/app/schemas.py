from pydantic import BaseModel, ConfigDict, Field, field_validator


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


class ProjectRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    created_at: str
    updated_at: str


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


class HealthRead(BaseModel):
    status: str
    database: str



class ClipCreate(BaseModel):
    start_seconds: float = Field(ge=0)
    end_seconds: float = Field(gt=0)


class ClipRead(BaseModel):
    id: str
    project_id: str
    media_id: str
    start_seconds: float
    end_seconds: float
    duration_seconds: float
    file_name: str
    size_bytes: int
    created_at: str
