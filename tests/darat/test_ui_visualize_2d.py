"""
[IT-GUI-10..13] Offscreen PySide6 & Matplotlib tests for 2D XY Radar visualization and VisualizePage.
"""

import matplotlib.pyplot as plt
import pytest

from darat.localization import ssl_registry
from darat.ui.pages.visualize_page import VisualizePage
from darat.ui.widgets.radar_2d_widget import Radar2DWidget, _calc_clock_bearing
from darat.visualize_results import parse_results_file, visualize_2d_xy

pytestmark = pytest.mark.gui


@pytest.mark.parametrize(
    "x,y,expected_clock,expected_deg",
    [
        (0.0, 5.0, "12:00", 0.0),
        (5.0, 0.0, "03:00", 90.0),
        (0.0, -5.0, "06:00", 180.0),
        (-5.0, 0.0, "09:00", 270.0),
    ],
)
def test_when_xy_coordinates_given_then_calc_clock_bearing_returns_compass_clock(
    x, y, expected_clock, expected_deg
):
    """IT-GUI-10: Cartesian (X, Y) coordinates convert to North-up clock face and azimuth degrees."""
    clock, deg = _calc_clock_bearing(x, y)
    assert clock == expected_clock
    assert deg == pytest.approx(expected_deg, abs=0.1)


def test_when_sample_results_plotted_2d_then_returns_matplotlib_figure(fixtures_dir):
    """IT-GUI-11: Standalone 2D Matplotlib plotter renders parsed results fixture without error."""
    events, mic_positions = parse_results_file(str(fixtures_dir / "sample_results.txt"))
    assert len(events) > 0

    fig = visualize_2d_xy(events, "sample_results.txt", mic_positions)
    assert fig is not None
    plt.close(fig)


def test_when_radar_2d_widget_operated_then_supports_fit_zoom_highlight_and_clear(qapp, fixtures_dir):
    """IT-GUI-12: Radar2DWidget lifecycle handles data loading, auto-fit, zoom, highlight, and clear."""
    events, mic_positions = parse_results_file(str(fixtures_dir / "sample_results.txt"))
    radar = Radar2DWidget()

    radar.set_data(events, mic_positions)
    assert len(radar.canvas._events) > 0

    radar.auto_fit()
    initial_range = radar.canvas.get_range()
    assert initial_range > 0.0

    radar._zoom_in()
    assert radar.canvas.get_range() <= initial_range
    radar._zoom_out()
    assert radar.canvas.get_range() >= initial_range - 2.5

    radar.highlight_event(1)
    assert radar.canvas._highlighted_event_num == 1

    radar.clear()
    assert len(radar.canvas._events) == 0


def test_when_visualize_page_renders_results_then_populates_6col_table_and_syncs_radar(qapp, fixtures_dir):
    """IT-GUI-13: VisualizePage populates 6-column 2D table, valid/failed badges, and radar highlight."""
    ssl_registry.initialize()
    sample_results_path = str(fixtures_dir / "sample_results.txt")
    page = VisualizePage(working_dir=str(fixtures_dir))

    page.highlight_file(sample_results_path)
    assert page._get_selected_path() is not None

    page._visualize_selected()

    assert page._chip_total.text() != "TOTAL: --"
    assert page._chip_valid.text() != "VALID: --"
    assert page._table.columnCount() == 6
    assert page._table.rowCount() > 0

    headers = [page._table.horizontalHeaderItem(i).text() for i in range(6)]
    assert headers == ["Event", "X (m)", "Y (m)", "Miss Dist (m)", "Bearing", "Status"]
    for r in range(page._table.rowCount()):
        assert page._table.item(r, 5).text() in ("VALID", "FAILED")

    page._table.selectRow(0)
    assert page._radar.canvas._highlighted_event_num is not None
