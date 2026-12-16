"""
Tests for spec_echem.experiment — segment list construction and single-segment
runs through the fake spectrometer. No Qt, no hardware.
"""
import numpy as np
import pytest

from spec_echem.settings import DEFAULT_SETTINGS
from spec_echem.experiment import build_segments, n_doping_cycles, run_one_segment, Segment
from spec_echem.data import (
    DATA_TYPE_CV, DATA_TYPE_DOPING, DATA_TYPE_DEDOPING, DATA_TYPE_PREDEDOPING,
    EchemData,
)
from spec_echem.fakes import FakeSpectrometer


def settings(**overrides):
    s = DEFAULT_SETTINGS.copy()
    s.update(overrides)
    return s


# --- n_doping_cycles ---

def test_doping_cycle_count_default():
    # start 0.2, end 0.8, step 0.1 -> 7 potentials
    assert n_doping_cycles(DEFAULT_SETTINGS) == 7


def test_doping_cycle_count_single():
    assert n_doping_cycles(settings(doping_potential_start=0.5,
                                    doping_potential_end=0.5,
                                    doping_potential_step=0.1)) == 1


def test_the_ladder_never_passes_its_end():
    """Found on the bench: start 0.05, end 0.2, step 0.1 rounded 1.5 to 2 and ran a
    third step at +0.25 V -- past the end the user set."""
    s = settings(doping_potential_start=0.05, doping_potential_end=0.2,
                 doping_potential_step=0.1)
    assert n_doping_cycles(s) == 2
    top = 0.05 + (n_doping_cycles(s) - 1) * 0.1
    assert top <= 0.2


@pytest.mark.parametrize("start, end, step, expected", [
    (0.2, 0.7, 0.1, 6),      # (0.7-0.2)/0.1 = 4.999999999999999 in binary
    (0.2, 0.8, 0.1, 7),
    (0.1, 0.2, 0.05, 3),
    (0.0, 0.29, 0.1, 3),     # 0.0, 0.1, 0.2 -- 0.3 would pass 0.29
    (0.7, 0.2, -0.1, 6),     # a descending ladder
    (0.2, 0.25, 0.1, 1),
])
def test_the_ladder_keeps_an_exact_end_and_rounds_down_otherwise(start, end, step,
                                                                 expected):
    s = settings(doping_potential_start=start, doping_potential_end=end,
                 doping_potential_step=step)
    n = n_doping_cycles(s)
    assert n == expected
    last = start + (n - 1) * step
    assert (last <= end + 1e-9) if step > 0 else (last >= end - 1e-9)


def test_doping_cycle_count_zero_step():
    assert n_doping_cycles(settings(doping_potential_step=0.0)) == 1


# --- build_segments ---

def test_full_sequence_order_and_count():
    s = settings(doping_potential_start=0.2, doping_potential_end=0.4,
                 doping_potential_step=0.1)  # 3 doping cycles
    segs = build_segments(s)
    labels = [seg.label for seg in segs]
    assert labels == [
        "CV", "Pre-dedoping",
        "Doping 0", "Dedoping 0",
        "Doping 1", "Dedoping 1",
        "Doping 2", "Dedoping 2",
    ]


def test_segment_data_types():
    s = settings(doping_potential_start=0.2, doping_potential_end=0.2,
                 doping_potential_step=0.1)  # 1 cycle
    segs = build_segments(s)
    by_label = {seg.label: seg for seg in segs}
    assert by_label["CV"].data_type == DATA_TYPE_CV
    assert by_label["Pre-dedoping"].data_type == DATA_TYPE_PREDEDOPING
    assert by_label["Doping 0"].data_type == DATA_TYPE_DOPING
    assert by_label["Dedoping 0"].data_type == DATA_TYPE_DEDOPING


def test_disabled_steps_omitted():
    s = settings(cv_enabled=False, prededoping_enabled=False, doping_enabled=True,
                 doping_potential_start=0.2, doping_potential_end=0.2, doping_potential_step=0.1)
    labels = [seg.label for seg in build_segments(s)]
    assert labels == ["Doping 0", "Dedoping 0"]


def test_nothing_enabled_is_empty():
    s = settings(cv_enabled=False, prededoping_enabled=False, doping_enabled=False)
    assert build_segments(s) == []


def test_cv_points_and_delta_match_notebook_formula():
    s = settings(cv_initial_v=0.0, cv_limit1_v=-0.5, cv_limit2_v=0.7, cv_final_v=0.0,
                 cv_step_size=10.0, cv_scan_rate=100.0, cv_cycles=3)
    cv = build_segments(s)[0]
    # sweep path = |0-(-0.5)| + |-0.5-0.7| + |0.7-0| = 2.4 V
    # int(2.4 / 10 * 1000 * 3 + 1) = int(721) ; delta = 10/100 = 0.1
    assert cv.num_points == 721
    assert cv.delta_time == pytest.approx(0.1)


def test_chrono_points_formula():
    s = settings(cv_enabled=False, prededoping_enabled=True, doping_enabled=False,
                 chrono_time=30.0, chrono_delta_time=0.1)
    pre = build_segments(s)[0]
    assert pre.num_points == 301  # round(30/0.1) + 1


def test_chrono_points_no_off_by_one():
    # 1.2/0.1 = 11.9999… in binary float; truncation would give 12, not 13.
    s = settings(cv_enabled=False, prededoping_enabled=False, doping_enabled=True,
                 doping_potential_start=0.2, doping_potential_end=0.2,
                 doping_potential_step=0.1, chrono_time=1.2, chrono_delta_time=0.1)
    doping = build_segments(s)[0]
    assert doping.num_points == 13


def test_cv_points_no_off_by_one():
    # path 1.4 V, 10 mV step: 1.4/10*1000 = 139.9999…; truncation gives 140, not 141.
    s = settings(cv_enabled=True, prededoping_enabled=False, doping_enabled=False,
                 cv_initial_v=0.0, cv_limit1_v=-0.2, cv_limit2_v=0.5, cv_final_v=0.0,
                 cv_step_size=10.0, cv_scan_rate=100.0, cv_cycles=1)
    cv = build_segments(s)[0]
    assert cv.num_points == 141


def test_prededoping_uses_its_own_duration():
    # Pre-dedoping duration is prededoping_time, NOT the doping/dedoping chrono_time.
    s = settings(cv_enabled=False, prededoping_enabled=True, doping_enabled=False,
                 prededoping_time=10.0, chrono_time=30.0, chrono_delta_time=0.1)
    pre = build_segments(s)[0]
    assert pre.num_points == 101   # round(10/0.1) + 1, not 301


# --- run_one_segment with the fake ---

def test_run_one_segment_writes_file(tmp_path):
    spec = FakeSpectrometer()
    spec.init()
    _, wl = spec.wavelengths()
    dark = np.full(len(wl), 100.0)
    _, ref = spec.measure()
    seg = Segment("Doping 0", DATA_TYPE_DOPING, 0, num_points=5, delta_time=0.01, trigger=False)

    result = run_one_segment(spec, seg, dark, ref, wl, tmp_path, "20250715_Test")
    assert result is not None
    absorb_df, path = result
    assert absorb_df.shape == (len(wl), 5)
    assert path.name == "spectra(0).txt"
    assert path.exists()


class FakePotentiostat:
    """Minimal potentiostat for run_one_segment: no-op lifecycle, canned echem data."""
    def __init__(self, data=None):
        self._data = data
        self.fired = False
        self.pumps = 0
        self.first_spectrum_at = None

    def note_first_spectrum(self, t_perf):
        """run_one_segment hands the spectrum-0 mark to the potentiostat, which is
        the only object holding the trigger-edge mark to compare it against."""
        self.first_spectrum_at = t_perf

    def prepare(self, segment):
        self._segment = segment

    def fire(self):
        self.fired = True

    def pump(self):
        self.pumps += 1

    def finish(self, aborted=False):
        pass

    def last_data(self):
        return self._data


def _chrono_acq(n=5):
    return EchemData(
        time=np.arange(n) * 0.1,
        potential=np.full(n, 0.2),
        current=np.linspace(1e-6, 5e-6, n),
    )


def test_run_one_segment_writes_echem_next_to_spectra(tmp_path):
    spec = FakeSpectrometer()
    spec.init()
    _, wl = spec.wavelengths()
    dark = np.full(len(wl), 100.0)
    _, ref = spec.measure()
    seg = Segment("Doping 0", DATA_TYPE_DOPING, 0, num_points=5, delta_time=0.01, trigger=False)
    pstat = FakePotentiostat(_chrono_acq(5))

    result = run_one_segment(spec, seg, dark, ref, wl, tmp_path, "20250715_Test",
                             potentiostat=pstat)
    assert result is not None
    folder = tmp_path / "20250715_Test"
    assert (folder / "spectra(0).txt").exists()   # optical, as before
    assert (folder / "steps(0).txt").exists()      # echem, written alongside
    assert pstat.fired                             # trigger fired at the armed instant
    assert pstat.pumps == seg.num_points           # curve pumped once per spectrum


def _one_doping_segment():
    spec = FakeSpectrometer()
    spec.init()
    _, wl = spec.wavelengths()
    dark = np.full(len(wl), 100.0)
    _, ref = spec.measure()
    seg = Segment("Doping 0", DATA_TYPE_DOPING, 0, num_points=5, delta_time=0.01,
                  trigger=False)
    return spec, seg, dark, ref, wl


def test_a_failed_spectra_write_still_saves_the_hdf5_and_echem(tmp_path, monkeypatch):
    """2026-12-04: the spectra writer ran out of memory on a long CV and, writing
    first, took the echem file and HDF5 down with it. Every writer is now tried, and
    the error says what was saved."""
    import spec_echem.experiment as ex
    spec, seg, dark, ref, wl = _one_doping_segment()

    def out_of_memory(*a, **kw):
        raise MemoryError("Unable to allocate 127. MiB")
    monkeypatch.setattr(ex, "write_spectra_file", out_of_memory)
    with pytest.raises(ex.SegmentSaveError) as err:
        run_one_segment(spec, seg, dark, ref, wl, tmp_path, "20250715_Test",
                        potentiostat=FakePotentiostat(_chrono_acq(5)))
    folder = tmp_path / "20250715_Test"
    assert (folder / "steps(0).txt").exists()
    assert list(folder.glob("*.h5"))
    msg = str(err.value)
    assert "spectra .txt" in msg and "MemoryError" in msg
    assert "Saved: the HDF5, the echem .txt" in msg


def test_a_failed_hdf5_alone_is_not_an_error(tmp_path, monkeypatch):
    import spec_echem.experiment as ex
    spec, seg, dark, ref, wl = _one_doping_segment()

    def broken(*a, **kw):
        raise OSError("disk full")
    monkeypatch.setattr(ex, "write_segment_h5", broken)
    _absorb, path = run_one_segment(spec, seg, dark, ref, wl, tmp_path,
                                    "20250715_Test",
                                    potentiostat=FakePotentiostat(_chrono_acq(5)))
    assert path.exists()
    assert (tmp_path / "20250715_Test" / "steps(0).txt").exists()


def test_run_one_segment_no_potentiostat_writes_no_echem(tmp_path):
    # External mode (potentiostat=None): spectra only, no echem file.
    spec = FakeSpectrometer()
    spec.init()
    _, wl = spec.wavelengths()
    dark = np.full(len(wl), 100.0)
    _, ref = spec.measure()
    seg = Segment("Doping 0", DATA_TYPE_DOPING, 0, num_points=5, delta_time=0.01, trigger=False)

    run_one_segment(spec, seg, dark, ref, wl, tmp_path, "20250715_Test")
    folder = tmp_path / "20250715_Test"
    assert (folder / "spectra(0).txt").exists()
    assert not (folder / "steps(0).txt").exists()


def test_discarded_segment_still_runs_but_writes_nothing(tmp_path):
    """The whole point of 'discard': the electrochemistry HAPPENS (the film is
    conditioned, the potentiostat fires and is pumped, the spectra come back for
    plotting) — only the files are withheld."""
    spec = FakeSpectrometer()
    spec.init()
    _, wl = spec.wavelengths()
    dark = np.full(len(wl), 100.0)
    _, ref = spec.measure()
    seg = Segment("Pre-dedoping", DATA_TYPE_PREDEDOPING, 0, num_points=5,
                  delta_time=0.01, trigger=False, save=False)
    pstat = FakePotentiostat(_chrono_acq(5))

    absorb_df, path = run_one_segment(spec, seg, dark, ref, wl, tmp_path,
                                      "20250715_Test", potentiostat=pstat)

    assert path is None                        # nothing written...
    assert absorb_df.shape == (len(wl), 5)     # ...but the data came back for the plot
    assert pstat.fired                         # and the segment genuinely ran
    assert pstat.pumps == seg.num_points
    folder = tmp_path / "20250715_Test"
    assert not (folder / "prededopingspectra(0).txt").exists()
    assert not (folder / "prededoping(0).txt").exists()


def test_prededoping_discard_flag_drives_the_segment(tmp_path):
    s = settings(cv_enabled=False, prededoping_enabled=True, doping_enabled=False)

    assert build_segments(s)[0].save is True           # default: save it, as before

    s["prededoping_discard"] = True
    assert build_segments(s)[0].save is False


def test_discard_does_not_leak_into_doping_segments():
    """Discard is scoped to pre-dedoping — the cycles you actually care about
    must keep saving no matter what."""
    s = settings(cv_enabled=True, prededoping_enabled=True, doping_enabled=True,
                 prededoping_discard=True)
    saved = {seg.label: seg.save for seg in build_segments(s)}

    assert saved["Pre-dedoping"] is False
    assert all(v for k, v in saved.items() if k != "Pre-dedoping")


def test_run_one_segment_aborts_without_writing(tmp_path):
    import threading
    spec = FakeSpectrometer()
    spec.init()
    _, wl = spec.wavelengths()
    dark = np.full(len(wl), 100.0)
    _, ref = spec.measure()
    seg = Segment("Doping 0", DATA_TYPE_DOPING, 0, num_points=5, delta_time=0.01, trigger=False)

    abort = threading.Event()
    abort.set()  # aborted before it starts
    result = run_one_segment(spec, seg, dark, ref, wl, tmp_path, "20250715_Test", abort)
    assert result is None
    assert not (tmp_path / "20250715_Test" / "spectra(0).txt").exists()


def test_an_abort_mid_segment_keeps_what_was_recorded(tmp_path):
    """2026-12-15: an Abort used to discard the whole segment, so a CV lost its
    finished cycles with the one in progress. Now everything up to the abort is
    written, and the HDF5 group says ended = "aborted"."""
    import threading
    h5py = pytest.importorskip("h5py")
    from spec_echem.data import DATA_TYPE_CV, echem_txt_path
    from spec_echem.potentiostat import EchemData
    spec = FakeSpectrometer()
    spec.init()
    _, wl = spec.wavelengths()
    dark = np.full(len(wl), 100.0)
    _, ref = spec.measure()
    abort = threading.Event()

    class Aborting(FakePotentiostat):
        def pump(self):
            super().pump()
            if self.pumps == 4:
                abort.set()                   # Abort pressed after 4 spectra

        def finish(self, aborted=False):
            self.finished_aborted = aborted

    n = 4
    pot = Aborting(EchemData(time=np.arange(n) * 0.1, potential=np.linspace(0, .1, n),
                             current=np.full(n, 1e-6)))
    seg = Segment("CV", DATA_TYPE_CV, 0, num_points=50, delta_time=0.01, trigger=False)
    result = run_one_segment(spec, seg, dark, ref, wl, tmp_path, "20261215_t", abort,
                             pot, settings={"data_format": "h5+ascii"})
    assert result is not None
    absorb_df, path = result
    assert absorb_df.shape == (len(wl), 4)                 # up to the abort
    assert pot.finished_aborted is True
    assert path.exists()
    assert echem_txt_path(tmp_path / "20261215_t", DATA_TYPE_CV, 0).exists()
    with h5py.File(tmp_path / "20261215_t" / "20261215_t_cv.h5", "r") as f:
        assert f["0"].attrs["ended"] == "aborted"


def test_a_finished_segment_carries_no_ended_mark(tmp_path):
    h5py = pytest.importorskip("h5py")
    spec = FakeSpectrometer()
    spec.init()
    _, wl = spec.wavelengths()
    _, ref = spec.measure()
    seg = Segment("Doping 0", DATA_TYPE_DOPING, 0, num_points=3, delta_time=0.01,
                  trigger=False)
    run_one_segment(spec, seg, np.full(len(wl), 100.0), ref, wl, tmp_path, "20261215_t",
                    settings={"data_format": "h5"})
    with h5py.File(tmp_path / "20261215_t" / "20261215_t_doping.h5", "r") as f:
        assert "ended" not in f["0"].attrs


# --- the HDF5 file written alongside (additive, best-effort) ---

def _fake_segment_inputs():
    spec = FakeSpectrometer()
    spec.init()
    _, wl = spec.wavelengths()
    dark = np.full(len(wl), 100.0)
    _, ref = spec.measure()
    return spec, wl, dark, ref


class _FakePstat:
    """Just the two things run_one_segment asks a potentiostat for."""

    def __init__(self, settings=None, echem=None):
        self.settings = settings if settings is not None else {}
        self._echem = echem

    def prepare(self, segment):
        pass

    def fire(self):
        pass

    def pump(self, *a):
        pass

    def note_first_spectrum(self, *a):
        pass

    def finish(self, aborted=False):
        pass

    def last_data(self):
        return self._echem


def test_an_h5_is_written_beside_the_ascii(tmp_path):
    h5py = pytest.importorskip("h5py")
    from spec_echem.data import h5_path

    spec, wl, dark, ref = _fake_segment_inputs()
    seg = Segment("Doping 0", DATA_TYPE_DOPING, 0, num_points=4, delta_time=0.01,
                  trigger=False)
    pstat = _FakePstat(settings={"doping_potential_start": 0.7,
                                 "doping_potential_step": 0.1})

    absorb_df, path = run_one_segment(spec, seg, dark, ref, wl, tmp_path,
                                      "20250715_Test", potentiostat=pstat)

    assert path.name == "spectra(0).txt" and path.exists()     # ascii unchanged
    h5 = h5_path(tmp_path / "20250715_Test", DATA_TYPE_DOPING)
    assert h5.exists()
    with h5py.File(h5) as f:
        assert f.attrs["data_type_name"] == "Doping"
        assert f["0"]["absorbance_vs_time"].shape == absorb_df.shape
        assert f["0"].attrs["potential_set"] == pytest.approx(0.7)
        assert f["0"].attrs["label"] == "Doping 0"


def test_every_cycle_of_a_type_lands_in_one_file(tmp_path):
    h5py = pytest.importorskip("h5py")
    from spec_echem.data import h5_path

    spec, wl, dark, ref = _fake_segment_inputs()
    for run in range(3):
        seg = Segment(f"Doping {run}", DATA_TYPE_DOPING, run, num_points=3,
                      delta_time=0.01, trigger=False)
        run_one_segment(spec, seg, dark, ref, wl, tmp_path, "20250715_Test")

    with h5py.File(h5_path(tmp_path / "20250715_Test", DATA_TYPE_DOPING)) as f:
        assert sorted(k for k in f if k != "wavelength") == ["0", "1", "2"]


def test_a_failing_h5_write_never_touches_the_run_or_the_ascii(tmp_path, monkeypatch):
    """The H5 is the new thing; the ascii is what the science currently rests on.
    A failure here must not abort a segment or affect what was already written."""
    import spec_echem.experiment as ex

    def boom(*a, **k):
        raise RuntimeError("disk full")
    monkeypatch.setattr(ex, "write_segment_h5", boom)

    spec, wl, dark, ref = _fake_segment_inputs()
    seg = Segment("Doping 0", DATA_TYPE_DOPING, 0, num_points=4, delta_time=0.01,
                  trigger=False)

    result = run_one_segment(spec, seg, dark, ref, wl, tmp_path, "20250715_Test")

    assert result is not None                       # the segment still succeeded
    absorb_df, path = result
    assert path.exists() and absorb_df.shape == (len(wl), 4)
    assert not list((tmp_path / "20250715_Test").glob("*.h5"))


def test_external_mode_writes_an_h5_with_no_set_potential(tmp_path):
    """External has no driver settings -- the .GSequence sets the potentials -- so
    potential_set is absent rather than guessed."""
    h5py = pytest.importorskip("h5py")
    from spec_echem.data import h5_path

    spec, wl, dark, ref = _fake_segment_inputs()
    seg = Segment("Doping 0", DATA_TYPE_DOPING, 0, num_points=3, delta_time=0.01,
                  trigger=False)
    run_one_segment(spec, seg, dark, ref, wl, tmp_path, "20250715_Test")

    with h5py.File(h5_path(tmp_path / "20250715_Test", DATA_TYPE_DOPING)) as f:
        assert "potential_set" not in f["0"].attrs
        assert "echem" not in f["0"]


def test_the_compression_setting_is_honoured(tmp_path):
    h5py = pytest.importorskip("h5py")
    from spec_echem.data import h5_path

    spec, wl, dark, ref = _fake_segment_inputs()
    seg = Segment("Doping 0", DATA_TYPE_DOPING, 0, num_points=3, delta_time=0.01,
                  trigger=False)
    run_one_segment(spec, seg, dark, ref, wl, tmp_path, "20250715_Test",
                    potentiostat=_FakePstat(settings={"hdf5_compression": 4}))

    with h5py.File(h5_path(tmp_path / "20250715_Test", DATA_TYPE_DOPING)) as f:
        assert f["0"]["counts_vs_time"].compression == "gzip"


def test_a_discarded_segment_leaves_no_h5_either(tmp_path):
    """save=False means run it, write nothing -- all four writers honour it."""
    spec, wl, dark, ref = _fake_segment_inputs()
    seg = Segment("Pre-dedoping", DATA_TYPE_PREDEDOPING, 0, num_points=3,
                  delta_time=0.01, trigger=False, save=False)

    absorb_df, path = run_one_segment(spec, seg, dark, ref, wl, tmp_path,
                                      "20250715_Test")
    assert path is None and absorb_df is not None
    assert not list((tmp_path / "20250715_Test").glob("*.h5"))


def test_the_run_shows_the_aborted_segment_then_ends(tmp_path):
    """The worker emits the kept segment, so it is on the Data tab, and the run ends
    'aborted' without starting the next segment."""
    pytest.importorskip("qtpy")
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from qtpy.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from gui.workers import AcquisitionWorker
    holder = {}

    class Spec(FakeSpectrometer):
        n = 0

        def measure(self, *a, **k):
            Spec.n += 1
            if Spec.n == 3:
                holder["w"].abort_event.set()      # Abort during the CV
            return super().measure(*a, **k)

    spec = Spec()
    spec.init()
    wl = spec.wavelengths()[1]
    segs = [Segment("CV", DATA_TYPE_CV, 0, num_points=20, delta_time=0.01, trigger=False),
            Segment("Doping 0", DATA_TYPE_DOPING, 0, num_points=5, delta_time=0.01,
                    trigger=False)]
    w = AcquisitionWorker(spec, segs, np.full(wl.size, 100.0), np.full(wl.size, 40000.0),
                          wl, tmp_path, "20261215_w", settings={"data_format": "ascii"})
    holder["w"] = w
    done, finished = [], []
    w.segment_done.connect(lambda label, df: done.append((label, df.shape[1])))
    w.finished.connect(finished.append)
    status = []
    w.status.connect(status.append)
    w.gui_idle.set()
    import logging
    run_logger = logging.getLogger("spec_echem.run")
    level = run_logger.level
    run_logger.setLevel(logging.INFO)              # the info lines reach the status
    try:
        w.run()
    finally:
        run_logger.setLevel(level)
    assert finished == ["aborted"]
    text = "\n".join(status)
    assert "CV kept up to the abort" in text and "CV complete" not in text
    # Abort during the 3rd exposure: that one is abandoned, the 2 before it kept
    assert done == [("CV", 2)]
    assert (tmp_path / "20261215_w" / "CVspectra.txt").exists()
    assert not (tmp_path / "20261215_w" / "spectra(0).txt").exists()   # never started
