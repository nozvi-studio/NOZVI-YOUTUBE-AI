from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints, field_validator


def _single_spaces(value: str) -> str:
    return " ".join(value.split())


Name = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120), AfterValidator(_single_spaces)
]
Gender = Literal["male", "female", "unknown"]


class FilmRequest(BaseModel):
    name: Name


class FilmResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str


class CharacterResponse(BaseModel):
    """Also a row of an imported file, which the user may still have to correct."""

    source: str
    target: str
    gender: Gender
    address: str
    is_new: bool = Field(default=False, alias="isNew")


class CharacterRequest(BaseModel):
    source: Name
    target: Name
    gender: Gender = "unknown"
    address: Annotated[
        str, StringConstraints(strip_whitespace=True, max_length=300), AfterValidator(_single_spaces)
    ] = ""


class SaveCharactersRequest(BaseModel):
    version: int = Field(ge=0)
    rows: list[CharacterRequest] = Field(max_length=300)
    # True starts the episodes that wait for this table.
    approve: bool

    @field_validator("rows")
    @classmethod
    def check_sources_are_unique(cls, rows: list[CharacterRequest]) -> list[CharacterRequest]:
        if len({row.source.casefold() for row in rows}) != len(rows):
            raise ValueError("Mỗi tên gốc chỉ được có một dòng.")
        return rows


class CharacterTableResponse(BaseModel):
    film_id: UUID = Field(serialization_alias="filmId")
    market_id: UUID = Field(serialization_alias="marketId")
    status: Literal["none", "review", "ready"]
    version: int
    rows: list[CharacterResponse]
    waiting_count: int = Field(serialization_alias="waitingCount")
    # Copies that could not be written, for example because Excel has them open.
    unsaved_files: list[str] = Field(default_factory=list, serialization_alias="unsavedFiles")


class ImportedCharactersResponse(BaseModel):
    rows: list[CharacterResponse]
