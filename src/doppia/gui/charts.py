"""Draws the ChartData of a report with Qt Charts."""

import html
import math

from PySide6.QtCharts import (
    QBarSeries,
    QBarSet,
    QCategoryAxis,
    QChart,
    QChartView,
    QHorizontalBarSeries,
    QLineSeries,
    QPieSeries,
    QStackedBarSeries,
)
from PySide6.QtCore import QMargins, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter, QPen
from PySide6.QtWidgets import QApplication, QGraphicsLineItem, QGraphicsSimpleTextItem, QToolTip

from ..chartdata import BAR, LINE, PIE_EXPENSES, PIE_INCOME, STACKED, extent, nice_ticks, tick_label
from .models import money

# Series colors, in an order that keeps neighbors distinct for color-blind viewers too.
LIGHT = {
    "surface": "#ffffff",
    "ink": "#191919",
    "axis_ink": "#666666",
    "grid": "#e7e7e7",
    "baseline": "#c2c2c2",
    "others": ("#8c8c8c", "#b8b8b8"),
    "series": ("#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"),
}
DARK = {
    "surface": "#191919",
    "ink": "#efefef",
    "axis_ink": "#9c9c9c",
    "grid": "#303030",
    "baseline": "#474747",
    "others": ("#8c8c8c", "#646464"),
    "series": ("#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"),
}
MAX_BAR_PX = 24
MIN_HEIGHT = 180
MAX_NAME_CHARS = 45  # longer category names are shortened beside their bars
MIN_GAPPED_BAR_PX = 4  # thinner bars touch, since a gap would leave nothing of them
MARKER_MONTHS = 36  # with more months than this, dots on the lines would run together


class ColorSlots:
    """Remembers which color each category has, so filtering a report doesn't recolor the rest."""

    def __init__(self):
        self.slots = {}

    def assign(self, names):
        """Give each name a color slot. Slots of names no longer shown are reused last."""
        size = len(LIGHT["series"])
        for name in names:
            if name in self.slots:
                continue
            free = [i for i in range(size) if i not in self.slots.values()]
            if not free:
                stale = next(n for n in self.slots if n not in names)
                free = [self.slots.pop(stale)]
            self.slots[name] = free[0]
        return {n: self.slots[n] for n in names}


class ChartView(QChartView):
    """One chart, with the values under the mouse in a tooltip."""

    def __init__(self, parent=None, slots=None):
        super().__init__(parent)
        self.slots = slots or ColorSlots()
        self.data = None
        self.setRenderHint(QPainter.Antialiasing)
        self.setMouseTracking(True)
        self.setMinimumHeight(MIN_HEIGHT)

    def show_data(self, data, title, dark=None):
        """Draw `data`. `dark` defaults to matching the app's own colors."""
        if dark is None:
            dark = self.palette().window().color().lightness() < 128
        self.colors = DARK if dark else LIGHT
        self.data = data
        self.bars = self.bar_axis = None
        self.first_series = None
        self.side_labels = self.bottom_labels = ()
        self.setMinimumHeight(MIN_HEIGHT)
        old, chart = self.chart(), QChart()
        self.setBackgroundBrush(QColor(self.colors["surface"]))
        chart.setBackgroundVisible(False)
        chart.setMargins(QMargins(8, 4, 24, 4))
        font = QFont(QApplication.font())
        chart.legend().setFont(font)
        chart.legend().setLabelColor(QColor(self.colors["axis_ink"]))
        font.setBold(True)
        chart.setTitleFont(font)
        chart.setTitleBrush(QColor(self.colors["ink"]))
        chart.setTitle(html.escape(title if data.series else f"{title}: nothing to chart"))
        # Lines on top of the plot: zero, and the month under the mouse in a line chart.
        self.zero_line = QGraphicsLineItem(chart)
        self.zero_line.setPen(QPen(QColor(self.colors["baseline"]), 1))
        self.zero_line.setZValue(20)
        self.cursor_line = QGraphicsLineItem(chart)
        self.cursor_line.setPen(QPen(QColor(self.colors["axis_ink"]), 1))
        self.zero_line.hide()
        self.cursor_line.hide()
        self.setChart(chart)
        if old is not None:
            old.deleteLater()
        if not data.series:
            chart.legend().hide()
        elif data.kind in (PIE_EXPENSES, PIE_INCOME):
            self.draw_pie()
        elif not data.labels:
            self.draw_category_bars()
        else:
            self.draw_months()
        chart.plotAreaChanged.connect(self.fit_plot)
        self.fit_plot()

    def series_colors(self):
        """[(series, color)] in color order, which is the order that keeps neighbors distinct."""
        shown = [s for s in self.data.series if not s.is_other]
        slots = (self.slots if self.data.by_category else ColorSlots()).assign([s.name for s in shown])
        shown.sort(key=lambda s: slots[s.name])
        others = [s for s in self.data.series if s.is_other]
        return [(s, QColor(self.colors["series"][slots[s.name]])) for s in shown] + [
            (s, QColor(c)) for s, c in zip(others, self.colors["others"])
        ]

    # ------------------------------------------------------------------ drawing

    def style_axis(self, axis, grid):
        axis.setLabelsVisible(False)  # see write_labels()
        axis.setLinePen(QPen(QColor(self.colors["grid"]), 1))
        axis.setGridLinePen(QPen(QColor(self.colors["grid"]), 1))
        axis.setGridLineVisible(grid)

    def value_axis(self):
        """An axis with grid lines at round amounts, and its labels."""
        ticks = nice_ticks(*extent(self.data))
        axis = QCategoryAxis()
        axis.setLabelsPosition(QCategoryAxis.AxisLabelsPositionOnValue)
        axis.setStartValue(ticks[0] - 1)
        labels = [(v, tick_label(v, ticks[1] - ticks[0])) for v in ticks]
        for v, text in labels:
            axis.append(text, v)
        axis.setRange(ticks[0], ticks[-1])
        self.style_axis(axis, grid=True)
        return axis, labels

    def make_bar_set(self, name, values, color):
        bar_set = QBarSet(name)
        bar_set.append([float(v) for v in values])
        bar_set.setColor(color)
        return bar_set

    def draw_category_bars(self):
        """Categories down the side, where long names fit. One color: the names identify them."""
        chart = self.chart()
        chart.legend().hide()
        shown = list(reversed(self.data.series))  # Qt draws upward from the bottom
        self.bars = QHorizontalBarSeries()
        self.bars.append(self.make_bar_set("Total", [s.total for s in shown], QColor(self.colors["series"][0])))
        chart.addSeries(self.bars)
        self.bar_axis = QCategoryAxis()
        self.bar_axis.setRange(-0.5, len(shown) - 0.5)
        self.style_axis(self.bar_axis, grid=False)
        amounts, amount_labels = self.value_axis()
        self.write_labels([(i, s.name) for i, s in enumerate(shown)], amount_labels)
        # Room for every name, plus the title and bottom axis.
        self.setMinimumHeight(max(MIN_HEIGHT, (len(shown) + 5) * QFontMetrics(QApplication.font()).height()))
        chart.addAxis(self.bar_axis, Qt.AlignLeft)
        chart.addAxis(amounts, Qt.AlignBottom)
        self.bars.attachAxis(self.bar_axis)
        self.bars.attachAxis(amounts)
        self.first_series = self.bars

    def write_labels(self, side, bottom):
        """Label the axes. Each argument is a list of (value on the axis, text). fit_plot() puts
        the labels in place, skipping some if they don't all fit.

        Qt's own axis labels won't do: it cuts them down to "..." unless there's room to spare."""
        font = QApplication.font()
        fm = QFontMetrics(font)

        def items(labels):
            out = []
            for value, text in labels:
                item = QGraphicsSimpleTextItem(
                    fm.elidedText(text, Qt.ElideMiddle, MAX_NAME_CHARS * fm.averageCharWidth()), self.chart()
                )
                item.setFont(font)
                item.setBrush(QColor(self.colors["axis_ink"]))
                out.append((value, item))
            return out

        self.side_labels, self.bottom_labels = items(side), items(bottom)
        widest = max(item.boundingRect().width() for _, item in self.side_labels)
        last = self.bottom_labels[-1][1].boundingRect().width()
        self.chart().setMargins(QMargins(round(widest) + 16, 4, round(last / 2) + 8, fm.height() + 12))

    @staticmethod
    def show_every(labels, step):
        """Show every step-th label, counting from the one at zero."""
        zero = next(i for i, (value, _) in enumerate(labels) if value == 0)
        for i, (_, item) in enumerate(labels):
            item.setVisible((i - zero) % step == 0)

    def place_labels(self):
        area = self.chart().plotArea()
        for value, item in self.side_labels:
            box = item.boundingRect()
            y = self.chart().mapToPosition(QPointF(0, value), self.first_series).y()
            item.setPos(area.left() - box.width() - 8, y - box.height() / 2)
        for value, item in self.bottom_labels:
            x = self.chart().mapToPosition(QPointF(value, 0), self.first_series).x()
            item.setPos(x - item.boundingRect().width() / 2, area.bottom() + 6)

    def draw_months(self):
        chart = self.chart()
        chart.legend().setAlignment(Qt.AlignRight)
        plotted = []
        if self.data.kind == LINE:
            for s, color in self.series_colors():
                line = QLineSeries()
                line.setName(s.name)
                line.append([QPointF(i, float(v)) for i, v in enumerate(s.values)])
                line.setPen(QPen(color, 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                if len(self.data.labels) <= MARKER_MONTHS:
                    line.setMarkerSize(5)
                    line.setPointsVisible(True)
                plotted.append(line)
        else:
            self.bars = QStackedBarSeries() if self.data.kind == STACKED else QBarSeries()
            for s, color in self.series_colors():
                self.bars.append(self.make_bar_set(s.name, s.values, color))
            plotted.append(self.bars)
        months = QCategoryAxis()
        months.setRange(-0.5, len(self.data.labels) - 0.5)
        self.style_axis(months, grid=False)
        amounts, amount_labels = self.value_axis()
        self.write_labels(amount_labels, list(enumerate(self.data.labels)))
        chart.addAxis(months, Qt.AlignBottom)
        chart.addAxis(amounts, Qt.AlignLeft)
        for series in plotted:
            chart.addSeries(series)
            series.attachAxis(months)
            series.attachAxis(amounts)
            if self.data.kind == LINE:  # otherwise outlined in black
                for marker in chart.legend().markers(series):
                    marker.setPen(series.pen())
        self.first_series = plotted[0]

    def draw_pie(self):
        chart = self.chart()
        chart.legend().setAlignment(Qt.AlignRight)
        pie = QPieSeries()
        whole = sum(s.total for s in self.data.series)
        for s, color in sorted(self.series_colors(), key=lambda sc: (sc[0].is_other, -sc[0].total)):
            piece = pie.append(f"{s.name} ({s.total / whole:.0%})", float(s.total))
            piece.setBrush(color)
            piece.setPen(QPen(QColor(self.colors["surface"]), 2))
            text = f"{html.escape(s.name)}<br><b>{money(s.total)}</b> ({s.total / whole:.1%})"
            piece.hovered.connect(lambda on, text=text: self.show_tip(text if on else ""))
        pie.setPieSize(0.9)
        chart.addSeries(pie)

    def fit_plot(self, *_):
        """Adjust what depends on the plot's size in pixels: the bars, month labels and zero line."""
        area = self.chart().plotArea()
        if self.first_series is None or area.width() <= 0 or area.height() <= 0:
            return
        horizontal = self.bar_axis is not None
        count = len(self.data.series) if horizontal else len(self.data.labels)
        slot = (area.height() if horizontal else area.width()) / count
        if self.bars is not None:
            side_by_side = len(self.data.series) if self.data.kind == BAR and not horizontal else 1
            width = min(0.8, MAX_BAR_PX * side_by_side / slot)
            self.bars.setBarWidth(width)
            gap = width * slot / side_by_side >= MIN_GAPPED_BAR_PX
            for bar_set in self.bars.barSets():
                bar_set.setPen(QPen(QColor(self.colors["surface"]), 1) if gap else QPen(Qt.NoPen))
        room = area.height() / (len(self.side_labels) - 1) if len(self.side_labels) > 1 else area.height()
        height = self.side_labels[0][1].boundingRect().height()
        self.show_every(self.side_labels, 1 if horizontal else math.ceil(height / room))
        widest = max(item.boundingRect().width() for _, item in self.bottom_labels) + 16
        if horizontal:
            step = math.ceil(widest * (len(self.bottom_labels) - 1) / area.width())
        else:  # months: by the quarter, half year, or whole years
            step = next((n for n in (1, 2, 3, 6) if n * slot >= widest), 12 * math.ceil(widest / slot / 12))
        self.show_every(self.bottom_labels, step)
        self.place_labels()
        zero = self.chart().mapToPosition(QPointF(0, 0), self.first_series)
        if horizontal:
            self.zero_line.setLine(zero.x(), area.top(), zero.x(), area.bottom())
        else:
            self.zero_line.setLine(area.left(), zero.y(), area.right(), zero.y())
        self.zero_line.show()

    # ------------------------------------------------------------------ tooltip

    def show_tip(self, text):
        if text:
            QToolTip.showText(self.cursor().pos(), text, self)
        else:
            QToolTip.hideText()

    def index_at(self, pos):
        """The month or category whose part of the plot is under the mouse, or None."""
        point = self.chart().mapFromScene(self.mapToScene(pos))
        area = self.chart().plotArea()
        if self.first_series is None or not area.contains(point):
            return None
        if self.bar_axis is not None:
            count = len(self.data.series)
            index = int((point.y() - area.top()) * count / area.height())
        else:
            count = len(self.data.labels)
            index = int((point.x() - area.left()) * count / area.width())
        return min(index, count - 1)

    def tip_text(self, index):
        if self.bar_axis is not None:
            s = self.data.series[index]
            return f"{html.escape(s.name)}<br><b>{money(s.total, signed=True)}</b>"
        rows = "".join(
            f'<tr><td><span style="color:{color.name()}">■</span> {html.escape(s.name)}&nbsp;&nbsp;</td>'
            f'<td align="right">{money(s.values[index], signed=True)}</td></tr>'
            for s, color in self.series_colors()
            if s.values[index]
        )
        return f"<b>{self.data.labels[index]}</b><table>{rows}</table>"

    def mouseMoveEvent(self, ev):
        super().mouseMoveEvent(ev)
        if self.first_series is None:
            return  # empty, or a pie, whose slices report the mouse themselves
        index = self.index_at(ev.position().toPoint())
        self.show_tip("" if index is None else self.tip_text(index))
        if self.data.kind == LINE:
            self.cursor_line.setVisible(index is not None)
            if index is not None:
                area = self.chart().plotArea()
                x = self.chart().mapToPosition(QPointF(index, 0), self.first_series).x()
                self.cursor_line.setLine(x, area.top(), x, area.bottom())

    def leaveEvent(self, ev):
        super().leaveEvent(ev)
        self.cursor_line.hide()


def chart_image(data, title, slots, width=1000, height=560, scale=3):
    """The chart as a QImage for saving: always in light colors, with the same series colors."""
    view = ChartView(slots=slots)
    view.setAttribute(Qt.WA_DontShowOnScreen)
    view.setFrameShape(QChartView.NoFrame)
    view.resize(width, height)
    view.show_data(data, title, dark=False)
    view.show()
    width, height = view.width(), view.height()  # a large font may need more height
    QApplication.sendPostedEvents()  # lay the chart out at its final size
    image = QImage(view.size() * scale, QImage.Format_RGB32)
    image.setDevicePixelRatio(scale)
    painter = QPainter(image)
    view.render(painter, QRectF(0, 0, width, height))
    painter.end()
    view.close()
    view.deleteLater()
    return image
