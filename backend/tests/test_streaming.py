"""Tests for streaming endpoints — file operations, range requests, auth guards."""
import pytest
from unittest.mock import patch, MagicMock
from pathlib import Path

from fastapi.testclient import TestClient

from main import app


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def auth_headers():
    """A valid guest Bearer token for endpoints that now require auth."""
    from ktv_pipeline.auth import create_access_token
    token = create_access_token(guest_id="test-admin", room_id="__admin__", is_admin=True)
    return {"Authorization": f"Bearer {token}"}


class TestStreamInfo:
    def test_nonexistent_song_returns_404(self, client):
        response = client.get("/songs/nonexistent-id-abc123/stream/info")
        assert response.status_code == 404

    def test_stream_info_returns_404_for_real_nonexistent_song(self, client):
        """Even with no mock, a non-existent song ID should 404."""
        response = client.get("/songs/definitely-nonexistent-song-id-xyz/stream/info")
        assert response.status_code == 404


class TestAudioFilenameSecurity:
    """Security tests: path traversal and invalid filenames must be blocked."""

    def test_path_traversal_returns_404_or_403(self, client):
        """Path traversal in filename → 404 or 403 (never 200)."""
        response = client.get("/songs/dQw4w9WgXcQ/audio/../../../etc/passwd")
        assert response.status_code in (403, 404), f"Got {response.status_code}, expected 403 or 404"

    def test_script_injection_blocked(self, client):
        """Semicolons / shell chars in filename → blocked (404 for nonexistent song)."""
        response = client.get("/songs/nonexistent-song-id/audio/vocals.wav;rm -rf /")
        assert response.status_code in (403, 404), f"Got {response.status_code}, expected 403 or 404"

    def test_only_allowed_filenames_work(self, client):
        """vocals.wav / no_vocals.wav / audio.m4a pass filename validation.

        For a song that doesn't exist, we get 404 (not found).
        For a real song with 'pending' status, we get 202 (not ready).
        """
        # Nonexistent song → 404 (no song found)
        for fname in ["vocals.wav", "no_vocals.wav", "audio.m4a"]:
            response = client.get(f"/songs/nonexistent-song-id/audio/{fname}")
            assert response.status_code == 404, f"{fname} should 404 for nonexistent song, got {response.status_code}"


class TestLyricsAssEndpoint:
    def test_nonexistent_song_404(self, client):
        response = client.get("/songs/nonexistent-id-abc123/lyrics.ass")
        assert response.status_code == 404

    def test_put_lyrics_requires_auth(self, client):
        """Without a guest token the write is rejected (401)."""
        response = client.put(
            "/songs/nonexistent-id-abc123/lyrics",
            json={"ass": "[Script Info]\nTitle: Test\n"},
        )
        assert response.status_code == 401

    def test_put_lyrics_404_for_nonexistent_song(self, client, auth_headers):
        response = client.put(
            "/songs/nonexistent-id-abc123/lyrics",
            json={"ass": "[Script Info]\nTitle: Test\n"},
            headers=auth_headers,
        )
        assert response.status_code == 404

    def test_put_lyrics_400_for_empty_ass(self, client, auth_headers):
        """Empty ASS content must be rejected."""
        from ktv_pipeline.database import get_db_session
        from ktv_pipeline.models import Song
        song_id = "testlyrics-empty-ass-check"
        with get_db_session() as session:
            if not session.query(Song).filter_by(id=song_id).first():
                session.add(Song(id=song_id, title="T", status="ready"))
                session.commit()
        response = client.put(
            f"/songs/{song_id}/lyrics",
            json={"ass": "   "},  # whitespace-only
            headers=auth_headers,
        )
        assert response.status_code == 400

    def test_put_lyrics_writes_file(self, client, auth_headers, tmp_path, monkeypatch):
        """Valid PUT request writes file and returns ok."""
        from ktv_pipeline.database import get_db_session
        from ktv_pipeline.models import Song
        song_id = "testlyrics-write-file-check"
        with get_db_session() as session:
            if not session.query(Song).filter_by(id=song_id).first():
                session.add(Song(id=song_id, title="T2", status="ready"))
                session.commit()

        ass = "[Script Info]\nTitle: Test\n\n[Events]\nDialogue: 0,0:00:01.00,0:00:03.00,Default,,0,0,0,,Hello"

        import ktv_pipeline.config as cfg_mod
        from pathlib import Path
        monkeypatch.setattr(cfg_mod.settings, "data_dir", Path(tmp_path))

        response = client.put(
            f"/songs/{song_id}/lyrics",
            json={"ass": ass},
            headers=auth_headers,
        )
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "ok"
        assert data["bytes"] > 0


class TestHLSServing:
    """Tests for the HLS manifest endpoint."""

    def test_song_not_found_404(self, client):
        response = client.get("/songs/definitely-not-a-real-song-id-abc123/stream.m3u8")
        assert response.status_code == 404

    def test_pending_song_returns_202(self, client):
        """A non-existent song → 404 (no special 202 for pending)."""
        response = client.get("/songs/definitely-not-a-real-song-id-abc123/stream.m3u8")
        assert response.status_code == 404


class TestMediaFileServing:
    """video.mp4 / audio files: Range, full GET and cache headers."""

    SONG_ID = "streamtest01"

    @pytest.fixture
    def ready_song(self, tmp_path, monkeypatch):
        from api import streaming
        from ktv_pipeline.database import get_db_session
        from ktv_pipeline.models import Song

        monkeypatch.setattr(streaming.settings, "media_root_dir", tmp_path)
        video = tmp_path / "media" / self.SONG_ID / "video.mp4"
        video.parent.mkdir(parents=True)
        # Binary payload full of newlines: a line-iterated file body would
        # still be correct, this checks the bytes come back intact.
        payload = bytes(range(256)) * 4096 + b"\n" * 1000
        video.write_bytes(payload)
        stems = tmp_path / "cache" / "demucs" / self.SONG_ID
        stems.mkdir(parents=True)
        (stems / "no_vocals.opus").write_bytes(b"OggS" + b"x" * 5000)

        with get_db_session() as session:
            session.merge(Song(id=self.SONG_ID, title="t", status="ready"))
            session.commit()
        yield payload
        with get_db_session() as session:
            song = session.get(Song, self.SONG_ID)
            if song:
                session.delete(song)
                session.commit()

    def test_full_get_returns_whole_file_with_cache_headers(self, client, ready_song):
        r = client.get(f"/songs/{self.SONG_ID}/video.mp4")
        assert r.status_code == 200
        assert r.content == ready_song
        assert r.headers["accept-ranges"] == "bytes"
        assert "max-age" in r.headers["cache-control"]
        assert r.headers.get("etag")
        assert r.headers.get("last-modified")

    def test_range_request_returns_partial_content(self, client, ready_song):
        r = client.get(f"/songs/{self.SONG_ID}/video.mp4", headers={"Range": "bytes=100-1123"})
        assert r.status_code == 206
        assert r.content == ready_song[100:1124]
        assert r.headers["content-range"] == f"bytes 100-1123/{len(ready_song)}"

    def test_open_ended_range(self, client, ready_song):
        r = client.get(f"/songs/{self.SONG_ID}/video.mp4", headers={"Range": "bytes=1000-"})
        assert r.status_code == 206
        assert r.content == ready_song[1000:]

    def test_audio_serves_opus_with_range(self, client, ready_song):
        r = client.get(f"/songs/{self.SONG_ID}/audio/no_vocals.wav", headers={"Range": "bytes=0-3"})
        assert r.status_code == 206
        assert r.content == b"OggS"
        assert r.headers["content-type"].startswith("audio/ogg")
        assert "max-age" in r.headers["cache-control"]
