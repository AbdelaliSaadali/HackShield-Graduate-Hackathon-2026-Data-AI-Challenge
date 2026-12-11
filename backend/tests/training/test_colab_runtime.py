"""Colab plumbing: Drive mirroring, resume, config lock, credential hygiene."""

from __future__ import annotations

import os
import sys
import types

import pytest

import colab_runtime as cr


def test_mirror_copies_only_settled_files_and_prunes(tmp_path):
    src, dst = tmp_path / "local", tmp_path / "drive"
    src.mkdir()
    m = cr.DriveMirror(src, dst, settle=10, keep_ckpts=2)
    (src / "metrics.csv").write_text("epoch,map\n0,0.1\n")
    (src / "notes.bin").write_text("ignored pattern")
    m.scan(now=0)
    assert not dst.exists() or not any(dst.iterdir())  # first sighting: not yet settled
    m.scan(now=5)
    assert not (dst / "metrics.csv").exists()
    m.scan(now=11)
    assert (dst / "metrics.csv").read_text().endswith("0.1\n") and not (dst / "notes.bin").exists()
    (src / "metrics.csv").write_text("epoch,map\n0,0.1\n1,0.2\n")  # file changes -> timer restarts
    m.scan(now=12)
    assert (dst / "metrics.csv").read_text().count("\n") == 2
    m.scan(now=30)
    assert (dst / "metrics.csv").read_text().count("\n") == 3
    for e in range(5):
        (src / f"checkpoint_{e:04d}.ckpt").write_bytes(b"x" * (e + 1))
    (src / "last.ckpt").write_bytes(b"last")
    m.scan(force=True)
    assert sorted(p.name for p in dst.glob("*.ckpt")) == ["checkpoint_0003.ckpt", "checkpoint_0004.ckpt", "last.ckpt"]
    assert not list(dst.glob("*.partial"))


def test_resume_picks_newest_full_checkpoint(tmp_path):
    assert cr.find_resume_checkpoint(tmp_path) is None
    for name, t in (("checkpoint_0004.ckpt", 100), ("last.ckpt", 200), ("checkpoint_best_total.pth", 300)):
        p = tmp_path / name
        p.write_bytes(b"x")
        os.utime(p, (t, t))
    (tmp_path / "empty.ckpt").write_bytes(b"")
    assert cr.find_resume_checkpoint(tmp_path).name == "last.ckpt"  # .pth files restart the optimizer


def test_restore_round_trip(tmp_path):
    (tmp_path / "drive" / "sub").mkdir(parents=True)
    (tmp_path / "drive" / "sub" / "last.ckpt").write_bytes(b"abc")
    (tmp_path / "drive" / "half.ckpt.partial").write_bytes(b"incomplete")
    assert cr.restore(tmp_path / "drive", tmp_path / "local") == 1
    assert (tmp_path / "local" / "sub" / "last.ckpt").read_bytes() == b"abc"
    assert cr.restore(tmp_path / "drive", tmp_path / "local") == 0


def test_config_lock_refuses_changed_settings(tmp_path):
    f = tmp_path / "config.lock.json"
    cfg = {"model": "small", "epochs": 30, "seed": 42}
    fp = cr.lock_config(f, cfg)
    assert cr.lock_config(f, dict(cfg)) == fp
    with pytest.raises(RuntimeError, match="epochs"):
        cr.lock_config(f, {**cfg, "epochs": 31})


@pytest.fixture
def fake_colab(monkeypatch):
    secrets = {"KAGGLE_USERNAME": "alice-example", "KAGGLE_KEY": "s3cr3t-value-123"}
    userdata = types.SimpleNamespace(get=lambda k: secrets[k] if k in secrets else (_ for _ in ()).throw(KeyError(k)))
    colab = types.ModuleType("google.colab")
    colab.userdata = userdata
    google = types.ModuleType("google")
    google.colab = colab
    monkeypatch.setitem(sys.modules, "google", google)
    monkeypatch.setitem(sys.modules, "google.colab", colab)
    for k in ("KAGGLE_USERNAME", "KAGGLE_KEY", "KAGGLE_API_TOKEN"):
        monkeypatch.delenv(k, raising=False)
    return secrets


def test_kaggle_credentials_are_scoped_and_never_returned(fake_colab):
    with cr.kaggle_credentials() as mode:
        assert mode == "username_key"  # only the mode is exposed, never a value
        assert os.environ["KAGGLE_KEY"] == fake_colab["KAGGLE_KEY"]
    assert "KAGGLE_KEY" not in os.environ and "KAGGLE_USERNAME" not in os.environ


def test_kaggle_credentials_cleaned_even_on_error(fake_colab):
    with pytest.raises(ValueError), cr.kaggle_credentials():
        raise ValueError("download failed")
    assert "KAGGLE_KEY" not in os.environ


def test_no_secrets_outside_colab(monkeypatch):
    monkeypatch.setitem(sys.modules, "google.colab", None)  # import fails -> not on Colab
    with cr.kaggle_credentials() as mode:
        assert mode == "none"


def test_environment_report_runs_without_gpu():
    env = cr.environment()
    assert env["python"] and env["gpu"]["available"] in (True, False)


def test_safe_extract_zip_refuses_traversal_and_bombs(tmp_path):
    import zipfile

    good = tmp_path / "good.zip"
    with zipfile.ZipFile(good, "w") as z:
        z.writestr("vehide/0Train_via_annos.json", "{}")
    assert cr.safe_extract_zip(good, tmp_path / "out") == 1
    evil = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil, "w") as z:
        z.writestr("../../escape.txt", "x")
    with pytest.raises(ValueError, match="unsafe"):
        cr.safe_extract_zip(evil, tmp_path / "out2")
    assert not (tmp_path / "escape.txt").exists()
    with pytest.raises(ValueError, match="limit"):
        cr.safe_extract_zip(good, tmp_path / "out3", max_bytes=1)


def test_tar_round_trip(tmp_path):
    (tmp_path / "d" / "train").mkdir(parents=True)
    (tmp_path / "d" / "train" / "a.jpg").write_bytes(b"jpg")
    cr.tar_dir(tmp_path / "d", tmp_path / "cache.tar")
    cr.untar(tmp_path / "cache.tar", tmp_path / "restored")
    assert (tmp_path / "restored" / "train" / "a.jpg").read_bytes() == b"jpg"
