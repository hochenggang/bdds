"""上传模块测试"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path, PurePosixPath
from unittest.mock import MagicMock

import pytest
import responses

from bdds._http import _HttpTransport
from bdds.errors import BaiduPanAPIError
from bdds.models import UploadResult
from bdds.upload import (
    BLOCK_SIZE,
    _calculate_bytes_md5_blocks,
    _calculate_file_md5_blocks,
    _get_upload_server,
    upload,
)


@pytest.fixture
def transport() -> _HttpTransport:
    t = _HttpTransport(max_retries=0, timeout=(5, 10))
    t.set_access_token("test_token")
    return t


class TestCalculateFileMd5Blocks:
    def test_small_file_single_block(self, tmp_path: Path):
        f = tmp_path / "small.bin"
        content = b"hello world"
        f.write_bytes(content)

        result = _calculate_file_md5_blocks(f)
        assert len(result) == 1
        assert result[0] == hashlib.md5(content).hexdigest()

    def test_large_file_multiple_blocks(self, tmp_path: Path):
        f = tmp_path / "large.bin"
        block1 = b"\x00" * BLOCK_SIZE
        block2 = b"\x01" * BLOCK_SIZE
        f.write_bytes(block1 + block2)

        result = _calculate_file_md5_blocks(f)
        assert len(result) == 2
        assert result[0] == hashlib.md5(block1).hexdigest()
        assert result[1] == hashlib.md5(block2).hexdigest()

    def test_exact_block_size(self, tmp_path: Path):
        f = tmp_path / "exact.bin"
        content = b"\xAA" * BLOCK_SIZE
        f.write_bytes(content)

        result = _calculate_file_md5_blocks(f)
        assert len(result) == 1


class TestCalculateBytesMd5Blocks:
    def test_small_bytes(self):
        data = b"hello"
        result = _calculate_bytes_md5_blocks(data)
        assert len(result) == 1
        assert result[0] == hashlib.md5(data).hexdigest()

    def test_large_bytes(self):
        data = b"\x00" * (BLOCK_SIZE * 2 + 100)
        result = _calculate_bytes_md5_blocks(data)
        assert len(result) == 3
        assert result[0] == hashlib.md5(data[:BLOCK_SIZE]).hexdigest()
        assert result[1] == hashlib.md5(data[BLOCK_SIZE:BLOCK_SIZE*2]).hexdigest()
        assert result[2] == hashlib.md5(data[BLOCK_SIZE*2:]).hexdigest()


def _add_small_upload_mocks():
    """为小文件上传添加 mock 响应"""
    # precreate
    responses.add(
        responses.POST,
        "https://pan.baidu.com/rest/2.0/xpan/file",
        json={"errno": 0, "uploadid": "uid123", "block_list": [0]},
        status=200,
    )
    # locate upload server
    responses.add(
        responses.GET,
        "https://pan.baidu.com/rest/2.0/xpan/file",
        json={"errno": 0, "servers": [{"server": "https://upload.example.com"}]},
        status=200,
    )
    # direct upload
    responses.add(
        responses.POST,
        "https://upload.example.com/rest/2.0/pcs/file",
        json={
            "errno": 0,
            "fs_id": 456,
            "md5": "md5val",
            "path": "/apps/test/small.txt",
            "size": 5,
        },
        status=200,
    )


class TestUploadWithPath:
    @responses.activate
    def test_small_file(self, tmp_path: Path, transport: _HttpTransport):
        f = tmp_path / "small.txt"
        f.write_text("hello")

        _add_small_upload_mocks()

        result = upload(transport, f, PurePosixPath("/small.txt"), "/apps/test")
        assert isinstance(result, UploadResult)
        assert result.fs_id == 456

    @responses.activate
    def test_large_file(self, tmp_path: Path, transport: _HttpTransport):
        f = tmp_path / "large.bin"
        f.write_bytes(b"\x00" * (BLOCK_SIZE + 1))

        # precreate
        responses.add(
            responses.POST,
            "https://pan.baidu.com/rest/2.0/xpan/file",
            json={"errno": 0, "uploadid": "uid456", "block_list": [0, 1]},
            status=200,
        )
        # locate upload server
        responses.add(
            responses.GET,
            "https://pan.baidu.com/rest/2.0/xpan/file",
            json={"errno": 0, "servers": [{"server": "https://upload.example.com"}]},
            status=200,
        )
        # part uploads (2 parts)
        for _ in range(2):
            responses.add(
                responses.POST,
                "https://upload.example.com/rest/2.0/pcs/superfile2",
                json={"errno": 0},
                status=200,
            )
        # merge
        responses.add(
            responses.POST,
            "https://pan.baidu.com/rest/2.0/xpan/file",
            json={
                "errno": 0,
                "fs_id": 789,
                "md5": "merged_md5",
                "path": "/apps/test/large.bin",
                "size": BLOCK_SIZE + 1,
            },
            status=200,
        )

        result = upload(transport, f, PurePosixPath("/large.bin"), "/apps/test")
        assert result.fs_id == 789

    def test_file_not_found(self, transport: _HttpTransport):
        with pytest.raises(FileNotFoundError):
            upload(transport, Path("/nonexistent/file.txt"), PurePosixPath("/file.txt"), "/apps/test")


class TestUploadWithBytes:
    @responses.activate
    def test_small_bytes(self, transport: _HttpTransport):
        _add_small_upload_mocks()

        result = upload(transport, b"hello", PurePosixPath("/small.txt"), "/apps/test")
        assert isinstance(result, UploadResult)
        assert result.fs_id == 456

    @responses.activate
    def test_large_bytes(self, transport: _HttpTransport):
        data = b"\x00" * (BLOCK_SIZE + 1)

        # precreate
        responses.add(
            responses.POST,
            "https://pan.baidu.com/rest/2.0/xpan/file",
            json={"errno": 0, "uploadid": "uid456", "block_list": [0, 1]},
            status=200,
        )
        # locate upload server
        responses.add(
            responses.GET,
            "https://pan.baidu.com/rest/2.0/xpan/file",
            json={"errno": 0, "servers": [{"server": "https://upload.example.com"}]},
            status=200,
        )
        # part uploads
        for _ in range(2):
            responses.add(
                responses.POST,
                "https://upload.example.com/rest/2.0/pcs/superfile2",
                json={"errno": 0},
                status=200,
            )
        # merge
        responses.add(
            responses.POST,
            "https://pan.baidu.com/rest/2.0/xpan/file",
            json={"errno": 0, "fs_id": 789, "md5": "m", "path": "/apps/test/f", "size": BLOCK_SIZE + 1},
            status=200,
        )

        result = upload(transport, data, PurePosixPath("/f"), "/apps/test")
        assert result.fs_id == 789


class TestUploadWithGenerator:
    @responses.activate
    def test_small_generator(self, transport: _HttpTransport):
        _add_small_upload_mocks()

        def gen():
            yield b"hello"

        result = upload(transport, gen(), PurePosixPath("/small.txt"), "/apps/test")
        assert isinstance(result, UploadResult)

    @responses.activate
    def test_multi_chunk_generator(self, transport: _HttpTransport):
        # 生成超过 BLOCK_SIZE 的数据
        # precreate
        responses.add(
            responses.POST,
            "https://pan.baidu.com/rest/2.0/xpan/file",
            json={"errno": 0, "uploadid": "uid", "block_list": [0, 1]},
            status=200,
        )
        # locate upload server
        responses.add(
            responses.GET,
            "https://pan.baidu.com/rest/2.0/xpan/file",
            json={"errno": 0, "servers": [{"server": "https://upload.example.com"}]},
            status=200,
        )
        # part uploads
        for _ in range(2):
            responses.add(
                responses.POST,
                "https://upload.example.com/rest/2.0/pcs/superfile2",
                json={"errno": 0},
                status=200,
            )
        # merge
        responses.add(
            responses.POST,
            "https://pan.baidu.com/rest/2.0/xpan/file",
            json={"errno": 0, "fs_id": 999, "md5": "m", "path": "/apps/test/f", "size": BLOCK_SIZE + 100},
            status=200,
        )

        def gen():
            yield b"\x00" * BLOCK_SIZE
            yield b"\x01" * 100

        result = upload(transport, gen(), PurePosixPath("/f"), "/apps/test")
        assert result.fs_id == 999


class TestUploadInvalidType:
    def test_invalid_file_from_type(self, transport: _HttpTransport):
        with pytest.raises(TypeError, match="file_from must be"):
            upload(transport, "invalid_string", PurePosixPath("/f"), "/apps/test")  # type: ignore


class TestUploadEmptyData:
    def test_empty_file_raises(self, transport: _HttpTransport, tmp_path: Path):
        """上传空文件 (0 bytes) 应抛 ValueError"""
        f = tmp_path / "empty.bin"
        f.write_bytes(b"")
        with pytest.raises(ValueError, match="Cannot upload empty file"):
            upload(transport, f, PurePosixPath("/empty.bin"), "/apps/test")

    def test_empty_bytes_raises(self, transport: _HttpTransport):
        """上传空 bytes 应抛 ValueError"""
        with pytest.raises(ValueError, match="Cannot upload empty data"):
            upload(transport, b"", PurePosixPath("/empty.bin"), "/apps/test")

    def test_empty_generator_raises(self, transport: _HttpTransport):
        """上传空生成器应抛 ValueError"""
        def empty_gen():
            return
            yield  # 使其成为生成器

        with pytest.raises(ValueError, match="Cannot upload empty generator"):
            upload(transport, empty_gen(), PurePosixPath("/empty.bin"), "/apps/test")


class TestUploadRemotePath:
    @responses.activate
    def test_to_path_prefix(self, tmp_path: Path, transport: _HttpTransport):
        """to 路径被拼在 pan_dir_base 之后"""
        f = tmp_path / "test.txt"
        f.write_text("hi")

        _add_small_upload_mocks()

        result = upload(transport, f, PurePosixPath("/sub/test.txt"), "/apps/myapp")
        # 验证 precreate 请求中 path 包含完整路径
        precreate_body = responses.calls[0].request.body
        if isinstance(precreate_body, str):
            # path 为 /apps/myapp/sub/test.txt
            assert "apps" in precreate_body and "sub" in precreate_body and "test.txt" in precreate_body


class TestGetUploadServer:
    @responses.activate
    def test_prefer_https(self, transport: _HttpTransport):
        responses.add(
            responses.GET,
            "https://pan.baidu.com/rest/2.0/xpan/file",
            json={
                "errno": 0,
                "servers": [
                    {"server": "http://upload1.example.com"},
                    {"server": "https://upload2.example.com"},
                ],
            },
            status=200,
        )

        host = _get_upload_server(transport, "/apps/test/f.txt", "uid")
        assert host == "https://upload2.example.com"

    @responses.activate
    def test_no_https_available(self, transport: _HttpTransport):
        responses.add(
            responses.GET,
            "https://pan.baidu.com/rest/2.0/xpan/file",
            json={
                "errno": 0,
                "servers": [{"server": "http://upload1.example.com"}],
            },
            status=200,
        )

        host = _get_upload_server(transport, "/apps/test/f.txt", "uid")
        assert host == "http://upload1.example.com"

    @responses.activate
    def test_no_server_raises(self, transport: _HttpTransport):
        responses.add(
            responses.GET,
            "https://pan.baidu.com/rest/2.0/xpan/file",
            json={"errno": 0, "servers": []},
            status=200,
        )

        with pytest.raises(BaiduPanAPIError) as exc_info:
            _get_upload_server(transport, "/apps/test/f.txt", "uid")
        assert "No upload server" in str(exc_info.value)

    @responses.activate
    def test_server_missing_key_raises(self, transport: _HttpTransport):
        """servers 列表中的条目缺少 server 字段应报错"""
        responses.add(
            responses.GET,
            "https://pan.baidu.com/rest/2.0/xpan/file",
            json={"errno": 0, "servers": [{"port": 443}]},  # 缺少 server 键
            status=200,
        )

        with pytest.raises(BaiduPanAPIError) as exc_info:
            _get_upload_server(transport, "/apps/test/f.txt", "uid")
        assert "No valid upload server" in str(exc_info.value)
