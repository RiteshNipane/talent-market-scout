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


class PostingAnalysis(BaseModel):
    """Extract only claims supported by one listing."""

    id: str = Field(description="Exact posting ID from the input chunk.")
    is_relevant: bool = Field(description="Whether the posting matches the requested hiring scope.")
    canonical_skills: list[str] = Field(
        default_factory=list,
        max_length=30,
        description="Distinct explicitly stated skills using canonical names.",
    )
    seniority: Literal["junior", "mid", "senior", "lead", "unknown"] = Field(
        default="unknown", description="Seniority explicitly stated in the listing."
    )
    work_mode: Literal["remote", "hybrid", "onsite", "unknown"] = Field(
        default="unknown", description="Explicit work arrangement."
    )
    pay_period_hint: Literal["hour", "day", "month", "year", "unknown"] = Field(
        default="unknown", description="Period explicitly associated with the listed pay."
    )
    currency_hint: str | None = Field(
        default=None, description="Explicit ISO currency code, or null if absent."
    )


class BatchAnalysis(BaseModel):
    """Associate parallel extraction results with their dispatched batch."""

    batch_id: str = Field(description="Copy the dispatched batch identifier exactly.")
    results: list[PostingAnalysis] = Field(description="One extraction per supplied posting ID.")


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
