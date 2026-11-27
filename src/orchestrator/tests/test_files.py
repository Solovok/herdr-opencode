"""Tests for files exchanged between Telegram and sessions."""

import os
import time
from types import SimpleNamespace

import pytest

from app.core.config import settings
from app.services.file_service import FileService, FileServiceError


@pytest.fixture
def files_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "files_dir", str(tmp_path / "files"))
    monkeypatch.setattr(settings, "files_local_machine_id", "desktop")
    return tmp_path


@pytest.fixture
def session(tmp_path):
    work = tmp_path / "project"
    work.mkdir()
    return SimpleNamespace(
        id="sess-1",
        owner_machine_id="desktop",
        working_dir=str(work),
    )


def test_inbox_saves_file(files_dir, session):
    service = FileService()

    saved = service.save_inbox(session, "ТЗ (v2).xlsx", b"data")

    assert saved["size"] == 4
    assert saved["name"].endswith("ТЗ (v2).xlsx")
    assert os.path.isfile(saved["path"])


def test_inbox_rejects_oversized_file(files_dir, session, monkeypatch):
    monkeypatch.setattr(settings, "files_max_inbox_mb", 1)
    service = FileService()

    with pytest.raises(FileServiceError, match="больше"):
        service.save_inbox(session, "big.bin", b"x" * (1024 * 1024 + 1))


def test_inbox_rejects_remote_machine(files_dir, session):
    session.owner_machine_id = "worker"

    with pytest.raises(FileServiceError, match="только для сессий"):
        FileService().save_inbox(session, "a.txt", b"x")


def test_outbound_accepts_relative_and_absolute(files_dir, session):
    work = session.working_dir
    relative = os.path.join(work, "out", "report.pdf")
    os.makedirs(os.path.dirname(relative))
    with open(relative, "wb") as fh:
        fh.write(b"%PDF-1.4")

    service = FileService()
    staged = service.stage_outbound(session, "out/report.pdf", "готово")
    assert staged["name"] == "report.pdf"
    assert staged["caption"] == "готово"
    assert staged["size"] == 8

    staged_abs = service.stage_outbound(session, relative, None)
    assert staged_abs["token"] != staged["token"]


def test_outbound_rejects_path_outside_working_dir(files_dir, session, tmp_path):
    outside = tmp_path / "secret.txt"
    outside.write_text("secret")

    with pytest.raises(FileServiceError, match="вне рабочей папки"):
        FileService().stage_outbound(session, str(outside), None)


def test_outbound_rejects_symlink_escape(files_dir, session, tmp_path):
    outside = tmp_path / "secret.txt"
    outside.write_text("secret")
    link = os.path.join(session.working_dir, "link.txt")
    os.symlink(outside, link)

    with pytest.raises(FileServiceError, match="вне рабочей папки"):
        FileService().stage_outbound(session, "link.txt", None)


def test_outbound_rejects_unknown_extension(files_dir, session):
    path = os.path.join(session.working_dir, "run.sh")
    with open(path, "wb") as fh:
        fh.write(b"echo hi")

    with pytest.raises(FileServiceError, match="не разрешён"):
        FileService().stage_outbound(session, "run.sh", None)


def test_outbound_rejects_directory(files_dir, session):
    os.makedirs(os.path.join(session.working_dir, "dir.pdf"))
    with pytest.raises(FileServiceError, match="обычный файл"):
        FileService().stage_outbound(session, "dir.pdf", None)


def test_staged_file_download_and_expiry(files_dir, session, monkeypatch):
    path = os.path.join(session.working_dir, "report.pdf")
    with open(path, "wb") as fh:
        fh.write(b"%PDF-1.4")

    service = FileService()
    staged = service.stage_outbound(session, "report.pdf", None)

    served, name = service.open_outbound(staged["token"])
    assert name == "report.pdf"
    assert served.read_bytes() == b"%PDF-1.4"

    old = time.time() - 7200
    os.utime(served, (old, old))
    with pytest.raises(FileServiceError, match="Срок ссылки"):
        service.open_outbound(staged["token"])


def test_unknown_token_is_rejected(files_dir):
    with pytest.raises(FileServiceError):
        FileService().open_outbound("../../etc/passwd")
