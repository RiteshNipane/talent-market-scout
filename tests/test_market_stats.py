"""Check deterministic market indicators and their posting-ID denominators."""

from datetime import date
import pytest
from talent_scout.evidence import age_days
from talent_scout.stats.demand import demand
from talent_scout.stats.pay import annual_pay, conversion, pay_band
from talent_scout.stats.skills import skill_counts, skill_name


@pytest.mark.parametrize(
    "period,value,factor",
    [("hour", 40, 2080), ("day", 400, 260), ("month", 4000, 12), ("year", 45000, 1)],
)
def test_parsed_pay_precedes_hint(period: str, value: int, factor: int) -> None:
    row = {
        "salary_source": "listed",
        "salary_min": value,
        "salary_max": value,
        "salary_period": period,
        "salary_currency": "USD",
    }
    hints = {"pay_period_hint": "month", "currency_hint": "INR"}
    assert annual_pay(row, hints, "USD")[0] == value * factor
    assert annual_pay(row | {"salary_source": "none"}, hints, "USD")[0] is None
    assert annual_pay(row | {"salary_is_predicted": "1"}, hints, "USD")[0] is None
    assert annual_pay(row | {"salary_max": 1e12}, hints, "USD")[1] == "unparseable"


def test_static_fx_and_tied_iqr(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FX_USD_INR", raising=False)
    notes = []
    currency, rate = conversion("USD", "INR", notes)
    assert currency == "INR" and rate > 0 and "static" in notes[0]
    rows = [{"annual_pay": x, "pay_status": "annual"} for x in (5, 5, 5, 5, 20)]
    band, used = pay_band(rows, currency)
    assert band["median"] == 5 and used == 4 and rows[-1]["pay_status"] == "outlier"
    assert pay_band([], currency) == (None, 0)


def test_demand_and_skill_evidence() -> None:
    rows = [
        {
            "id": str(i),
            "company": c,
            "age_days": a,
            "skills": ["Kubernetes", "Kubernetes"] if i < 2 else [],
        }
        for i, (c, a) in enumerate(zip(["A", "A", "B", "C", "D"], [0, 7, 14, 30, None]))
    ]
    result = demand(rows)
    assert result["recent_pct"] == {"7": 40, "14": 60, "30": 80}
    assert result["top_three_pct"] == 80 and result["median_age"] == 10.5
    assert result["recent_ids"]["7"] == ["0", "1"]
    assert age_days("2026-12-11T23:00:00", date(2026, 12, 12)) == 1
    skills, breadth = skill_counts(rows)
    assert [skill_name(s) for s in ("k8s", "kubernetes", "kubernetess")] == ["Kubernetes"] * 3
    assert skills[0] == {
        "name": "Kubernetes",
        "count": 2,
        "share_pct": 40,
        "example_posting_ids": ["0", "1"],
    }
    assert breadth == 1
