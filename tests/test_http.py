"""HTTP 传输层测试"""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import pytest
import requests
import responses

from bdds._http import _HttpTransport, _truncate_data
from bdds.errors import BaiduPanAPIError, BaiduPanNetworkError, TokenExpiredError


class TestTruncateData:
    def test_short_string_unchanged(self):
        assert _truncate_data("hello") == "hello"

    def test_long_string_truncated(self):
        result = _truncate_data("x" * 1000)
        assert "truncated" in result
        assert len(result) < 1000

    def test_bytes_shown_as_binary(self):
        result = _truncate_data(b"\x00" * 100)
        assert "Binary Data" in result
        assert "100 bytes" in result

    def test_dict_values_truncated(self):
        result = _truncate_data({"key": "x" * 1000})
        assert "truncated" in result["key"]

    def test_list_items_truncated(self):
        result = _truncate_data(["x" * 1000])
        assert "truncated" in result[0]

    def test_nested_structure(self):
        data = {"a": [{"b": "x" * 1000}]}
        result = _truncate_data(data)
        assert "truncated" in result["a"][0]["b"]


class TestHttpTransportInit:
    def test_session_created(self):
        transport = _HttpTransport()
        assert transport.session is not None

    def test_custom_params(self):
        transport = _HttpTransport(max_retries=5, timeout=(10, 30))
        assert transport._max_retries == 5
        assert transport._timeout == (10, 30)


class TestHttpTransportRequest:
    @responses.activate
    def test_successful_get(self):
        responses.add(
            responses.GET,
            "https://example.com/api",
            json={"errno": 0, "data": "ok"},
            status=200,
        )

        transport = _HttpTransport(max_retries=0)
        transport.set_access_token("test_token")
        result = transport.request("GET", "https://example.com/api")
        assert result["data"] == "ok"

        # 验证 access_token 被注入
        assert "access_token=test_token" in responses.calls[0].request.url

    @responses.activate
    def test_no_token_raises(self):
        transport = _HttpTransport(max_retries=0)
        with pytest.raises(TokenExpiredError):
            transport.request("GET", "https://example.com/api")

    @responses.activate
    def test_api_error_raised(self):
        responses.add(
            responses.GET,
            "https://example.com/api",
            json={"errno": 31023, "errmsg": "file not found", "request_id": "req1"},
            status=200,
        )

        transport = _HttpTransport(max_retries=0)
        transport.set_access_token("test_token")

        with pytest.raises(BaiduPanAPIError) as exc_info:
            transport.request("GET", "https://example.com/api")

        assert exc_info.value.errno == 31023
        assert exc_info.value.errmsg == "file not found"
        assert exc_info.value.request_id == "req1"

    @responses.activate
    def test_network_error_raised(self):
        responses.add(
            responses.GET,
            "https://example.com/api",
            body=requests.ConnectionError("connection lost"),
        )

        transport = _HttpTransport(max_retries=0)
        transport.set_access_token("test_token")

        with pytest.raises(BaiduPanNetworkError) as exc_info:
            transport.request("GET", "https://example.com/api")

        assert "example.com" in exc_info.value.url

    @responses.activate
    def test_token_expired_auto_refresh(self):
        # 第一次请求返回 token 过期
        responses.add(
            responses.GET,
            "https://example.com/api",
            json={"errno": -6, "errmsg": "token expired"},
            status=200,
        )
        # 刷新 token 后重试成功
        responses.add(
            responses.GET,
            "https://example.com/api",
            json={"errno": 0, "data": "refreshed"},
            status=200,
        )

        transport = _HttpTransport(max_retries=0)
        transport.set_access_token("old_token")

        # 设置 token 过期回调
        callback = MagicMock(return_value="new_token")
        transport.set_token_expired_callback(callback)

        result = transport.request("GET", "https://example.com/api")
        assert result["data"] == "refreshed"
        callback.assert_called_once()

    @responses.activate
    def test_token_expired_callback_fails(self):
        responses.add(
            responses.GET,
            "https://example.com/api",
            json={"errno": -6, "errmsg": "token expired"},
            status=200,
        )

        transport = _HttpTransport(max_retries=0)
        transport.set_access_token("old_token")

        # 回调返回 None（刷新失败）
        callback = MagicMock(return_value=None)
        transport.set_token_expired_callback(callback)

        with pytest.raises(BaiduPanAPIError) as exc_info:
            transport.request("GET", "https://example.com/api")
        assert exc_info.value.errno == -6

    @responses.activate
    def test_invalid_json_response(self):
        responses.add(
            responses.GET,
            "https://example.com/api",
            body="not json",
            status=200,
            content_type="text/plain",
        )

        transport = _HttpTransport(max_retries=0)
        transport.set_access_token("test_token")

        with pytest.raises(BaiduPanAPIError) as exc_info:
            transport.request("GET", "https://example.com/api")
        assert exc_info.value.errno == -1


class TestHttpTransportClose:
    def test_close(self):
        transport = _HttpTransport()
        transport.close()
        assert transport._session is None

    def test_request_after_close_raises(self):
        """close() 后调用 request() 应抛 RuntimeError"""
        transport = _HttpTransport()
        transport.set_access_token("test_token")
        transport.close()

        with pytest.raises(RuntimeError, match="Transport is closed"):
            transport.request("GET", "https://example.com/api")
