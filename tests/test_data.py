"""
Unit tests for spec_echem.data — compute_absorbance and write_spectra_file.
No hardware required.
"""
import math
import numpy as np
import pandas as pd
import pytest
from pathlib import Path

import json
from spec_echem.data import (
    compute_absorbance,
    write_spectra_file,
    write_run_metadata,
    DATA_TYPE_CV,
    DATA_TYPE_DOPING,
    DATA_TYPE_DEDOPING,
    DATA_TYPE_PREDEDOPING,
)

# --- synthetic fixture data ---

N_PIXELS = 10
N_TIMES = 3
WAVELENGTHS = np.linspace(400.0, 900.0, N_PIXELS)
DARK = np.full(N_PIXELS, 100.0)
REF = np.full(N_PIXELS, 600.0)
# Flat spectra at 350 counts → transmittance = (350-100)/(600-100) = 0.5 → A = log10(2)
SPECTRA = [np.full(N_PIXELS, 350.0) for _ in range(N_TIMES)]
TIMESTAMPS = [0.0, 0.1, 0.2]  # seconds


# --- compute_absorbance ---

class TestComputeAbsorbance:
    def test_shape(self):
        result = compute_absorbance(SPECTRA, DARK, REF, WAVELENGTHS, TIMESTAMPS)
        assert result.shape == (N_PIXELS, N_TIMES)

    def test_index_is_wavelengths(self):
        result = compute_absorbance(SPECTRA, DARK, REF, WAVELENGTHS, TIMESTAMPS)
        np.testing.assert_array_almost_equal(result.index.values, WAVELENGTHS)

    def test_absorbance_value(self):
        result = compute_absorbance(SPECTRA, DARK, REF, WAVELENGTHS, TIMESTAMPS)
        expected = math.log10(2)  # -log10(0.5)
        assert abs(result.iloc[0, 0] - expected) < 1e-10

    def test_columns_are_relative_timestamps(self):
        result = compute_absorbance(SPECTRA, DARK, REF, WAVELENGTHS, TIMESTAMPS)
        # First column should be 0.0 (relative to first timestamp)
        assert result.columns[0] == pytest.approx(0.0)
        assert result.columns[1] == pytest.approx(0.1)
        assert result.columns[2] == pytest.approx(0.2)

    def test_dark_equals_ref_produces_nan(self):
        dark = ref = np.full(N_PIXELS, 500.0)
        # NumPy returns NaN (not raise) when ref == dark (zero denominator)
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            result = compute_absorbance(SPECTRA, dark, ref, WAVELENGTHS, TIMESTAMPS)
        assert not np.isfinite(result.values).all()


# --- write_spectra_file ---

@pytest.fixture
def absorb7():
    return compute_absorbance(SPECTRA, DARK, REF, WAVELENGTHS, TIMESTAMPS)


@pytest.fixture
def tmp_root(tmp_path):
    return tmp_path


class TestWriteSpectraFile:

    @pytest.mark.parametrize("data_type,run_number,expected_name", [
        (DATA_TYPE_CV,          0, "CVspectra.txt"),
        (DATA_TYPE_DOPING,      7, "spectra(7).txt"),
        (DATA_TYPE_DEDOPING,    7, "dedopingspectra(7).txt"),
        (DATA_TYPE_PREDEDOPING, 0, "prededopingspectra(0).txt"),
    ])
    def test_filename(self, absorb7, tmp_root, data_type, run_number, expected_name):
        path = write_spectra_file(
            absorb7, SPECTRA, DARK, REF, WAVELENGTHS, TIMESTAMPS,
            data_type, run_number, tmp_root, "20250715_Test"
        )
        assert path.name == expected_name

    def test_output_has_8_columns(self, absorb7, tmp_root):
        path = write_spectra_file(
            absorb7, SPECTRA, DARK, REF, WAVELENGTHS, TIMESTAMPS,
            DATA_TYPE_CV, 0, tmp_root, "20250715_Test"
        )
        df = pd.read_csv(path, sep='\t')
        assert df.shape[1] == 8

    def test_tab_separator(self, absorb7, tmp_root):
        path = write_spectra_file(
            absorb7, SPECTRA, DARK, REF, WAVELENGTHS, TIMESTAMPS,
            DATA_TYPE_CV, 0, tmp_root, "20250715_Test"
        )
        with open(path) as f:
            header = f.readline()
        assert '\t' in header

    @pytest.mark.parametrize("data_type,expected_col6", [
        (DATA_TYPE_CV,          "Index"),
        (DATA_TYPE_DOPING,      "Spectrum number"),
        (DATA_TYPE_DEDOPING,    "Index"),
        (DATA_TYPE_PREDEDOPING, "Index"),
    ])
    def test_column_6_name(self, absorb7, tmp_root, data_type, expected_col6):
        path = write_spectra_file(
            absorb7, SPECTRA, DARK, REF, WAVELENGTHS, TIMESTAMPS,
            data_type, 0, tmp_root, "20250715_Test"
        )
        df = pd.read_csv(path, sep='\t')
        assert df.columns[5] == expected_col6

    def test_dark_ref_only_in_first_block(self, absorb7, tmp_root):
        path = write_spectra_file(
            absorb7, SPECTRA, DARK, REF, WAVELENGTHS, TIMESTAMPS,
            DATA_TYPE_CV, 0, tmp_root, "20250715_Test"
        )
        df = pd.read_csv(path, sep='\t')
        # First N_PIXELS rows (minus last which has NaN time) — dark/ref should be present
        # In our synthetic data: rows 0..N_PIXELS-1 are time_point 0
        first_block = df.iloc[:N_PIXELS]
        # All non-last rows of block 0 should have dark/ref
        assert first_block.iloc[:N_PIXELS - 1]['Column 3 (a. u.)'].notna().all()
        assert first_block.iloc[:N_PIXELS - 1]['Column 4 (a. u.)'].notna().all()
        # Rows in subsequent blocks should be NaN
        second_block = df.iloc[N_PIXELS: 2 * N_PIXELS]
        assert second_block['Column 3 (a. u.)'].isna().all()
        assert second_block['Column 4 (a. u.)'].isna().all()

    def test_time_column_trailing_nan(self, absorb7, tmp_root):
        path = write_spectra_file(
            absorb7, SPECTRA, DARK, REF, WAVELENGTHS, TIMESTAMPS,
            DATA_TYPE_CV, 0, tmp_root, "20250715_Test"
        )
        df = pd.read_csv(path, sep='\t')
        # Last row of each block should have NaN in time columns
        assert pd.isna(df.iloc[N_PIXELS - 1]['Time (s)'])
        assert pd.isna(df.iloc[N_PIXELS - 1]['Corrected time (s)'])

    def test_creates_directory(self, absorb7, tmp_root):
        subdir = "20250715_NewFolder"
        path = write_spectra_file(
            absorb7, SPECTRA, DARK, REF, WAVELENGTHS, TIMESTAMPS,
            DATA_TYPE_CV, 0, tmp_root, subdir
        )
        assert path.exists()
        assert (tmp_root / subdir).is_dir()


# --- write_run_metadata ---

class TestWriteRunMetadata:
    SETTINGS = {
        "sample_name": "film A",
        "electrolyte": "0.1M salt",
        "notes": "Test run",
        "cv_scan_rate": 100.0,
        "data_folder": "20250715_film_Test",
    }

    def test_file_created(self, tmp_root):
        path = write_run_metadata(self.SETTINGS, tmp_root, "20250715_film_Test")
        assert path.exists()

    def test_filename_convention(self, tmp_root):
        path = write_run_metadata(self.SETTINGS, tmp_root, "20250715_film_Test")
        assert path.name == "20250715_film_Test_metadata.json"

    def test_metadata_fields(self, tmp_root):
        path = write_run_metadata(self.SETTINGS, tmp_root, "20250715_film_Test")
        with open(path) as f:
            meta = json.load(f)
        assert meta["sample_name"] == "film A"
        assert meta["electrolyte"] == "0.1M salt"
        assert meta["notes"] == "Test run"
        assert meta["data_folder"] == "20250715_film_Test"

    def test_full_settings_saved(self, tmp_root):
        path = write_run_metadata(self.SETTINGS, tmp_root, "20250715_film_Test")
        with open(path) as f:
            meta = json.load(f)
        assert meta["settings"]["cv_scan_rate"] == 100.0

    def test_run_started_present(self, tmp_root):
        path = write_run_metadata(self.SETTINGS, tmp_root, "20250715_film_Test")
        with open(path) as f:
            meta = json.load(f)
        assert "run_started" in meta
        assert "T" in meta["run_started"]  # ISO 8601 format

    def test_creates_directory(self, tmp_root):
        subdir = "20250715_NewRun"
        write_run_metadata(self.SETTINGS, tmp_root, subdir)
        assert (tmp_root / subdir).is_dir()


# --- one definition of the doping ladder -------------------------------------
# It was written out in BOTH potentiostat backends before the Results tab wanted a
# third copy for its graph titles. A title that disagrees with the potential that
# was actually applied is worse than no title.

def test_the_ladder_matches_what_the_driver_applies():
    from spec_echem import potentiostat
    from spec_echem.data import (segment_potential, DATA_TYPE_DOPING,
                                 DATA_TYPE_DEDOPING, DATA_TYPE_PREDEDOPING)
    from spec_echem.experiment import Segment

    from spec_echem.settings import DEFAULT_SETTINGS

    s = dict(DEFAULT_SETTINGS)
    s.update({"doping_potential_start": 0.2, "doping_potential_step": 0.1,
              "dedoping_potential": -0.5, "prededoping_potential": -0.45})

    # __new__ so no hardware/SDK is touched — only the arithmetic is under test.
    driver = potentiostat.AutolabPotentiostat.__new__(potentiostat.AutolabPotentiostat)
    driver.settings = s

    for dt in (DATA_TYPE_DOPING, DATA_TYPE_DEDOPING, DATA_TYPE_PREDEDOPING):
        for run in range(4):
            seg = Segment("x", dt, run, 10, 0.1, True)
            assert driver._chrono_potential(seg) == segment_potential(s, dt, run)


def test_the_ladder_increments_and_the_text_is_readable():
    from spec_echem.data import (segment_potential, segment_potential_text,
                                 DATA_TYPE_DOPING, DATA_TYPE_CV)
    s = {"doping_potential_start": 0.2, "doping_potential_step": 0.1,
         "dedoping_potential": -0.5, "prededoping_potential": -0.5,
         "cv_limit1_v": -0.5, "cv_limit2_v": 0.7}
    assert segment_potential(s, DATA_TYPE_DOPING, 0) == pytest.approx(0.2)
    assert segment_potential(s, DATA_TYPE_DOPING, 5) == pytest.approx(0.7)
    assert segment_potential_text(s, DATA_TYPE_DOPING, 4) == "+0.600 V"
    # A CV sweeps rather than holds, so it reports its window, not a point.
    assert segment_potential(s, DATA_TYPE_CV, 0) is None
    assert segment_potential_text(s, DATA_TYPE_CV, 0) == "-0.500 to +0.700 V"


# --- data_root expansion -----------------------------------------------------
# The shipped default is "~/specechem_data". Path() does NOT expand that on its own,
# so without this every write would land in a literal directory called "~" beside
# wherever the app was launched.

def test_a_tilde_data_root_expands_to_the_home_directory():
    from pathlib import Path
    from spec_echem.data import resolve_data_root

    got = resolve_data_root("~/specechem_data")
    assert got == Path.home() / "specechem_data"
    assert "~" not in str(got)


def test_an_absolute_data_root_is_untouched(tmp_path):
    from spec_echem.data import resolve_data_root
    assert resolve_data_root(str(tmp_path)) == tmp_path


def test_the_shipped_default_is_not_one_machines_account():
    """It named a single Windows account for years, which is wrong for every other
    rig and leaks a username into a public repo."""
    from spec_echem.settings import DEFAULT_SETTINGS
    root = DEFAULT_SETTINGS["data_root"]
    assert "Users" not in root
    assert root.startswith("~")


def test_the_spectra_reader_needs_only_three_columns(tmp_path):
    """Eight columns in the file, three actually used. Reading all of them allocated
    40.6 MiB for a 760265-row file and raised MemoryError on the 32-bit build when a
    second run was loaded. A file carrying only the three proves the dependency on
    the dark/reference/raw columns is really gone.
    """
    import numpy as np
    import pandas as pd
    from spec_echem.data import read_spectra_absorbance

    wl = np.linspace(400.0, 700.0, 4)
    times = [0.0, 0.5, 1.0]
    rows = []
    for k, t in enumerate(times):
        for j, w in enumerate(wl):
            rows.append({"Wavelength (nm)": w,
                         "Absorbance": 0.1 * k + 0.01 * j,
                         "Corrected time (s)": t})
    path = tmp_path / "spectra(0).txt"
    pd.DataFrame(rows).to_csv(path, sep="\t", index=False)

    df = read_spectra_absorbance(path)
    assert df.shape == (len(wl), len(times))
    assert list(df.columns) == times
    assert df.iloc[0, 2] == pytest.approx(0.2)


def test_h5py_is_optional_and_records_why_it_is_missing():
    """Mirrors AVASPEC_IMPORT_ERROR / TOOLKITPY_IMPORT_ERROR. h5py is optional on
    purpose: win32 cp37 wheels stop at h5py 2.10.0, so SpecEchem32 may not have it."""
    from spec_echem import data as d

    assert hasattr(d, "H5PY_AVAILABLE") and hasattr(d, "H5PY_IMPORT_ERROR")
    if d.H5PY_AVAILABLE:
        assert d.H5PY_IMPORT_ERROR is None and d.h5py is not None
    else:
        assert d.H5PY_IMPORT_ERROR and d.h5py is None


def test_data_module_still_imports_with_no_h5py():
    """The guard has to be real: every ascii path must keep working on a machine
    that cannot install h5py at all. Imports the module fresh with h5py blocked."""
    import builtins
    import importlib
    import sys

    real_import = builtins.__import__

    def blocked(name, *args, **kwargs):
        if name == "h5py" or name.startswith("h5py."):
            raise ImportError("No module named 'h5py'")
        return real_import(name, *args, **kwargs)

    saved = {k: v for k, v in sys.modules.items() if k.startswith("h5py")}
    for k in saved:
        del sys.modules[k]
    builtins.__import__ = blocked
    try:
        reloaded = importlib.reload(importlib.import_module("spec_echem.data"))
        assert reloaded.H5PY_AVAILABLE is False
        assert reloaded.h5py is None
        assert "h5py" in reloaded.H5PY_IMPORT_ERROR
        # and the ascii side is untouched
        assert reloaded.DATA_TYPE_DOPING == 2
        assert callable(reloaded.write_spectra_file)
        assert callable(reloaded.compute_absorbance)
    finally:
        builtins.__import__ = real_import
        sys.modules.update(saved)
        importlib.reload(importlib.import_module("spec_echem.data"))


# --- the spectra writer in blocks (2026-12-04) --------------------------------------

def _old_write_spectra(absorb7, spectra, dark, ref, wavelengths, timestamps,
                       data_type, path):
    """The writer as it was before 2026-12-04, kept to check the bytes are unchanged:
    one pd.concat per spectrum, which ran a 32-bit process out of memory on a
    3301-spectrum CV and lost the segment."""
    import pandas as pd
    spectra_arr = np.array(spectra)
    n = len(wavelengths)
    col6 = 'Spectrum number' if data_type == 2 else 'Index'
    diff = [t - timestamps[0] for t in timestamps]
    out = None
    for k in range(len(timestamps)):
        tc = np.empty(n); tc[:n - 1] = diff[k]; tc[n - 1] = np.nan
        cc = np.empty(n); cc[:n - 1] = diff[k] - diff[0]; cc[n - 1] = np.nan
        df = pd.DataFrame({
            'Wavelength (nm)': wavelengths,
            'Absorbance': absorb7.iloc[:, k].values,
            'Column 3 (a. u.)': dark if k == 0 else np.full(n, np.nan),
            'Column 4 (a. u.)': ref if k == 0 else np.full(n, np.nan),
            'Measured value (a.u.)': spectra_arr[k],
            col6: k + 1, 'Time (s)': tc, 'Corrected time (s)': cc})
        out = df if out is None else pd.concat([out, df], axis=0, ignore_index=True)
    out.to_csv(path, header=True, index=False, sep='\t')


@pytest.mark.parametrize("n_times", [1, 2, 100, 101, 250])
@pytest.mark.parametrize("data_type", [1, 2, 3])
def test_the_block_writer_writes_the_same_bytes_as_the_old_one(tmp_path, n_times,
                                                               data_type):
    from spec_echem.data import write_spectra_file, compute_absorbance
    rng = np.random.default_rng(n_times)
    wl = np.linspace(400.0, 900.0, 37)
    dark = rng.uniform(400, 500, wl.size).astype(np.float32)
    ref = rng.uniform(20000, 30000, wl.size)
    spectra = [rng.uniform(5000, 15000, wl.size) for _ in range(n_times)]
    times = list(1000.0 + 0.1 * np.arange(n_times) + rng.uniform(0, 1e-3, n_times))
    absorb = compute_absorbance(spectra, dark, ref, wl, times)
    new = write_spectra_file(absorb, spectra, dark, ref, wl, times, data_type, 0,
                             tmp_path, "run")
    old = tmp_path / "old.txt"
    _old_write_spectra(absorb, spectra, dark, ref, wl, times, data_type, old)
    assert new.read_bytes() == old.read_bytes()
    assert not list(tmp_path.rglob("*.partial"))


def test_a_failed_spectra_write_leaves_no_file(tmp_path, monkeypatch):
    """A truncated file would read as a whole segment."""
    import pandas as pd
    from spec_echem.data import write_spectra_file, compute_absorbance
    wl = np.linspace(400.0, 900.0, 11)
    spectra = [np.full(wl.size, 1000.0 + k) for k in range(150)]
    times = list(0.1 * np.arange(150))
    dark, ref = np.full(wl.size, 100.0), np.full(wl.size, 20000.0)
    absorb = compute_absorbance(spectra, dark, ref, wl, times)
    real, calls = pd.DataFrame.to_csv, []

    def second_block_fails(self, *a, **kw):
        calls.append(1)
        if len(calls) == 2:
            raise MemoryError("simulated")
        return real(self, *a, **kw)
    monkeypatch.setattr(pd.DataFrame, "to_csv", second_block_fails)
    with pytest.raises(MemoryError):
        write_spectra_file(absorb, spectra, dark, ref, wl, times, 1, 0, tmp_path, "run")
    assert not (tmp_path / "run" / "CVspectra.txt").exists()
