from typing import Literal
from pydantic import BaseModel, Field


class Ambiguity(BaseModel):
    """Explain a scope decision that needs an answer."""

    field: str
    why: str
    suggested_question: str


class ParsedRequest(BaseModel):
    """Represent the requested labor market before search planning."""

    role: str = ""
    location: str = ""
    country: str = ""
    seniority: str = ""
    work_mode: str = ""
    currency: str = ""
    location_scope: Literal["city", "region", "country", "unknown"] = "unknown"
    ambiguities: list[Ambiguity] = Field(default_factory=list)


class SearchPlan(BaseModel):
    """Bound the location, lookback and minimum evidence for the search."""

    title_variants: list[str] = Field(min_length=1, max_length=5)
    country: str
    where: str
    max_days_old: int = Field(default=30, ge=1, le=180)
    target_postings: int = Field(default=100, ge=1, le=500)
    min_relevant: int = Field(default=30, ge=1, le=100)
    distance: int = Field(default=10, ge=1, le=100)


class Posting(BaseModel):
    """Store source values needed for independent recalculation."""

    id: str
    source: Literal["adzuna", "jooble"] = "adzuna"
    salary_source: Literal["listed", "none"] = "none"
    title: str
    company: str
    location: str
    description: str
    created: str
    salary_min: float | None = None
    salary_max: float | None = None
    disclosed: bool = False


class Extraction(BaseModel):
    """Record what a snippet actually says about one posting."""

    id: str
    is_relevant: bool
    canonical_skills: list[str] = Field(default_factory=list, max_length=30)
    seniority: str = ""
    work_mode: str = ""
    pay_period_hint: Literal["annual", "monthly", "hourly", "unknown", "other"] = "unknown"
    currency_hint: str = ""


class Batch(BaseModel):
    """Validate the shape of a parallel extraction response."""

    rows: list[Extraction]


class Insight(BaseModel):
    """Pair one supported observation with its evidence and confidence."""

    text: str
    confidence: Literal["High", "Medium", "Low"] = "Low"
    confidence_rationale: str = ""
    n_postings: int = 0
    evidence_posting_ids: list[str] = Field(default_factory=list, max_length=5)


class SalaryBand(BaseModel):
    """Represent annual quartiles in one currency."""

    low: float
    median: float
    high: float
    currency: str
    period: Literal["annual"] = "annual"


class Recommendations(BaseModel):
    """Translate the measured evidence into a proposed job description."""

    job_title: str
    salary_band: SalaryBand | None = None
    lead_skills: list[str] = Field(default_factory=list)


class HiringOutlook(BaseModel):
    """Limit the demand-side signal to the three interview labels."""

    label: Literal["Favourable", "Competitive", "Hard to fill"]
    reason: str


class RunNotes(BaseModel):
    """Disclose the evidence denominator, assumptions and failures."""

    questions_asked: list[str]
    answers_given: list[str]
    postings_fetched: int
    postings_unique: int
    postings_analysed: int
    retries_used: int
    assumptions: list[str]
    cache_hits: int
    sources: list[str] = Field(default_factory=list)
    live_calls: int = 0
    calls_remaining: dict[str, int] = Field(default_factory=dict)
    errors: list[str]


class Metadata(BaseModel):
    """Identify the run and the models and thresholds actually used."""

    run_id: str
    timestamp: str
    models: dict[str, str | None]
    thresholds: dict[str, float]


class MarketBrief(BaseModel):
    """Provide a single report contract for JSON and Markdown."""

    summary: str
    insights: list[Insight] = Field(min_length=3, max_length=3)
    recommendations: Recommendations
    outlook: HiringOutlook
    run_notes: RunNotes | None = None
    metadata: Metadata | None = None
