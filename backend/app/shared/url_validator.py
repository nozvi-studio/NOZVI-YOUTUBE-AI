import ipaddress
from urllib.parse import urlparse

ALLOWED_YOUTUBE_DOMAINS = ("youtube.com", "googlevideo.com")


def validate_outbound_https_url(
    url: str,
    *,
    allowed_hosts: tuple[str, ...],
    enforce_default_port: bool = False,
    invalid_url_message: str = "URL đích không hợp lệ.",
    non_https_message: str = "Chỉ chấp nhận đường dẫn HTTPS.",
    embedded_creds_message: str = "URL đích không được phép chứa thông tin xác thực nhúng.",
    missing_host_message: str = "Thiếu tên miền hợp lệ trong URL đích.",
    ip_literal_message: str = "Không cho phép truy cập trực tiếp địa chỉ IP.",
    invalid_port_message: str = "Cổng kết nối không hợp lệ.",
    disallowed_host_message: str = "Tên miền đích không thuộc danh sách được phép.",
) -> str:
    """Validate an outbound HTTPS URL against host allowlist & SSRF bypasses."""
    if not isinstance(url, str) or not url.strip():
        raise ValueError(invalid_url_message)

    clean_url = url.strip()
    parsed = urlparse(clean_url)

    if parsed.scheme.lower() != "https":
        raise ValueError(non_https_message)

    if parsed.username or parsed.password:
        raise ValueError(embedded_creds_message)

    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname:
        raise ValueError(missing_host_message)

    try:
        ipaddress.ip_address(hostname)
    except ValueError:
        pass
    else:
        raise ValueError(ip_literal_message)

    if enforce_default_port and parsed.port not in (None, 443):
        raise ValueError(invalid_port_message)

    is_allowed = any(
        hostname == domain or hostname.endswith(f".{domain}")
        for domain in allowed_hosts
    )
    if not is_allowed:
        raise ValueError(disallowed_host_message)

    return clean_url


def validate_outbound_youtube_url(url: str) -> str:
    """Validate outbound HTTPS URL against YouTube/GoogleVideo allowlist (anti-SSRF)."""
    return validate_outbound_https_url(
        url,
        allowed_hosts=ALLOWED_YOUTUBE_DOMAINS,
        enforce_default_port=False,
        invalid_url_message="URL đích không hợp lệ.",
        non_https_message="Chỉ chấp nhận đường dẫn HTTPS cho truy vấn YouTube.",
        embedded_creds_message="URL đích không được phép chứa thông tin xác thực nhúng.",
        missing_host_message="Thiếu tên miền hợp lệ trong URL đích.",
        ip_literal_message="Không cho phép truy cập trực tiếp địa chỉ IP.",
        disallowed_host_message="Tên miền đích không thuộc danh sách YouTube được phép.",
    )
