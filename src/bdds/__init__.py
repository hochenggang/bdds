"""bdds - 百度网盘 Python SDK (baidu-disk-sdk)

简单、有效、报错清晰的百度网盘同步 SDK。

Usage::

    from bdds import BaiduPanClient

    with BaiduPanClient(client_id, client_secret, app_name) as client:
        quota = client.get_quota()
        client.upload(Path("file.txt"), file_to=Path("/docs/file.txt"))
        client.download(dlink, file_to=Path("output.txt"))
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
