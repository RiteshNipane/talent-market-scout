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
    salary_period: str | None = Field(
        default=None, description="Period parsed from a listed salary."
    )
    salary_currency: str | None = Field(
        default=None, description="Currency parsed from a listed salary."
    )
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


class SkillStat(BaseModel):
    """Support for a canonical skill."""

    name: str = Field(description="Canonical skill.")
    count: int = Field(description="Distinct relevant postings mentioning the skill.")
    share_pct: float = Field(description="Percent of relevant postings.")
    example_posting_ids: list[str] = Field(
        max_length=3, description="Up to three supporting posting IDs."
    )


class MarketStats(BaseModel):
    """All measured indicators and the evidence needed to recompute them."""

    timestamp: str = Field(description="UTC observation time.")
    role: str = Field(description="Requested job title.")
    location: str = Field(description="Requested location.")
    allowed_titles: list[str] = Field(description="Approved search titles.")
    target: int = Field(description="Target search volume.")
    thin: bool = Field(description="Small sample, empty evidence or source error.")
    fetched: int = Field(description="Raw rows across fetched pages, including repeats.")
    unique: int = Field(description="Distinct postings after deduplication.")
    title_matches: int = Field(description="Rows passing the deterministic title filter.")
    analysed: int = Field(
        description="Rows with a successful extraction, including irrelevant rows."
    )
    relevant: int = Field(description="Analysed rows judged relevant.")
    unanalysed: int = Field(description="Dispatched rows without a valid extraction.")
    capped: int = Field(description="Title matches beyond the analysis cap.")
    dated: int = Field(description="Relevant rows with a usable date.")
    employer_count: int = Field(description="Distinct known employers.")
    n_disclosed: int = Field(description="Relevant postings explicitly listing pay.")
    pay_used: int = Field(description="Comparable pay rows after outlier filtering.")
    unparseable: int = Field(description="Invalid pay or incompatible currency.")
    outliers: int = Field(description="Comparable values outside the IQR fences.")
    skill_breadth: int = Field(
        description="Count of skills mentioned by at least 30 percent of relevant postings."
    )
    median_age: float | None = Field(description="Median age among dated relevant postings.")
    disclosure_pct: float | None = Field(
        description="Percent of all relevant postings with listed pay."
    )
    disclosure_rate: float | None = Field(
        description="Fraction of relevant postings with listed pay."
    )
    top_three_pct: float | None = Field(
        description="Percent of relevant ads held by the three largest known employers."
    )
    top_employer_pct: float | None = Field(
        description="Percent of relevant ads held by the largest known employer."
    )
    employers: list[tuple[str, int]] = Field(
        description="Up to ten employers with counts, ranked by count then name."
    )
    recent_pct: dict[str, float | None] = Field(
        description="Percent of relevant postings within each age window."
    )
    recent_ids: dict[str, list[str]] = Field(description="Supporting IDs for each age window.")
    skills: list[SkillStat] = Field(description="Up to fifteen skills ordered by prevalence.")
    salary_band: SalaryBand | None = Field(
        description="Comparable annual p25, median and p75 after outlier filtering."
    )
    ledger: list[dict] = Field(description="Relevant posting facts used for recomputation.")
    evidence_ids: dict[str, list[str]] = Field(
        description="Postings contributing to each count, including failed and capped extractions."
    )
