"""Narration review/synthesis error types."""


class ReviewError(ValueError):
    pass


class NarrationPausedError(Exception):
    """Raised cooperatively when a running narration job is paused/superseded by user action."""


class LineTooLong(ReviewError):
    def __init__(self, line):
        self.group, self.start = line["group"], line["start"]
        super().__init__(f"Lời đọc ở giây {self.start/1000:g} dài hơn thời gian của câu. "
                         "Hãy rút ngắn lời hoặc tăng tốc độ đọc trong thị trường.")
