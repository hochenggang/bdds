"""下载模块测试"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
import requests
import responses

from bdds._http import _HttpTransport
from bdds.download import download
from bdds.errors import BaiduPanNetworkError


DLINK = "https://dlink.example.com/file"


@pytest.fixture
def transport() -> _HttpTransport:
    t = _HttpTransport(max_retries=0, timeout=(5, 10))
    t.set_access_token("test_token")
    return t


class TestDownloadStream:
    @responses.activate
    def test_file_to_none_returns_generator(self, transport: _HttpTransport):
        content = b"hello world data"
        responses.add(
            responses.GET,
            DLINK,
            body=content,
            status=200,
        )

        result = download(transport, DLINK, file_to=None)
        chunks = list(result)
        assert b"".join(chunks) == content

    @responses.activate
    def test_empty_file(self, transport: _HttpTransport):
        responses.add(
            responses.GET,
            DLINK,
            body=b"",
            status=200,
        )

        result = download(transport, DLINK, file_to=None)
        chunks = list(result)
        assert b"".join(chunks) == b""

    @responses.activate
    def test_retry_on_failure(self, transport: _HttpTransport):
        content = b"retry data"
        responses.add(
            responses.GET,
            DLINK,
            body=requests.ConnectionError("lost"),
        )
        responses.add(
            responses.GET,
            DLINK,
            body=content,
            status=200,
        )

        with patch("bdds.download.time.sleep"):
            result = download(transport, DLINK, file_to=None, max_retries=3)
            chunks = list(result)

        assert b"".join(chunks) == content

    @responses.activate
    def test_max_retries_exceeded(self, transport: _HttpTransport):
        responses.add(
            responses.GET,
            DLINK,
            body=requests.ConnectionError("lost"),
        )

        with patch("bdds.download.time.sleep"):
            with pytest.raises(BaiduPanNetworkError) as exc_info:
                result = download(transport, DLINK, file_to=None, max_retries=2)
                list(result)

        assert "Download failed" in str(exc_info.value)


class TestDownloadFile:
    @responses.activate
    def test_download_to_path(self, transport: _HttpTransport, tmp_path: Path):
        content = b"file content here"
        responses.add(
            responses.GET,
            DLINK,
            body=content,
            status=200,
        )

        local_path = tmp_path / "downloaded.bin"
        result = download(transport, DLINK, file_to=local_path)

        assert result == local_path
        assert local_path.read_bytes() == content

    @responses.activate
    def test_creates_parent_dirs(self, transport: _HttpTransport, tmp_path: Path):
        content = b"nested file"
        responses.add(
            responses.GET,
            DLINK,
            body=content,
            status=200,
        )

        local_path = tmp_path / "sub" / "dir" / "file.bin"
        result = download(transport, DLINK, file_to=local_path)
        assert local_path.read_bytes() == content

    def test_file_to_str_raises_typeerror(self, transport: _HttpTransport):
        """file_to 只接受 Path 或 None，str 应报 TypeError"""
        with pytest.raises(TypeError, match="file_to must be Path or None"):
            download(transport, DLINK, file_to="/tmp/out.bin")  # type: ignore

    def test_invalid_chunk_size_raises(self, transport: _HttpTransport):
        """chunk_size <= 0 应报 ValueError"""
        with pytest.raises(ValueError, match="chunk_size must be positive"):
            download(transport, DLINK, file_to=None, chunk_size=0)

        with pytest.raises(ValueError, match="chunk_size must be positive"):
            download(transport, DLINK, file_to=None, chunk_size=-1)
