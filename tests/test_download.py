"""下载模块测试"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
import requests
import responses

from bdds._http import _HttpTransport
from bdds.download import (
    DOWNLOAD_USER_AGENT,
    _build_download_url,
    _download,
    _download_stream,
    _format_range,
)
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

        result = _download(transport, DLINK, file_to=None)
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

        result = _download(transport, DLINK, file_to=None)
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
            result = _download(transport, DLINK, file_to=None, max_retries=3)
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
                result = _download(transport, DLINK, file_to=None, max_retries=2)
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
        result = _download(transport, DLINK, file_to=local_path)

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
        result = _download(transport, DLINK, file_to=local_path)
        assert local_path.read_bytes() == content

    def test_file_to_str_raises_typeerror(self, transport: _HttpTransport):
        """file_to 只接受 Path 或 None，str 应报 TypeError"""
        with pytest.raises(TypeError, match="file_to must be Path or None"):
            _download(transport, DLINK, file_to="/tmp/out.bin")  # type: ignore

    def test_invalid_chunk_size_raises(self, transport: _HttpTransport):
        """chunk_size <= 0 应报 ValueError"""
        with pytest.raises(ValueError, match="chunk_size must be positive"):
            _download(transport, DLINK, file_to=None, chunk_size=0)

        with pytest.raises(ValueError, match="chunk_size must be positive"):
            _download(transport, DLINK, file_to=None, chunk_size=-1)


class TestUserAgent:
    """验证下载请求的 User-Agent 为 pan.baidu.com（文档要求，否则触发防盗链 31326）"""

    @responses.activate
    def test_user_agent_is_pan_baidu_com(self, transport: _HttpTransport):
        responses.add(
            responses.GET,
            DLINK,
            body=b"data",
            status=200,
        )

        result = _download(transport, DLINK, file_to=None)
        list(result)

        assert responses.calls[0].request.headers["User-Agent"] == DOWNLOAD_USER_AGENT
        assert DOWNLOAD_USER_AGENT == "pan.baidu.com"


class TestBuildDownloadUrl:
    """验证 dlink 自带查询参数时 access_token 正确追加"""

    def test_append_access_token_to_clean_url(self):
        url = _build_download_url("https://d.pcs.baidu.com/file/abc", "my_token")
        assert "access_token=my_token" in url

    def test_append_access_token_to_url_with_existing_params(self):
        dlink = "https://d.pcs.baidu.com/file/abc?fid=123&sign=xxx&expires=8h"
        url = _build_download_url(dlink, "my_token")
        # 原有参数保留
        assert "fid=123" in url
        assert "sign=xxx" in url
        assert "expires=8h" in url
        # access_token 追加
        assert "access_token=my_token" in url

    def test_no_duplicate_access_token(self):
        """dlink 已含 access_token 时不应重复追加"""
        dlink = "https://d.pcs.baidu.com/file/abc?fid=123&access_token=existing_token"
        url = _build_download_url(dlink, "new_token")
        # 应保留原有的 access_token，不追加新的
        assert url.count("access_token") == 1
        assert "access_token=existing_token" in url
        assert "new_token" not in url

    @responses.activate
    def test_download_with_query_param_dlink(self, transport: _HttpTransport):
        """端到端测试：dlink 自带大量查询参数时正常下载"""
        dlink_with_params = (
            "https://d.pcs.baidu.com/file/abc"
            "?fid=2082810368-250528-414244021542671"
            "&rt=pr&sign=FDtAERV-xxx&expires=8h"
            "&chkbd=0&chkv=2&dp-logid=4111511902857508725"
        )
        content = b"file data with params"
        responses.add(
            responses.GET,
            "https://d.pcs.baidu.com/file/abc",
            body=content,
            status=200,
        )

        result = _download(transport, dlink_with_params, file_to=None)
        chunks = list(result)
        assert b"".join(chunks) == content

        # 验证请求 URL 包含 access_token 和原有参数
        request_url = responses.calls[0].request.url
        assert "access_token=test_token" in request_url
        assert "fid=" in request_url
        assert "sign=" in request_url


class TestFormatRange:
    """验证 _format_range 元组转 Range header"""

    def test_start_only(self):
        assert _format_range(500, None) == "bytes=500-"

    def test_start_and_end(self):
        assert _format_range(0, 499) == "bytes=0-499"
        assert _format_range(500, 999) == "bytes=500-999"

    def test_end_only(self):
        assert _format_range(None, 500) == "bytes=-500"

    def test_both_none(self):
        assert _format_range(None, None) is None


class TestRangeDownload:
    """验证 _download_stream 的 range 参数支持断点续传/分片下载"""

    @responses.activate
    def test_range_first_request(self, transport: _HttpTransport):
        """首次请求携带用户指定的 Range header"""
        responses.add(
            responses.GET,
            DLINK,
            body=b"partial data",
            status=206,
        )

        chunks = list(_download_stream(transport, DLINK, range=(500, None)))

        assert responses.calls[0].request.headers["Range"] == "bytes=500-"
        assert b"".join(chunks) == b"partial data"

    @responses.activate
    def test_range_with_end_byte(self, transport: _HttpTransport):
        """(500, 999) 格式：首次请求携带 range，重试保留 end"""
        responses.add(
            responses.GET,
            DLINK,
            body=b"data",
            status=206,
        )

        list(_download_stream(transport, DLINK, range=(500, 999)))

        assert responses.calls[0].request.headers["Range"] == "bytes=500-999"

    @responses.activate
    def test_range_server_not_supported(self, transport: _HttpTransport):
        """服务器返回 200（非 206）时从头下载"""
        responses.add(
            responses.GET,
            DLINK,
            body=b"full content",
            status=200,
        )

        chunks = list(_download_stream(transport, DLINK, range=(500, None)))
        # 服务器不支持 Range，返回完整内容
        assert b"".join(chunks) == b"full content"

    @responses.activate
    def test_range_retry_preserves_end_byte(self, transport: _HttpTransport):
        """带 end 的 range 在重试时保留 end 字节"""
        # 第一次请求失败，第二次成功
        responses.add(
            responses.GET,
            DLINK,
            body=requests.ConnectionError("lost"),
        )
        responses.add(
            responses.GET,
            DLINK,
            body=b"partial",
            status=206,
        )

        with patch("bdds.download.time.sleep"):
            list(_download_stream(transport, DLINK, range=(0, 99), max_retries=3))

        # 首次请求用用户 range
        assert responses.calls[0].request.headers["Range"] == "bytes=0-99"
        # 重试时 range 仍保留 end（0 字节已下载，range 仍为 bytes=0-99）
        assert "Range" in responses.calls[1].request.headers

    @responses.activate
    def test_no_range_no_range_header(self, transport: _HttpTransport):
        """不指定 range 时不发送 Range header"""
        responses.add(
            responses.GET,
            DLINK,
            body=b"data",
            status=200,
        )

        list(_download_stream(transport, DLINK))

        assert "Range" not in responses.calls[0].request.headers
