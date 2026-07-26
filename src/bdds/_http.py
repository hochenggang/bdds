"""HTTP 传输层 - Session 管理、请求封装、重试策略"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .errors import BaiduPanAPIError, BaiduPanNetworkError, TokenExpiredError

logger = logging.getLogger("bdds")

_USER_AGENT = "netdisk;2.2.51.6;netdisk;10.0;PC;PC;Mac OS X 10.15.7;en-US"


def _truncate_data(data: Any, max_len: int = 500) -> Any:
    """递归截断超长字符串和二进制数据，用于日志安全输出"""
    if isinstance(data, dict):
        return {k: _truncate_data(v, max_len) for k, v in data.items()}
    if isinstance(data, (list, tuple, set)):
        return [_truncate_data(i, max_len) for i in data]
    if isinstance(data, (bytes, bytearray)):
        return f"<Binary Data: {len(data)} bytes>"
    if isinstance(data, str) and len(data) > max_len:
        return f"{data[:max_len]}... [truncated]"
    return data


class _HttpTransport:
    """封装 requests.Session，提供自动 Token 注入、重试和错误处理"""

    def __init__(
        self,
        max_retries: int = 3,
        timeout: tuple[int, int] = (100, 600),
    ) -> None:
        self._max_retries = max_retries
        self._timeout = timeout
        self._session = self._init_session()
        self._access_token: str | None = None
        self._on_token_expired: Callable[[], str | None] | None = None

    def _init_session(self) -> requests.Session:
        session = requests.Session()
        retries = Retry(
            total=self._max_retries,
            backoff_factor=1,
            status_forcelist=[500, 502, 503, 504],
            allowed_methods=["GET", "POST", "PUT", "DELETE"],
            raise_on_status=True,
        )
        adapter = HTTPAdapter(max_retries=retries)
        session.mount("http://", adapter)
        session.mount("https://", adapter)
        session.headers.update({"User-Agent": _USER_AGENT})
        return session

    @property
    def session(self) -> requests.Session:
        return self._session

    def set_access_token(self, token: str | None) -> None:
        self._access_token = token

    def set_token_expired_callback(self, callback: Callable[[], str | None]) -> None:
        """设置 Token 过期时的刷新回调，回调应返回新的 access_token"""
        self._on_token_expired = callback

    def request(self, method: str, url: str, **kwargs: Any) -> dict | requests.Response:
        """
        核心请求方法：
        1. 自动注入 access_token
        2. 处理网络层错误 (由 Session Retry 处理重试)
        3. 处理业务层错误 (解析 errno)
        4. Token 失效时自动刷新并重试一次
        """
        logger.debug("method:%s url:%s kwargs:%s", method, url, _truncate_data(kwargs))

        if self._session is None:
            raise RuntimeError("Transport is closed, cannot make requests")

        if not self._access_token:
            raise TokenExpiredError("Access token not initialized, please login first")

        params = kwargs.pop("params", {})
        params["access_token"] = self._access_token

        kwargs.setdefault("timeout", self._timeout)

        try:
            response = self._session.request(method, url, params=params, **kwargs)
            response.raise_for_status()

            # 流式响应直接返回
            if kwargs.get("stream"):
                return response  # type: ignore[return-value]

            try:
                data = response.json()
            except (json.JSONDecodeError, ValueError):
                raise BaiduPanAPIError(-1, "Invalid JSON response")
            logger.debug("method:%s url:%s response:%s", method, url, _truncate_data(data))

        except requests.RequestException as e:
            raise BaiduPanNetworkError(
                f"Request failed: {e}", url=url
            ) from e

        # 业务错误检查
        errno = data.get("errno", 0)
        if errno != 0:
            # Token 失效 (errno: -6 或 11)
            if errno in (-6, 11) and self._on_token_expired:
                logger.warning("Token expired during request, refreshing...")
                new_token = self._on_token_expired()
                if new_token:
                    params["access_token"] = new_token
                    try:
                        response = self._session.request(
                            method, url, params=params, **kwargs
                        )
                        response.raise_for_status()
                        data = response.json()
                    except requests.RequestException as e:
                        raise BaiduPanNetworkError(
                            f"Retry after token refresh failed: {e}", url=url
                        ) from e
                    except (json.JSONDecodeError, ValueError):
                        raise BaiduPanAPIError(-1, "Invalid JSON response")

                    if data.get("errno", 0) == 0:
                        return data

                # 刷新后仍失败
                raise BaiduPanAPIError(
                    data.get("errno", errno),
                    data.get("errmsg", "Token refresh failed"),
                    request_id=data.get("request_id", ""),
                )

            raise BaiduPanAPIError(
                errno,
                data.get("errmsg", "Unknown error"),
                request_id=data.get("request_id", ""),
            )

        return data

    def close(self) -> None:
        if self._session is not None:
            self._session.close()
            self._session = None
