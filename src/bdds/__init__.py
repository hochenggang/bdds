"""bdds - 百度网盘 Python SDK (baidu-disk-sdk)

简单、有效、报错清晰的百度网盘同步 SDK。

Usage::

    from pathlib import Path
    from bdds import BaiduPanClient

    with BaiduPanClient(client_id, client_secret, app_name) as client:
        if not client.is_authenticated:
            print(client.auth_url)
            code = input("Enter code: ")
            client.fetch_token(code)

        q = client.quota()
        result = client.upload(Path("file.txt"), remote_path="/docs/file.txt")
        client.download_to_file(dlink, Path("output.txt"))
"""

__version__ = "0.1.0"

from .client import BaiduPanClient
from .errors import (
    BaiduPanAPIError,
    BaiduPanError,
    BaiduPanNetworkError,
    TokenExpiredError,
)
from .models import ApiFileListItem, ApiFileMeta, ApiQuotaInfo, UploadResult

__all__ = [
    # Client
    "BaiduPanClient",
    # Errors
    "BaiduPanError",
    "BaiduPanNetworkError",
    "BaiduPanAPIError",
    "TokenExpiredError",
    # Models
    "UploadResult",
    "ApiFileMeta",
    "ApiFileListItem",
    "ApiQuotaInfo",
]
