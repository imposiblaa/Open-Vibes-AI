import numpy as np

from openvibes import measure
from openvibes.listen import StrikeDetector


def strike(rate, f=(176.3, 704.9, 1951.0), seconds=4.0, amp=0.3):
    t = np.arange(int(rate * seconds)) / rate
    return amp * sum(a * np.exp(-6.9078 / T * t) * np.sin(2 * np.pi * fi * t)
                     for fi, a, T in zip(f, (1, 0.45, 0.3), (30, 8, 2.5)))


def feed(det, x, block=1024):
    out = []
    for i in range(0, len(x), block):
        r = det.push(x[i:i + block])
        if r is not None:
            out.append(r)
    return out


def test_detects_each_strike_once_even_while_ringing():
    rate = 48000
    rng = np.random.default_rng(1)
    quiet = lambda s: 2e-4 * rng.standard_normal(int(rate * s))
    x = np.concatenate([quiet(1.5), strike(rate, seconds=5), strike(rate, seconds=4) + 0.0, quiet(1)])
    x[int(rate * 6.5):int(rate * 10.5)] += strike(rate, seconds=4)  # second strike on top of the first's ring
    det = StrikeDetector(rate, seconds=3)
    recs = feed(det, x)
    assert len(recs) == 2
    ps = measure.analyse_recording(recs[0], rate, expected=[175.4, 701.6, 1954])
    assert [round(p.freq, 1) for p in ps] == [176.3, 704.9, 1951.0]


def test_ignores_room_noise_and_startup_glitch():
    rate = 44100
    rng = np.random.default_rng(2)
    x = 3e-3 * rng.standard_normal(rate * 4)
    x[:200] = 0.5   # a pop as the device opens
    assert feed(StrikeDetector(rate), x) == []


def test_mic_devices_endpoint_degrades_without_portaudio(tmp_path, monkeypatch):
    import builtins
    import pytest
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from openvibes.server.app import create_app
    (tmp_path / "p.toml").write_text('[[bars]]\nnote = "F3"\nlength = 365\nwidth = 57.15\n')
    real = builtins.__import__

    def fake(name, *a, **k):
        if name == "sounddevice":
            raise OSError("PortAudio library not found")
        return real(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", fake)
    r = TestClient(create_app(str(tmp_path / "p.toml"))).get("/api/mic/devices").json()
    assert r["available"] is False and r["devices"] == []
