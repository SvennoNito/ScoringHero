import importlib.util
import os
from pathlib import Path

import pytest

pytest.importorskip("reportlab")
pytest.importorskip("edfio")

SCRIPT = Path(__file__).resolve().parents[1] / "export" / "generate_sleep_report.py"


@pytest.fixture(scope="module")
def report():
    spec = importlib.util.spec_from_file_location("generate_sleep_report", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _stats(report, digits):
    stages = [{"digit": d} for d in digits]
    opts = {"sleep_stats": True, "stage_distribution": True}
    return report.calculate_sleep_statistics(stages, 60, opts)


def test_inconclusive_is_neither_sleep_nor_wake_but_counts_in_total(report):
    # 2 wake, 2 N2, 2 inconclusive, 2 unscored -> scored = 6
    out = _stats(report, [1, 1, -2, -2, 2, 2, None, None])
    assert "Total Sleep Time (TST):        2.0 min" in out
    assert "Total Recording Time (TRT):    6.0 min" in out
    assert "Sleep Efficiency:              33.3%" in out
    assert "Wake:                          2.0 min (0.0 h) - 33.3%" in out
    assert "N2:                            2.0 min (0.0 h) - 33.3%" in out


def test_paths_from_prefix_strips_checked_suffix(report):
    edf_path, output_path, report_name = report._paths_from_prefix(
        "/json/sub-hpmam003_ses-S1_task-sleep_Checked"
    )
    assert edf_path == os.path.join(report.EDF_DIR, "sub-hpmam003_ses-S1_task-sleep_filtered.edf")
    assert output_path == os.path.join(report.OUTPUT_DIR, "sub-hpmam003_ses-S1_task-sleep.pdf")
    assert report_name == "sub-hpmam003_ses-S1"


def test_recording_prefixes_dedup_scoring_and_legacy(report, tmp_path):
    (tmp_path / "rec1.scoring.json").write_text("[[], []]")
    (tmp_path / "rec2.json").write_text("[[], []]")
    (tmp_path / "rec1.json").write_text("[[], []]")  # legacy alongside scoring.json: same recording

    prefixes = report._recording_prefixes_in(str(tmp_path))

    assert prefixes == sorted([str(tmp_path / "rec1"), str(tmp_path / "rec2")])


def test_main_single_file_finds_scoring_json(report, tmp_path, monkeypatch):
    (tmp_path / "rec.scoring.json").write_text("[[], []]")
    seen = {}
    monkeypatch.setattr(report, "_paths_from_prefix", lambda prefix: ("edf", "out.pdf", "name"))
    monkeypatch.setattr(report, "process_file", lambda edf, scoring, out, name: seen.update(scoring=scoring))

    report.main(["--recording", str(tmp_path / "rec")])

    assert seen["scoring"] == str(tmp_path / "rec.scoring.json")


def test_main_single_file_falls_back_to_legacy_json(report, tmp_path, monkeypatch):
    (tmp_path / "rec.json").write_text("[[], []]")
    seen = {}
    monkeypatch.setattr(report, "_paths_from_prefix", lambda prefix: ("edf", "out.pdf", "name"))
    monkeypatch.setattr(report, "process_file", lambda edf, scoring, out, name: seen.update(scoring=scoring))

    report.main(["--recording", str(tmp_path / "rec")])

    assert seen["scoring"] == str(tmp_path / "rec.json")


def test_main_single_file_raises_when_no_scoring_found(report, tmp_path):
    with pytest.raises(FileNotFoundError):
        report.main(["--recording", str(tmp_path / "missing")])
