from decimal import Decimal as D

import pytest

from doppia import chartdata as cd

TOTALS = ["Category", "Total", "Count"]
PREFIX = "— "


def test_totals_leave_out_summary_rows():
    rows = [["Food", D(-30), 2], ["Pay", D(100), 1], ["Nil", D(0), 2], ["— Net", D(70), ""]]
    bars = cd.chart_data(cd.BAR, TOTALS, rows, PREFIX)
    assert [(s.name, s.total) for s in bars.series] == [("Food", -30), ("Pay", 100)]
    assert [(s.name, s.total) for s in cd.chart_data(cd.PIE_EXPENSES, TOTALS, rows, PREFIX).series] == [("Food", 30)]
    assert [(s.name, s.total) for s in cd.chart_data(cd.PIE_INCOME, TOTALS, rows, PREFIX).series] == [("Pay", 100)]


@pytest.mark.parametrize("kind", [cd.BAR, cd.PIE_EXPENSES, cd.PIE_INCOME])
def test_folding_keeps_the_totals(kind):
    rows = [[f"c{i}", D(i if i % 2 else -i), 1] for i in range(1, 60)]
    series = cd.chart_data(kind, TOTALS, rows, PREFIX).series
    expected = {cd.BAR: sum(r[1] for r in rows), cd.PIE_EXPENSES: 870, cd.PIE_INCOME: 900}[kind]
    assert sum(s.total for s in series) == expected
    assert len(series) == (cd.MAX_BARS if kind == cd.BAR else cd.MAX_SLICES)
    others = [s.name for s in series if s.is_other]
    assert len(others) == (2 if kind == cd.BAR else 1)
    assert all("expenses" in n for n in others) or kind != cd.PIE_EXPENSES


def test_missing_months_are_filled_in():
    headers = ["Category", "2025-11", "2026-02", "Total"]
    data = cd.chart_data(cd.LINE, headers, [["Food", D(-1), D(-2), D(-3)]], PREFIX)
    assert data.labels == ["2025-11", "2025-12", "2026-01", "2026-02"]
    assert data.series[0].values == [-1, 0, 0, -2]
    data = cd.chart_data(cd.BAR, ["Month", "Income", "Expense", "Net"], [["2025-11", D(5), D(-2), D(3)], ["2026-01", D(1), D(0), D(1)]], PREFIX)
    assert [s.values for s in data.series] == [[5, 0, 1], [-2, 0, 0], [3, 0, 1]]


def test_stack_extent_and_net():
    rows = [["2026-01", D(5), D(-2), D(3)]]
    data = cd.chart_data(cd.STACKED, ["Month", "Income", "Expense", "Net"], rows, PREFIX)
    assert [s.name for s in data.series] == ["Income", "Expense"]
    stack = cd.ChartData(cd.STACKED, ["2026-01"], [cd.Series(n, [D(v)]) for n, v in (("a", 5), ("b", 6), ("c", -2))])
    assert cd.extent(stack) == (-2, 11)


def test_empty_reports():
    for headers in (TOTALS, ["Category", "Total"], ["Month", "Income", "Expense", "Net"]):
        for kind in cd.available_kinds(headers)[1:]:
            assert cd.chart_data(kind, headers, [], PREFIX).series == []


@pytest.mark.parametrize("lo, hi", [(-6135.77, 4920), (0, 0), (0, 0.35), (-100, 0), (0, 1e6)])
def test_nice_ticks_cover_the_range(lo, hi):
    ticks = cd.nice_ticks(lo, hi)
    assert ticks[0] <= lo and ticks[-1] >= hi and 2 <= len(ticks) <= 9
    assert cd.tick_label(-2000, 1000) == "-$2,000"
