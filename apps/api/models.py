from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints

Text = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=8192)
]


# Names the source to read when the workspace has several; optional with one.
SourceRef = Annotated[str | None, Field(max_length=64)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Connect(Input):
    url: SecretStr


class BuildRequest(Input):
    source_id: str


class Search(Input):
    query: Text
    source_id: SourceRef = None
    limit: int = Field(50, ge=1, le=100)


class Question(Input):
    question: Text
    source_id: SourceRef = None
    stream: bool = False


class Export(Input):
    digest: str | None = Field(None, pattern="^[a-f0-9]{64}$")
    source_id: SourceRef = None


class Source(BaseModel):
    id: str
    host: str
    port: int
    database: str
    status: str


class Build(BaseModel):
    id: str
    source_id: str
    status: Literal[
        "queued", "ingesting", "compiling", "validating", "ready", "failed", "cancelled"
    ]
    error: str | None
    digest: str | None


class Page[T](BaseModel):
    items: list[T]
    total: int
    skip: int
    limit: int


class Term(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: str
    name: str
    description: str = ""
    represents: list[str] = []
    columns_attributes: list[dict] = []
    generation_status: str
    metrics: list[dict]


class Relationship(BaseModel):
    model_config = ConfigDict(extra="allow")
    kind: str


class Answer(BaseModel):
    answer: str
    sql: str | None
    rows: list
    terms: list
    sources: list
    metadata: dict


class ErrorDetail(BaseModel):
    code: str
    message: str
    request_id: str


class Failure(BaseModel):
    error: ErrorDetail


class Health(BaseModel):
    status: Literal["ok"] = "ok"


class Readiness(BaseModel):
    ready: bool
    build_id: str | None


class Ontology(BaseModel):
    model_config = ConfigDict(extra="allow")
    data_layer: dict
    semantic_layer: dict


class ProgressEvent(BaseModel):
    type: Literal["progress"]
    stage: str


class ResultEvent(Answer):
    type: Literal["result"]


class ErrorEvent(BaseModel):
    type: Literal["error"]
    message: str
