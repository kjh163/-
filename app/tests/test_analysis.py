"""科研分析流水线：不改原始数据、交叉验证、不确定度。"""

from pathlib import Path

import numpy as np
import pytest

from analysis.pipeline import analyze_waveform
from analysis.preprocess import hampel_flags
from core.measurements import detect_extrema, read_waveform

COLLECT = Path(__file__).resolve().parents[1] / "collect"
DEMO = COLLECT / "7-60s-30t-1.5khz-20v.csv"


def test_raw_arrays_are_not_mutated():
    d, p, _ = read_waveform(DEMO)
    d0, p0 = list(d), list(p)
    analyze_waveform(d, p, freq_hz=1500, temp_c=30)
    assert d == d0 and p == p0


def test_demo_csv_finds_standing_wave_period():
    d, p, _ = read_waveform(DEMO)
    result = analyze_waveform(d, p, freq_hz=1500, temp_c=30, origin_mm=60)
    assert result["raw_unchanged"] is True
    assert len(result["valleys"]) >= 4
    teaching = result["methods"]["teaching"]
    assert teaching is not None
    # 教学四点法应接近原表：83.5, 205.0, 325.9, 447.5 mm
    pts_mm = [x * 10 + 60 for x in teaching["points_cm"]]
    assert pts_mm[0] == pytest.approx(83.5, abs=1.5)
    assert pts_mm[1] == pytest.approx(205.0, abs=1.5)
    assert result["wavelength_cm"] == pytest.approx(24.3, abs=1.2)
    assert result["v_meas_mps"] == pytest.approx(364, abs=15)
    assert result["speed_uncertainty"]["u_mps"] > 0
    assert result["quality"]["score"] >= 55
    # 理论值只作对照
    assert result["theory"]["v_mps"] == pytest.approx(349.48, abs=0.02)


def test_cross_methods_agree_on_clean_cosine():
    freq = 2000.0
    temp = 30.0
    v = 331.3 + 0.606 * temp
    wavelength_cm = v * 100 / freq
    half = wavelength_cm / 2
    x = np.linspace(0, 42, 220)
    y = 75 + 12 * np.cos(2 * np.pi * x / half)
    result = analyze_waveform(x, y, freq_hz=freq, temp_c=temp)
    assert result["consensus"]["relative_spread"] < 0.05
    assert result["wavelength_cm"] == pytest.approx(wavelength_cm, rel=0.03)
    assert result["methods"]["fft"]["wavelength_cm"] == pytest.approx(wavelength_cm, rel=0.06)


def test_hampel_flags_isolated_spike_without_changing_input():
    y = np.array([70.0, 70.2, 70.1, 92.0, 70.0, 69.8, 70.1])
    flags = hampel_flags(y)
    assert flags[3]
    assert y[3] == 92.0
    valley = np.array([80.0, 79.5, 70.0, 79.8, 80.1, 80.0, 79.9])
    assert not hampel_flags(valley)[2]


def test_original_teaching_detector_still_available():
    d, p, _ = read_waveform(DEMO)
    lows, highs = detect_extrema(d, p)
    assert len(lows) >= 4
    assert lows[0][0] * 10 + 60 == pytest.approx(83.5, abs=0.2)


def test_trailing_incomplete_valley_is_rejected_not_counted():
    path = COLLECT / "22-120s-35t-2khz-20v.csv"
    d, p, _ = read_waveform(path)
    old_lows, _ = detect_extrema(d, p)
    result = analyze_waveform(d, p, freq_hz=2000, temp_c=35, origin_mm=60)
    assert len(old_lows) == 6
    assert len(result["valleys"]) == 5
    rejected = result["detection"]["rejected_trailing"]
    assert any(item["kind"] == "valley" and item["x_cm"] * 10 + 60 == pytest.approx(470.5, abs=1.5)
               for item in rejected)
    spacings = np.diff([v["x_cm"] for v in result["valleys"]])
    assert np.min(spacings) > 6.0
    assert any("剔除" in reason for reason in result["quality"]["reasons"])
    assert result["raw_unchanged"] is True
