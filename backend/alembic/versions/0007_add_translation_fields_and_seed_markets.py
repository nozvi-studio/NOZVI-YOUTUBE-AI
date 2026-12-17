"""Add Step 2 translation columns to dub_tasks and seed Philippines (PH) and Korea (KR) markets.

Revision ID: 0007_step2_translate_and_markets
Revises: 0006_markets_shared_config
Create Date: 2026-12-01 05:10:00.000000
"""

from alembic import op
import sqlalchemy as sa

revision = "0007_step2_translate_and_markets"
down_revision = "0006_markets_shared_config"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. Add Step 2 translation tracking columns to public.dub_tasks
    op.add_column(
        "dub_tasks",
        sa.Column(
            "translate_status",
            sa.Text(),
            nullable=False,
            server_default=sa.text("'idle'"),
        ),
        schema="public",
    )
    op.add_column(
        "dub_tasks",
        sa.Column(
            "translate_progress_pct",
            sa.SmallInteger(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        schema="public",
    )
    op.add_column(
        "dub_tasks",
        sa.Column(
            "translated_srt_path",
            sa.Text(),
            nullable=True,
        ),
        schema="public",
    )
    op.add_column(
        "dub_tasks",
        sa.Column(
            "translate_error_message",
            sa.Text(),
            nullable=True,
        ),
        schema="public",
    )
    op.create_check_constraint(
        "ck_dub_tasks_translate_status",
        "dub_tasks",
        "translate_status IN ('idle', 'queued', 'translating', 'completed', 'failed')",
        schema="public",
    )
    op.create_check_constraint(
        "ck_dub_tasks_translate_progress_pct",
        "dub_tasks",
        "translate_progress_pct BETWEEN 0 AND 100",
        schema="public",
    )

    # 2. Seed Philippines (PH) and South Korea (KR) markets for existing active profiles
    op.execute(
        """
        INSERT INTO public.markets (
            user_id,
            code,
            name,
            target_language,
            chars_per_second,
            lang_notes,
            tts_voice_male,
            tts_voice_female,
            tts_speaking_rate,
            is_active
        )
        SELECT
            p.id,
            'PH',
            'Philippines',
            'Tiếng Tagalog (Filipino)',
            15.0,
            'Dùng khẩu ngữ Tagalog/Taglish tự nhiên như phim lồng tiếng Philippines; giữ kính ngữ po/opo khi nói với bề trên; câu ngắn gọn, tránh dài dòng.',
            'fil-PH-AngeloNeural',
            'fil-PH-BlessicaNeural',
            1.0,
            true
        FROM public.profiles p
        ON CONFLICT (user_id, code) DO NOTHING;
        """
    )
    op.execute(
        """
        INSERT INTO public.markets (
            user_id,
            code,
            name,
            target_language,
            chars_per_second,
            lang_notes,
            tts_voice_male,
            tts_voice_female,
            tts_speaking_rate,
            is_active
        )
        SELECT
            p.id,
            'KR',
            'Hàn Quốc',
            'Tiếng Hàn',
            8.0,
            'Phân biệt rõ kính ngữ (존댓말) và thân mật (반말) theo vai vế và quan hệ; phim cổ trang dùng lối nói sử kịch (사극체); câu ngắn gọn phù hợp nhịp lồng tiếng.',
            'ko-KR-InJoonNeural',
            'ko-KR-SunHiNeural',
            1.0,
            true
        FROM public.profiles p
        ON CONFLICT (user_id, code) DO NOTHING;
        """
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_dub_tasks_translate_progress_pct",
        "dub_tasks",
        type_="check",
        schema="public",
    )
    op.drop_constraint(
        "ck_dub_tasks_translate_status",
        "dub_tasks",
        type_="check",
        schema="public",
    )
    op.drop_column("dub_tasks", "translate_error_message", schema="public")
    op.drop_column("dub_tasks", "translated_srt_path", schema="public")
    op.drop_column("dub_tasks", "translate_progress_pct", schema="public")
    op.drop_column("dub_tasks", "translate_status", schema="public")
