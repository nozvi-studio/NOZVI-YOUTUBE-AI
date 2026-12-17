"""Domain errors for the Step 4 video renderer."""

from __future__ import annotations


class RenderError(Exception):
    """Domain error raised for invalid render requests or FFmpeg failures."""
