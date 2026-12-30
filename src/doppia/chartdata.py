"""Turn a report (headers and rows, as in export.py) into the labels and series of a chart.

Amounts keep their sign, so spending is plotted below zero, except in the pies.
"""

import math
from dataclasses import dataclass
from decimal import Decimal

NONE, BAR, STACKED, LINE, PIE_EXPENSES, PIE_INCOME = KINDS = (
    "None",
    "Bar",
    "Stacked bar",
    "Line",
    "Pie – expenses",
    "Pie – income",
)
MAX_SERIES = 8  # as many colors as can be told apart
MAX_SLICES = 6
MAX_BARS = 14  # categories in a one-color bar chart
ZERO = Decimal("0")


@dataclass
class Series:
    name: str
    values: list
    is_other: bool = False  # the sum of the categories too small to show

    @property
    def total(self):
        return sum(self.values, ZERO)

    @property
    def size(self):
        """How much is going on, even in a category whose months cancel out."""
        return sum((abs(v) for v in self.values), ZERO)


@dataclass
class ChartData:
    kind: str
    labels: list  # months, or [] when each series is one category's total
    series: list
    by_category: bool = True  # else the series are Income, Expense and Net


def available_kinds(headers):
    """The charts that make sense for a report, recognized by its headers."""
    if headers[0] == "Month":
        return (NONE, BAR, STACKED, LINE)  # a pie of income and expense isn't parts of a whole
    if headers[-1] == "Count":
        return (NONE, BAR, PIE_EXPENSES, PIE_INCOME)  # nothing over time to stack or connect
    return KINDS


def months_between(first, last):
    """Every YYYY-MM from first to last, so months without transactions still take up space."""
    lo, hi = (int(m[:4]) * 12 + int(m[5:]) - 1 for m in (first, last))
    return [f"{i // 12:04d}-{i % 12 + 1:02d}" for i in range(lo, hi + 1)]


def fold(series, limit):
    """The largest series, largest first, with the rest summed so that at most `limit` remain.
    The rest are split into expenses and income, which would otherwise hide each other."""
    series = sorted(series, key=lambda s: s.size, reverse=True)
    if len(series) <= limit:
        return series
    for keep in (limit - 1, limit - 2):
        rest = series[keep:]
        groups = [
            ("expenses", [s for s in rest if s.total < 0]),
            ("income", [s for s in rest if s.total >= 0]),
        ]
        others = [
            Series(f"({len(g)} other {name})", [sum(vals, ZERO) for vals in zip(*(s.values for s in g))], True)
            for name, g in groups
            if g
        ]
        if keep + len(others) <= limit:
            break
    return series[:keep] + others


def chart_data(kind, headers, rows, total_prefix):
    """The data for one kind of chart. `series` is empty if there is nothing to plot."""
    if headers[0] == "Month":
        by_month = {row[0]: row[1:] for row in rows}
        labels = months_between(min(by_month), max(by_month)) if by_month else []
        names = headers[1:]
        if kind == STACKED:
            names = [n for n in names if n != "Net"]  # already the sum of the other two
        series = [Series(n, [by_month[m][i] if m in by_month else ZERO for m in labels]) for i, n in enumerate(names)]
        return ChartData(kind, labels, series if labels else [], by_category=False)

    rows = [row for row in rows if not row[0].startswith(total_prefix)]
    total_col = headers.index("Total")
    if kind in (PIE_EXPENSES, PIE_INCOME) or headers[-1] == "Count":
        series = [Series(row[0], [row[total_col]]) for row in rows if row[total_col]]
        if kind == BAR:
            return ChartData(kind, [], sorted(fold(series, MAX_BARS), key=lambda s: s.total))
        # A pie shows parts of a whole, so it can't mix income and expenses.
        series = fold([s for s in series if (s.total < 0) == (kind == PIE_EXPENSES)], MAX_SLICES)
        return ChartData(kind, [], [Series(s.name, [abs(s.total)], s.is_other) for s in series])

    months = headers[1:total_col]
    labels = months_between(months[0], months[-1]) if months else []
    series = []
    for row in rows:
        amounts = dict(zip(months, row[1:]))
        series.append(Series(row[0], [amounts.get(m, ZERO) for m in labels]))
    return ChartData(kind, labels, fold([s for s in series if s.size], MAX_SERIES))


def extent(data):
    """(lowest, highest) value to be drawn, always including zero."""
    if data.kind == STACKED:  # expenses pile up below zero and income above it
        columns = list(zip(*(s.values for s in data.series)))
        lows = [sum((v for v in col if v < 0), ZERO) for col in columns]
        highs = [sum((v for v in col if v > 0), ZERO) for col in columns]
    else:
        lows = highs = [v for s in data.series for v in s.values]
    return min([ZERO, *lows]), max([ZERO, *highs])


def nice_ticks(lo, hi, count=6):
    """About `count` evenly spaced round numbers that cover lo to hi."""
    lo, hi = float(lo), float(hi)
    if hi <= lo:
        hi = lo + 1
    raw = (hi - lo) / count
    power = 10 ** math.floor(math.log10(raw))
    step = next(m * power for m in (1, 2, 5, 10) if m * power >= raw * 0.999)
    return [i * step for i in range(math.floor(lo / step + 1e-9), math.ceil(hi / step - 1e-9) + 1)]


def tick_label(value, step):
    decimals = 2 if step < 1 else 0
    return f"{'-' if value < 0 else ''}${abs(value):,.{decimals}f}"
