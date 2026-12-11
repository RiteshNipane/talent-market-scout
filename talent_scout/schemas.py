from typing import Literal
from pydantic import BaseModel, Field


class Ambiguity(BaseModel):
    field: str
    why: str
    suggested_question: str


class ParsedRequest(BaseModel):
    role: str = ""
    location: str = ""
    country: str = ""
    seniority: str = ""
    work_mode: str = ""
    currency: str = ""
    location_scope: Literal["city", "region", "country", "unknown"] = "unknown"
    ambiguities: list[Ambiguity] = Field(default_factory=list)


class SearchPlan(BaseModel):
    title_variants: list[str] = Field(min_length=1, max_length=5)
    country: str
    where: str
    max_days_old: int = Field(default=30, ge=1, le=180)
    target_postings: int = Field(default=100, ge=1, le=500)
    min_relevant: int = Field(default=30, ge=1, le=100)
    distance: int = Field(default=10, ge=1, le=100)


class Posting(BaseModel):
    id: str
    title: str
    company: str
    location: str
    description: str
    created: str
    salary_min: float | None = None
    salary_max: float | None = None
    disclosed: bool = False
