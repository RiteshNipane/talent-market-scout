from typing import Literal
from pydantic import BaseModel, Field


class Ambiguity(BaseModel):
    """Explain a scope decision that needs an answer."""

    field: str = Field(description="Request field requiring clarification.")
    why: str = Field(description="Reason the ambiguity changes the search.")
    suggested_question: str = Field(description="Question that resolves the ambiguity.")


class ParsedRequest(BaseModel):
    """Represent the requested labor market before search planning."""

    role: str = Field(default="", description="Requested job role.")
    location: str = Field(default="", description="Requested place or source location.")
    country: str = Field(default="", description="Two-letter market country code.")
    seniority: str = Field(default="", description="Requested seniority, if specified.")
    work_mode: str = Field(default="", description="Requested work arrangement, if specified.")
    currency: str = Field(default="", description="ISO currency code.")
    location_scope: Literal["city", "region", "country", "unknown"] = Field(
        default="unknown", description="Geographic precision of the parsed location."
    )
    ambiguities: list[Ambiguity] = Field(
        default_factory=list, description="Unresolved search decisions."
    )


class SearchPlan(BaseModel):
    """Bound the location, lookback and minimum evidence for the search."""

    title_variants: list[str] = Field(
        min_length=1, max_length=5, description="Equivalent job titles within scope."
    )
    country: str = Field(description="Two-letter market country code.")
    where: str = Field(description="Search locality.")
    max_days_old: int = Field(default=30, ge=1, le=180, description="Maximum posting age in days.")
    target_postings: int = Field(
        default=100, ge=1, le=500, description="Desired number of postings."
    )
    min_relevant: int = Field(
        default=30, ge=1, le=100, description="Minimum relevant evidence before widening."
    )
    distance: int = Field(default=10, ge=1, le=100, description="Search radius in kilometres.")


class Posting(BaseModel):
    """Store source values needed for independent recalculation."""

    id: str = Field(description="Stable source-prefixed posting ID.")
    source: Literal["adzuna", "jooble"] = Field(
        default="adzuna", description="Originating jobs provider."
    )
    salary_source: Literal["listed", "none"] = Field(
        default="none", description="Whether the employer explicitly listed pay."
    )
    title: str = Field(description="Original posting title.")
    company: str = Field(description="Employer display name.")
    location: str = Field(description="Requested place or source location.")
    description: str = Field(description="Listing snippet.")
    created: str = Field(description="Source publication or update timestamp.")
    salary_period: str | None = Field(
        default=None, description="Period parsed from a listed salary."
    )
    salary_currency: str | None = Field(
        default=None, description="Currency parsed from a listed salary."
    )
    salary_min: float | None = Field(default=None, description="Lower listed pay bound.")
    salary_max: float | None = Field(default=None, description="Upper listed pay bound.")
    disclosed: bool = Field(default=False, description="Legacy source disclosure flag.")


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

    text: str = Field(description="One observation justified by the measured statistic.")
    confidence: Literal["High", "Medium", "Low"] = Field(
        default="Low", description="Support and coverage tier assigned by Python."
    )
    confidence_rationale: str = Field(default="", description="Reason for the assigned confidence.")
    n_postings: int = Field(default=0, description="Denominator supporting this insight.")
    evidence_posting_ids: list[str] = Field(
        default_factory=list, max_length=5, description="Up to five supporting posting IDs."
    )


class SalaryBand(BaseModel):
    """Represent annual quartiles in one currency."""

    low: float = Field(description="25th percentile of comparable annual pay.")
    median: float = Field(description="Median comparable annual pay.")
    high: float = Field(description="75th percentile of comparable annual pay.")
    currency: str = Field(description="ISO currency code.")
    period: Literal["annual"] = Field(default="annual", description="Annual reporting period.")


class Recommendations(BaseModel):
    """Translate the measured evidence into a proposed job description."""

    job_title: str = Field(description="Requested or approved equivalent title.")
    salary_band: SalaryBand | None = Field(
        default=None, description="Computed annual quartiles, or null if unavailable."
    )
    lead_skills: list[str] = Field(
        default_factory=list, description="Canonical skills supported by relevant ads."
    )
    salary_n_disclosed: int = Field(
        default=0, ge=0, description="Relevant postings with explicitly listed pay."
    )
    salary_confidence: Literal["High", "Medium", "Low"] = Field(
        default="Low", description="Disclosure confidence from the existing confidence rule."
    )
    lead_skill_basis_postings: int = Field(
        default=0, ge=0, description="Relevant postings used as the lead-skill denominator."
    )


class HiringOutlook(BaseModel):
    """Limit the demand-side signal to the three interview labels."""

    label: Literal["Favourable", "Competitive", "Hard to fill"] = Field(
        description="One of the demand-side outlook categories."
    )
    confidence: Literal["High", "Medium", "Low"] = Field(
        default="Low", description="Confidence in the outlook heuristic."
    )
    reason: str = Field(description="Single-line demand-side explanation citing a measured number.")


class RunNotes(BaseModel):
    """Disclose the evidence denominator, assumptions and failures."""

    questions_asked: list[str] = Field(description="Clarification questions in order.")
    answers_given: list[str] = Field(description="Answers on the same thread.")
    postings_fetched: int = Field(description="Number of rows returned across pages.")
    postings_unique: int = Field(description="Deduplicated search result count.")
    postings_analysed: int = Field(description="Unique valid posting extractions.")
    postings_relevant: int = Field(default=0, description="Analysed postings matching the target.")
    postings_unanalysed: int = Field(
        default=0, description="Dispatched IDs without a valid extraction."
    )
    postings_capped: int = Field(default=0, description="Title matches outside the configured cap.")
    retries_used: int = Field(description="Number of query widenings.")
    assumptions: list[str] = Field(description="Run assumptions and coverage notes.")
    cache_hits: int = Field(description="Number of page cache hits.")
    sources_used: list[str] = Field(
        default_factory=list, description="Distinct job data sources used."
    )
    live_calls: int = Field(default=0, description="Number of live job search attempts.")
    calls_remaining: dict[str, int] = Field(
        default_factory=dict, description="Local remaining quota by source."
    )
    errors: list[str] = Field(description="Sanitized run failures.")


class Metadata(BaseModel):
    """Identify the run and the models and thresholds actually used."""

    run_id: str = Field(description="Run thread identifier.")
    timestamp: str = Field(description="UTC observation time.")
    provider_and_model_per_node: dict[str, str | None] = Field(
        description="Actual provider and model identifiers grouped by graph node."
    )
    thresholds: dict[str, float] = Field(description="Configured confidence cutoffs.")


class SkillStat(BaseModel):
    """Support for a canonical skill."""

    name: str = Field(description="Canonical skill.")
    count: int = Field(description="Distinct relevant postings mentioning the skill.")
    share_pct: float = Field(description="Percent of relevant postings.")
    example_posting_ids: list[str] = Field(
        max_length=3, description="Up to three supporting posting IDs."
    )


class BriefNarrative(BaseModel):
    """Keep the model's writing contract small; Python owns all report measurements."""

    summary: str = Field(description="A two or three sentence, qualitative market summary.")
    insight_texts: list[str] = Field(
        min_length=5,
        max_length=5,
        description=(
            "Five short qualitative observations in report order; leave all numeric claims to Python."
        ),
    )


class MarketBrief(BaseModel):
    """Provide a single report contract for JSON and Markdown."""

    summary: str = Field(description="Two to three sentences about the measured market.")
    insights: list[Insight] = Field(
        min_length=4, max_length=6, description="Four to six evidence-backed market observations."
    )
    skill_evidence: list[SkillStat] = Field(
        default_factory=list, description="Ranked skills and example posting IDs for the appendix."
    )
    recommendations: Recommendations = Field(
        description="Hiring recommendations backed by the sample."
    )
    outlook: HiringOutlook = Field(description="Demand-side hiring outlook.")
    run_notes: RunNotes | None = Field(
        default=None, description="Observed search and analysis history, filled by Python."
    )
    metadata: Metadata | None = Field(default=None, description="Run provenance, filled by Python.")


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
    known_employers_n: int = Field(description="Relevant postings naming an employer.")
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
