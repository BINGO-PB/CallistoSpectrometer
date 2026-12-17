from __future__ import annotations

import re
from pathlib import Path

import pytest

from callisto.models import Config
from callisto.writers import DataWriterEngine


def _make_engine(tmp_path):
    cfg = Config(
        datadir=str(tmp_path / "data"),
        ovsdir=str(tmp_path / "ovs"),
        filetime=10,
        samplerate=2,
        nchannels=2,
        instrument="UNIT",
        output_format="fits",
    )

    logs: list[tuple[int, str]] = []

    def logger(level: int, fmt: str, *args) -> None:
        msg = fmt % args if args else fmt
        logs.append((level, msg))

    engine = DataWriterEngine(
        config=cfg,
        get_channel_frequencies=lambda: [10.0, 20.0],
        utc_iso_from_us=lambda us: f"TS-{us}",
        logger=logger,
    )
    return engine, cfg, logs


def test_fits_header_avoids_hierarch_cards(tmp_path) -> None:
    """``titlecomment`` deve ir para CONTENT (<=8 caracteres)."""

    fits = pytest.importorskip("astropy.io.fits")

    engine, cfg, _ = _make_engine(tmp_path)
    cfg.titlecomment = "comentario de bancada com mais de oito caracteres"
    engine.write_data_buffer(bytes([1, 2, 3, 4]), 1_000_000)

    path = Path(engine._fits_current_path)
    assert path.is_file()
    with fits.open(path) as hdul:
        header = hdul[0].header
        keys = [card.keyword for card in header.cards]
        assert header["CONTENT"].startswith("comentario de bancada")
    assert "HIERARCH" not in keys
    assert all(len(key) <= 8 for key in keys), keys


def test_hdf5_flush_every_buffers_sweeps(tmp_path) -> None:
    h5py = pytest.importorskip("h5py")
    pytest.importorskip("numpy")

    engine, cfg, _ = _make_engine(tmp_path)
    cfg.output_format = "hdf5"
    cfg.hdf5_flush_every = 2

    engine.start_run(1_000_000)
    engine.write_data_buffer(bytes([1, 2, 3, 4]), 1_000_000)
    engine.write_data_buffer(bytes([5, 6, 7, 8]), 2_000_000)
    engine.close_run()

    path = next(Path(cfg.datadir).glob("*.h5"))
    with h5py.File(path, "r") as handle:
        group = handle["beam_0/band_0/astronomy_data"]
        assert group["data"].shape == (4, 2)
        assert group["time"].shape == (4,)


def test_recover_truncates_out_of_order_tail(tmp_path) -> None:
    h5py = pytest.importorskip("h5py")
    pytest.importorskip("numpy")

    engine, cfg, _ = _make_engine(tmp_path)
    cfg.output_format = "hdf5"
    engine.start_run(1_000_000)
    engine.write_data_buffer(bytes([1, 2, 3, 4]), 1_000_000)
    engine.flush_hdf5()

    path = next(Path(cfg.datadir).glob("*.h5"))
    with h5py.File(path, "a") as handle:
        group = handle["beam_0/band_0/astronomy_data"]
        valid = int(group["data"].shape[0])
        group["data"].resize((valid + 2, 2))
        group["time"].resize((valid + 2,))
        times = group["time"][:valid]
        group["time"][:] = list(times) + [times[-1], times[-1]]
        recovered = engine.recover_astronomy(handle)

    assert recovered["band_0"] == valid
    with h5py.File(path, "r") as handle:
        group = handle["beam_0/band_0/astronomy_data"]
        assert group["data"].shape[0] == valid
        assert group["time"].shape[0] == valid


def test_normalized_output_format() -> None:
    assert DataWriterEngine.normalized_output_format("h5") == "hdf5"
    assert DataWriterEngine.normalized_output_format("HDF5") == "hdf5"
    assert DataWriterEngine.normalized_output_format("fits") == "fits"
    assert DataWriterEngine.normalized_output_format("both") == "both"
    assert DataWriterEngine.normalized_output_format("") == "fits"


def test_output_format_both_writes_fits_and_hdf5(tmp_path) -> None:
    pytest.importorskip("astropy.io.fits")
    pytest.importorskip("h5py")
    pytest.importorskip("numpy")

    engine, cfg, _ = _make_engine(tmp_path)
    cfg.output_format = "both"

    engine.start_run(1_000_000)
    engine.write_data_buffer(bytes([1, 2, 3, 4]), 1_000_000)
    engine.close_run()

    data_dir = Path(cfg.datadir)
    assert list(data_dir.glob("*.fits"))
    assert list(data_dir.glob("*.h5"))


def test_unified_hdf5_puts_data_and_overview_in_same_file(tmp_path) -> None:
    h5py = pytest.importorskip("h5py")
    pytest.importorskip("numpy")

    from callisto.domain import OVSItem

    engine, cfg, _ = _make_engine(tmp_path)
    cfg.output_format = "hdf5"
    cfg.unified_hdf5 = True

    engine.start_run(1_000_000)
    engine.write_data_buffer(bytes([1, 2, 3, 4]), 1_000_000)
    engine.save_overview_hdf5(
        [OVSItem(freq=10.0, value=1), OVSItem(freq=20.0, value=2)], 1
    )
    engine.close_run()

    files = sorted(Path(cfg.datadir).glob("*.h5"))
    assert len(files) == 1
    with h5py.File(files[0], "r") as handle:
        assert "beam_0/band_0/astronomy_data/data" in handle
        assert "beam_0/band_1/astronomy_data/data" in handle
        assert handle["beam_0/band_0/astronomy_data/data"].shape == (2, 2)
        assert handle["beam_0/band_1/astronomy_data/data"].shape == (1, 2)
        assert handle["beam_0/band_1/astronomy_data/frequency"][:].tolist() == [
            10.0,
            20.0,
        ]
    assert not list(Path(cfg.ovsdir).glob("*.h5"))


def test_build_matrix_and_axes(tmp_path) -> None:
    pytest.importorskip("numpy")

    engine, cfg, _ = _make_engine(tmp_path)
    cfg.samplerate = 2
    cfg.nchannels = 2

    matrix, freqs, timestamps_us, timestamps_iso = engine._build_matrix_and_axes(
        bytes([1, 2, 3, 4]),
        1_000_000,
    )

    assert matrix.shape == (2, 2)
    assert list(freqs) == [10.0, 20.0]
    assert list(timestamps_us) == [1_000_000, 1_500_000]
    assert list(timestamps_iso) == [b"TS-1000000", b"TS-1500000"]


def test_rotate_and_path_generation(tmp_path) -> None:
    engine, cfg, _ = _make_engine(tmp_path)

    # Cada backend tem o seu caminho independente do ``output_format``.
    assert engine._fits_new_path(1_700_000_000_000_000).endswith(".fits")
    assert engine._hdf5_new_path(1_700_000_000_000_000).endswith(".h5")

    engine._fits_rotate_if_needed(1_000_000)
    first = engine._fits_current_path
    engine._fits_rotate_if_needed(1_000_000 + 1_000_000)
    assert engine._fits_current_path == first

    # força rotação
    engine._fits_rotate_if_needed(1_000_000 + (cfg.filetime + 1) * 1_000_000)
    assert engine._fits_current_path != first

    engine._hdf5_rotate_if_needed(1_000_000)
    first_h5 = engine._hdf5_current_path
    engine._hdf5_rotate_if_needed(1_000_000 + (cfg.filetime + 1) * 1_000_000)
    assert engine._hdf5_current_path != first_h5


def test_overview_empty_is_noop(tmp_path) -> None:
    engine, _, _ = _make_engine(tmp_path)
    engine.save_overview_hdf5([], 123)
    # sem pontos não deve criar path
    assert engine._ovs_hdf5_current_path is None


def test_fits_hdf5_init_failure_logs(monkeypatch, tmp_path) -> None:
    engine, _, logs = _make_engine(tmp_path)

    import builtins

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name.startswith("astropy") or name == "h5py":
            raise ImportError("forced")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)

    assert engine.fits_init() is False
    assert engine.hdf5_init() is False
    assert any("FITS dependency missing" in msg for _, msg in logs)
    assert any("HDF5 dependency missing" in msg for _, msg in logs)


#: Passo de conversão com os padrões: (2500 mV / 256) / 25,4 mV/dB.
DB_PER_COUNT = (2500.0 / 256.0) / 25.4


def test_fits_data_is_written_in_db(tmp_path) -> None:
    """``DATA00000`` vai em float32, com ``BUNIT='dB'`` e a escala documentada."""

    fits = pytest.importorskip("astropy.io.fits")
    np = pytest.importorskip("numpy")

    engine, _cfg, _ = _make_engine(tmp_path)
    engine.write_data_buffer(bytes([0, 10, 154, 255]), 1_000_000)

    path = Path(engine._fits_current_path)
    with fits.open(path) as hdul:
        hdu = hdul["DATA00000"]
        # FITS é big-endian: >f4 é o float32 gravado no arquivo
        assert hdu.data.dtype.kind == "f"
        assert hdu.data.dtype.itemsize == 4
        np.testing.assert_allclose(
            hdu.data,
            [[0.0, 10 * DB_PER_COUNT], [154 * DB_PER_COUNT, 255 * DB_PER_COUNT]],
            rtol=1e-6,
        )
        header = hdu.header
        assert header["BUNIT"] == "dB"
        assert header["DETSENS"] == pytest.approx(25.4)
        assert header["ADCMV"] == pytest.approx(2500.0 / 256.0)
        assert header["DBPERCNT"] == pytest.approx(DB_PER_COUNT, abs=1e-6)
        assert header["DATAMIN"] == pytest.approx(0.0)
        assert header["DATAMAX"] == pytest.approx(255 * DB_PER_COUNT, rel=1e-6)


def test_hdf5_band0_is_float_db(tmp_path) -> None:
    """``band_0/data`` fica em float32 (dB) com os atributos de calibração."""

    h5py = pytest.importorskip("h5py")
    np = pytest.importorskip("numpy")

    engine, cfg, _ = _make_engine(tmp_path)
    cfg.output_format = "hdf5"
    engine.start_run(1_000_000)
    engine.write_data_buffer(bytes([0, 10, 154, 255]), 1_000_000)
    engine.close_run()

    path = next(Path(cfg.datadir).glob("*.h5"))
    with h5py.File(path, "r") as handle:
        group = handle["beam_0/band_0/astronomy_data"]
        assert group["data"].dtype == "float32"
        np.testing.assert_allclose(
            group["data"][:],
            [[0.0, 10 * DB_PER_COUNT], [154 * DB_PER_COUNT, 255 * DB_PER_COUNT]],
            rtol=1e-6,
        )
        assert handle.attrs["BUNIT"] == "dB"
        assert handle.attrs["DB_PER_COUNT"] == pytest.approx(DB_PER_COUNT, abs=1e-6)
        assert handle.attrs["DETECTOR_SENS"] == pytest.approx(25.4)
        assert handle.attrs["ADC_MV_PER_COUNT"] == pytest.approx(2500.0 / 256.0)


def test_overview_is_written_in_db(tmp_path) -> None:
    """O spectral overview também vai em dB (``power_db``)."""

    h5py = pytest.importorskip("h5py")
    pytest.importorskip("numpy")

    from callisto.domain import OVSItem

    engine, cfg, _ = _make_engine(tmp_path)
    cfg.output_format = "hdf5"
    cfg.unified_hdf5 = True
    engine.start_run(1_000_000)
    engine.save_overview_hdf5(
        [OVSItem(freq=10.0, value=50), OVSItem(freq=20.0, value=100)], 1
    )
    engine.close_run()

    path = next(Path(cfg.datadir).glob("*.h5"))
    with h5py.File(path, "r") as handle:
        group = handle["beam_0/band_1/astronomy_data"]
        assert group["data"].dtype == "float32"
        assert group["data"][0].tolist() == pytest.approx(
            [50 * DB_PER_COUNT, 100 * DB_PER_COUNT], rel=1e-6
        )
        assert group.attrs["BUNIT"] == "dB"
        assert group.attrs["COLUMNS"] == "frequency_mhz,power_db"


def test_hdf5_rejects_legacy_uint8_dataset(tmp_path) -> None:
    """Arquivo antigo (uint8) não recebe append em dB: loga e não corrompe."""

    h5py = pytest.importorskip("h5py")
    np = pytest.importorskip("numpy")

    engine, cfg, logs = _make_engine(tmp_path)
    cfg.output_format = "hdf5"
    cfg.filetime = 86400
    engine.start_run(1_000_000)
    path = next(Path(cfg.datadir).glob("*.h5"))

    # Rebaixa o dataset para uint8, simulando um arquivo de versão anterior.
    with h5py.File(path, "a") as handle:
        group = handle["beam_0/band_0/astronomy_data"]
        del group["data"]
        group.create_dataset(
            "data", shape=(0, 2), maxshape=(None, 2), dtype="u1", chunks=(1, 2)
        )

    engine.write_data_buffer(bytes([1, 2, 3, 4]), 2_000_000)
    engine.close_run()

    with h5py.File(path, "r") as handle:
        data = handle["beam_0/band_0/astronomy_data/data"]
        assert data.dtype == np.dtype("u1")
        assert data.shape[0] == 0, "append deve ser ignorado"
    assert any("incompatível" in msg for _, msg in logs)


def test_overview_frequency_axis_is_ascending(tmp_path) -> None:
    """O OVS é gravado em frequência crescente, mesmo recebido decrescente.

    O sweep do tuner sobe; com LO externo a frequência de céu cai, então o
    writer reordena para que ``frequency`` seja monotônica como em ``band_0``.
    """

    h5py = pytest.importorskip("h5py")
    pytest.importorskip("numpy")

    from callisto.domain import OVSItem

    engine, cfg, _ = _make_engine(tmp_path)
    cfg.output_format = "hdf5"
    cfg.unified_hdf5 = True
    engine.start_run(1_000_000)
    # pontos na ordem do sweep: frequência decrescente, valor crescente
    points = [
        OVSItem(freq=freq, value=val)
        for freq, val in ((30.0, 10), (20.0, 20), (10.0, 30))
    ]
    engine.save_overview_hdf5(points, 1)
    engine.close_run()

    path = next(Path(cfg.datadir).glob("*.h5"))
    with h5py.File(path, "r") as handle:
        group = handle["beam_0/band_1/astronomy_data"]
        assert group["frequency"][:].tolist() == [10.0, 20.0, 30.0]
        # as linhas acompanham o reordenamento do eixo
        assert group["data"][0].tolist() == pytest.approx(
            [30 * DB_PER_COUNT, 20 * DB_PER_COUNT, 10 * DB_PER_COUNT], rel=1e-6
        )


def test_nome_do_arquivo_tem_prefixo_e_timestamp(tmp_path) -> None:
    """``<prefix><INSTRUME>_<YYYYmmdd_HHMMSS>.<ext>`` com o instante de criação."""

    engine, cfg, _ = _make_engine(tmp_path)
    cfg.file_prefix = "COLD_"
    ts_us = 1_795_961_358_000_000

    nome_h5 = Path(engine._hdf5_new_path(ts_us)).name
    nome_fits = Path(engine._fits_new_path(ts_us)).name

    assert re.fullmatch(r"COLD_UNIT_\d{8}_\d{6}\.h5", nome_h5), nome_h5
    assert re.fullmatch(r"COLD_UNIT_\d{8}_\d{6}\.fits", nome_fits), nome_fits
    # o carimbo vem do instante de criação (muda com o instante)
    outro = Path(engine._hdf5_new_path(ts_us + 3_600 * 1_000_000)).name
    assert outro != nome_h5


def test_mesmo_prefixo_nao_cria_arquivo_novo(tmp_path) -> None:
    """Com ``filetime=0`` o arquivo vive enquanto o prefixo não muda."""

    h5py = pytest.importorskip("h5py")
    pytest.importorskip("numpy")

    engine, cfg, logs = _make_engine(tmp_path)
    cfg.output_format = "hdf5"
    cfg.filetime = 0
    cfg.file_prefix = "CALLISTO_"

    # tres "etapas" separadas por horas, mesmo prefixo
    for k in range(3):
        base = 1_000_000 + k * 3600 * 1_000_000
        engine.start_run(base)
        engine.write_data_buffer(bytes([1, 2, 3, 4]), base)
        engine.close_run()

    arquivos = sorted(Path(cfg.datadir).glob("*.h5"))
    assert len(arquivos) == 1, arquivos
    with h5py.File(arquivos[0], "r") as handle:
        assert handle["beam_0/band_0/astronomy_data/data"].shape == (6, 2)
    assert not any("Prefixo" in msg for _, msg in logs)


def test_prefixo_diferente_abre_arquivo_novo(tmp_path) -> None:
    """Trocar o prefixo gera um arquivo novo (com o novo prefixo no nome)."""

    pytest.importorskip("h5py")
    pytest.importorskip("numpy")

    engine, cfg, logs = _make_engine(tmp_path)
    cfg.output_format = "hdf5"
    cfg.filetime = 0

    cfg.file_prefix = "COLD_"
    engine.start_run(1_000_000)
    engine.write_data_buffer(bytes([1, 2, 3, 4]), 1_000_000)
    engine.close_run()

    cfg.file_prefix = "HOT_"
    engine.start_run(2_000_000)
    engine.write_data_buffer(bytes([5, 6, 7, 8]), 2_000_000)
    engine.close_run()

    nomes = sorted(p.name for p in Path(cfg.datadir).glob("*.h5"))
    assert len(nomes) == 2, nomes
    assert nomes[0].startswith("COLD_UNIT_")
    assert nomes[1].startswith("HOT_UNIT_")
    assert any("Prefixo" in msg for _, msg in logs)


def test_filetime_positivo_ainda_rotaciona(tmp_path) -> None:
    """Com ``filetime > 0`` a rotação por tempo continua valendo."""

    engine, cfg, _ = _make_engine(tmp_path)
    cfg.filetime = 10
    cfg.file_prefix = "CALLISTO_"
    cfg.output_format = "hdf5"

    engine.start_run(1_000_000)
    primeiro = engine._hdf5_current_path
    engine.start_run(1_000_000 + 5 * 1_000_000)  # 5 s: mesmo arquivo
    assert engine._hdf5_current_path == primeiro
    engine.start_run(1_000_000 + 11 * 1_000_000)  # 11 s: rotaciona
    assert engine._hdf5_current_path != primeiro


def test_hdf5_records_effective_rf_state_per_row(tmp_path) -> None:
    """O ``focuscode`` do pipeline (fsxy) fica em cada varredura, não no cfg."""

    h5py = pytest.importorskip("h5py")
    pytest.importorskip("numpy")

    from callisto.domain import OVSItem  # noqa: F401  (mantém o import local)

    engine, cfg, _ = _make_engine(tmp_path)
    cfg.output_format = "hdf5"
    cfg.filetime = 0
    cfg.focuscode = 59
    cfg.agclevel = 50

    engine.set_rf_state(focuscode=37, agclevel=120)
    engine.start_run(1_000_000)
    engine.write_data_buffer(bytes([1, 2, 3, 4]), 1_000_000)
    engine.write_data_buffer(bytes([5, 6, 7, 8]), 2_000_000)
    engine.close_run()

    path = next(Path(cfg.datadir).glob("*.h5"))
    with h5py.File(path, "r") as handle:
        group = handle["beam_0/band_0/astronomy_data"]
        assert handle.attrs["FOCUSCOD"] == 37
        assert handle.attrs["AGCLEVEL"] == 120
        assert group["focuscode"][:].tolist() == [37, 37, 37, 37]
        assert group["agclevel"][:].tolist() == [120, 120, 120, 120]
        assert group["t_start"][:].tolist() == group["time"][:].tolist()
        assert group.attrs["T_START"] == pytest.approx(float(group["time"][0]))


def test_fits_header_uses_effective_focuscode(tmp_path) -> None:
    fits = pytest.importorskip("astropy.io.fits")

    engine, cfg, _ = _make_engine(tmp_path)
    cfg.focuscode = 59
    cfg.agclevel = 50
    engine.set_rf_state(focuscode=39, agclevel=150)

    engine.write_data_buffer(bytes([1, 2, 3, 4]), 1_000_000)

    with fits.open(engine._fits_current_path) as hdul:
        header = hdul[0].header
    assert header["FOCUSCOD"] == 39
    assert header["AGCLEVEL"] == 150
    assert header["PWM_VAL"] == 150


def test_overview_records_t_start_and_rf_state(tmp_path) -> None:
    h5py = pytest.importorskip("h5py")
    pytest.importorskip("numpy")

    from callisto.domain import OVSItem

    engine, cfg, _ = _make_engine(tmp_path)
    cfg.output_format = "hdf5"
    cfg.unified_hdf5 = True
    cfg.focuscode = 59
    cfg.filetime = 0  # um único arquivo: o teste verifica o overview, não a rotação
    engine.set_rf_state(focuscode=63, agclevel=100)
    engine.start_run(1_700_000_000 * 1_000_000)
    engine.save_overview_hdf5(
        [OVSItem(freq=10.0, value=1), OVSItem(freq=20.0, value=2)],
        1_700_000_100,
        t_start_epoch=1_700_000_060,
    )
    engine.close_run()

    path = next(Path(cfg.datadir).glob("*.h5"))
    with h5py.File(path, "r") as handle:
        group = handle["beam_0/band_1/astronomy_data"]
        assert group["time"][:].tolist() == [1_700_000_100.0]
        assert group["t_start"][:].tolist() == [1_700_000_060.0]
        assert group["focuscode"][:].tolist() == [63]
        assert group["agclevel"][:].tolist() == [100]
        assert group.attrs["T_START"] == pytest.approx(1_700_000_060.0)


def test_standalone_overview_attrs_and_rotation_closes_file(tmp_path) -> None:
    """O arquivo só de OVS usa NCHAN do overview, TYPE/FILETIME e fecha."""

    h5py = pytest.importorskip("h5py")
    pytest.importorskip("numpy")

    from callisto.domain import OVSItem

    engine, cfg, _ = _make_engine(tmp_path)
    cfg.filetime = 10
    cfg.focuscode = 59
    cfg.agclevel = 50
    engine.set_rf_state(focuscode=37)

    points = [OVSItem(freq=10.0, value=1), OVSItem(freq=20.0, value=2)]
    engine.save_overview_hdf5(points, 1_700_000_000, t_start_epoch=1_699_999_960)
    primeiro = Path(engine._ovs_hdf5_current_path)
    engine.save_overview_hdf5(points, 1_700_000_020)  # > filetime: rotaciona
    segundo = Path(engine._ovs_hdf5_current_path)
    assert primeiro != segundo

    with h5py.File(primeiro, "r") as handle:
        assert handle.attrs["TYPE"] == "SPECTRAL_OVERVIEW"
        assert handle.attrs["FILETIME"] == 10
        assert handle.attrs["NCHAN"] == 2
        assert handle.attrs["FOCUSCOD"] == 37
        assert handle.attrs["STATE"] == "closed"
        assert "CLOSED_UTC" in handle.attrs
        assert handle.attrs["DATE-OBS"] == "TS-1699999960000000"

    engine.close_run()
    with h5py.File(segundo, "r") as handle:
        assert handle.attrs["STATE"] == "closed"
        assert "CLOSED_UTC" in handle.attrs


def test_legacy_band_gets_state_columns_on_append(tmp_path) -> None:
    """Arquivo antigo (sem colunas de estado) ganha -1 e t_start=time."""

    h5py = pytest.importorskip("h5py")
    pytest.importorskip("numpy")

    from callisto.domain import OVSItem

    engine, cfg, _ = _make_engine(tmp_path)
    cfg.filetime = 0
    points = [OVSItem(freq=10.0, value=1), OVSItem(freq=20.0, value=2)]
    engine.save_overview_hdf5(points, 100)
    path = Path(engine._ovs_hdf5_current_path)

    with h5py.File(path, "a") as handle:
        group = handle["beam_0/band_1/astronomy_data"]
        for name in ("focuscode", "agclevel", "t_start"):
            del group[name]
        del group.attrs["T_START"]

    engine.set_rf_state(focuscode=39, agclevel=150)
    engine.save_overview_hdf5(points, 200)

    with h5py.File(path, "r") as handle:
        group = handle["beam_0/band_1/astronomy_data"]
        assert group["focuscode"][:].tolist() == [-1, 39]
        assert group["agclevel"][:].tolist() == [-1, 150]
        assert group["t_start"][:].tolist() == [100.0, 200.0]


def test_data_buffer_uses_explicit_timestamps(tmp_path) -> None:
    """Um bloco de N varreduras pode receber os instantes reais medidos."""

    h5py = pytest.importorskip("h5py")
    pytest.importorskip("numpy")

    engine, cfg, _ = _make_engine(tmp_path)
    cfg.output_format = "hdf5"
    cfg.filetime = 0
    base = 1_700_000_000_000_000
    engine.start_run(base)
    engine.write_data_buffer(
        bytes([1, 2, 3, 4]),
        base,
        timestamps_us=[base - 3_000_000, base],
    )
    engine.close_run()

    path = next(Path(cfg.datadir).glob("*.h5"))
    with h5py.File(path, "r") as handle:
        times = handle["beam_0/band_0/astronomy_data/time"][:].tolist()
    assert times == [1_700_000_000.0 - 3.0, 1_700_000_000.0]
