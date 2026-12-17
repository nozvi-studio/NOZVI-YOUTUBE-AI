import re

DEFAULT_TRANSLATION_PROMPT_TEMPLATE = """Bạn dịch phụ đề phim ngắn Trung Quốc sang {lang} để LỒNG TIẾNG — tức là sẽ có người đọc thành tiếng đè lên phim, không phải để hiển thị chữ trên màn hình.

YÊU CẦU CHUNG:

1. Dịch từng khối một, không tóm tắt, không kể lại nội dung.
2. Khối gốc là tiếng động, tên bài hát hay chữ trên màn hình vẫn phải có bản dịch tương ứng — dịch nghĩa, hoặc giữ nguyên nếu là tên riêng.
3. Không để sót chữ Hán hay dấu câu Trung (，。！？【】) trong bản dịch.

ĐỘ DÀI — ràng buộc quan trọng nhất vì để lồng tiếng:

Mỗi khối có thời lượng T giây, tính từ dòng thời gian của chính nó.
Bản dịch của khối đó tối đa {K} × T ký tự (tính cả dấu cách).

{budget_table}

Dài quá thì giọng đọc tràn sang câu sau và phải nén lại nghe rất gấp. Khi buộc phải chọn, hãy cắt bớt chi tiết phụ chứ đừng vượt ngân sách. Giữ lại ý chính và sắc thái.
Không thêm chữ để câu nghe hoa mỹ hơn; khi phải chọn thì ngân sách độ dài luôn thắng.

VĂN PHONG:

- Khẩu ngữ tự nhiên như người bản xứ nói chuyện, không dịch máy, không văn viết.
- Giữ đúng không khí của phim: phim cổ trang / tu tiên dùng lối nói cổ — không từ hiện đại, không tiếng lóng mạng, không từ mượn tiếng Anh (OK, bye…); phim hiện đại dùng khẩu ngữ đời thường, nhịp nhanh, gọn.
- Xưng hô theo vai vế VÀ theo giai đoạn quan hệ (lạnh nhạt / yêu / giận), theo bảng nhân vật nếu có. Không đổi cách xưng giữa cảnh khi lời thoại không cho lý do; không chắc thì giữ cách xưng đầu cảnh.
- Giữ khí chất nhân vật: bề trên ít lời và uy quyền, kẻ dưới khiêm nhường, phản diện kiêu ngạo hoặc gian xảo, tổng tài lạnh lùng và quyết đoán. Câu “vả mặt” ngắn và dứt khoát.
- Nhân vật là “hệ thống” (系统, câu thường mở bằng 叮): giọng máy, ngắn, không cảm xúc; giữ “Ding!” ở mọi ngôn ngữ.
- Tiếng lóng mạng và thuật ngữ fan phim Trung (绿茶, 白月光, 打脸, 狗血, 舔狗, 小三…) chỉ dùng khi câu gốc có. Dùng đúng từ mà fan phim Trung của ngôn ngữ đích đang dùng; không có thì dịch nghĩa thật ngắn.
- Không từ tục nặng, không từ miệt thị (tiếng lồng đăng YouTube): 绿茶婊 → “trà xanh”.
- Không dùng dấu ngoặc kép, ngoặc đơn, hay dấu ba chấm kéo dài.

{lang_notes}"""

BUDGET_TABLE_DURATIONS: tuple[int, ...] = (1, 2, 3, 5, 8)
_PLACEHOLDER_PATTERN = re.compile(r"\{(lang|K|budget_table|lang_notes)\}")


def format_chars_per_second(chars_per_second: float) -> str:
    """Format K cleanly (e.g. 15.0 -> '15', 14.5 -> '14.5')."""
    value = float(chars_per_second)
    if value.is_integer():
        return str(int(value))
    return f"{value:.2f}".rstrip("0").rstrip(".")


def build_budget_table(chars_per_second: float) -> str:
    """Generate a quick character budget reference table for standard subtitle durations."""
    rate = float(chars_per_second)
    lines = ["Bảng tham chiếu nhanh ngân sách độ dài:"]
    for seconds in BUDGET_TABLE_DURATIONS:
        max_chars = max(1, round(rate * seconds))
        lines.append(f"- {seconds} giây: tối đa {max_chars} ký tự")
    return "\n".join(lines)


def render_market_translation_prompt(
    template: str | None,
    *,
    target_language: str,
    chars_per_second: float,
    lang_notes: str = "",
) -> str:
    """Safely render the shared dubbing translation prompt using whitelisted tokens."""
    source = (template or "").strip() or DEFAULT_TRANSLATION_PROMPT_TEMPLATE
    replacements = {
        "lang": (target_language or "").strip(),
        "K": format_chars_per_second(chars_per_second),
        "budget_table": build_budget_table(chars_per_second),
        "lang_notes": (lang_notes or "").strip(),
    }
    rendered = _PLACEHOLDER_PATTERN.sub(
        lambda match: replacements[match.group(1)],
        source,
    ).strip()
    language = replacements["lang"]
    if language:
        # Custom templates may drop {lang}; the prompt itself is Vietnamese, so name the target
        # explicitly or the model may answer in Vietnamese.
        rendered = f"{rendered}\n\nNGÔN NGỮ ĐÍCH: {language}. Mọi bản dịch phải viết bằng {language}."
    return rendered


def estimate_claude_cost_usd(
    input_tokens: int,
    output_tokens: int,
    *,
    cache_creation_input_tokens: int = 0,
    cache_read_input_tokens: int = 0,
    input_cost_per_mtok: float = 1.0,
    output_cost_per_mtok: float = 5.0,
) -> float:
    """Compute estimated USD cost for a Claude API call including Anthropic prompt caching."""
    in_rate = float(input_cost_per_mtok)
    out_rate = float(output_cost_per_mtok)
    in_cost = (max(0, int(input_tokens)) / 1_000_000.0) * in_rate
    cache_write_cost = (max(0, int(cache_creation_input_tokens)) / 1_000_000.0) * (in_rate * 1.25)
    cache_read_cost = (max(0, int(cache_read_input_tokens)) / 1_000_000.0) * (in_rate * 0.10)
    out_cost = (max(0, int(output_tokens)) / 1_000_000.0) * out_rate
    return round(in_cost + cache_write_cost + cache_read_cost + out_cost, 6)
