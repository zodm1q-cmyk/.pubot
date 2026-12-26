import pytest

from telegram_upload import send_download_file


class FakeChat:
    def __init__(self):
        self.calls = []

    async def send_document(self, **kwargs):
        self.calls.append(("document", kwargs))

    async def send_video(self, **kwargs):
        self.calls.append(("video", kwargs))


@pytest.mark.asyncio
async def test_file_over_50mb_is_sent_as_single_document(tmp_path, monkeypatch):
    monkeypatch.setenv("TELEGRAM_UPLOAD_MAX_MB", "1900")
    file_path = tmp_path / "large.bin"
    with file_path.open("wb") as stream:
        stream.truncate(60_000_000)

    chat = FakeChat()
    progress = []

    async def callback(done, total):
        progress.append((done, total))

    result = await send_download_file(
        chat, file_path, title="Large test", file_format="audio",
        progress_callback=callback,
    )

    assert len(chat.calls) == 1
    kind, kwargs = chat.calls[0]
    assert kind == "document"
    assert kwargs["document"] == file_path.resolve()
    assert kwargs["filename"] == "large.bin"
    assert result["split"] is False
    assert result["size_bytes"] == 60_000_000
    assert result["upload_mode"] == "local-file-uri"
    assert progress == [(0, 1), (1, 1)]


@pytest.mark.asyncio
async def test_file_over_one_gigabyte_is_sent_as_one_item(tmp_path, monkeypatch):
    monkeypatch.setenv("TELEGRAM_UPLOAD_MAX_MB", "1900")
    file_path = tmp_path / "large-over-1gb.mp4"
    with file_path.open("wb") as stream:
        stream.truncate(1_200_000_000)

    chat = FakeChat()
    result = await send_download_file(
        chat, file_path, title="1.2 GB test", file_format="video"
    )

    assert len(chat.calls) == 1
    kind, kwargs = chat.calls[0]
    assert kind == "video"
    assert kwargs["video"] == file_path.resolve()
    assert result["size_bytes"] == 1_200_000_000
    assert result["parts"] == 1
    assert result["split"] is False


@pytest.mark.asyncio
async def test_mp4_uses_send_video_with_path(tmp_path, monkeypatch):
    monkeypatch.setenv("TELEGRAM_UPLOAD_MAX_MB", "1900")
    file_path = tmp_path / "clip.mp4"
    file_path.write_bytes(b"video")
    chat = FakeChat()

    result = await send_download_file(
        chat, file_path, title="Clip", file_format="video",
        video_meta={"duration": 12, "width": 1920, "height": 1080},
    )

    kind, kwargs = chat.calls[0]
    assert kind == "video"
    assert kwargs["video"] == file_path.resolve()
    assert kwargs["duration"] == 12
    assert result["media_type"] == "video"


@pytest.mark.asyncio
async def test_file_above_configured_limit_is_rejected(tmp_path, monkeypatch):
    monkeypatch.setenv("TELEGRAM_UPLOAD_MAX_MB", "1")
    file_path = tmp_path / "too-large.bin"
    with file_path.open("wb") as stream:
        stream.truncate(1_000_001)

    chat = FakeChat()
    with pytest.raises(ValueError, match="configured Local Bot API upload limit"):
        await send_download_file(chat, file_path, title="Too large", file_format="audio")
    assert chat.calls == []


@pytest.mark.asyncio
async def test_invalid_upload_limit_is_rejected(tmp_path, monkeypatch):
    monkeypatch.setenv("TELEGRAM_UPLOAD_MAX_MB", "2001")
    file_path = tmp_path / "small.bin"
    file_path.write_bytes(b"data")

    with pytest.raises(ValueError, match="between 1 and 2000 MB"):
        await send_download_file(FakeChat(), file_path, title="Small", file_format="audio")
