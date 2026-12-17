"""Bounded, cancellable load tests on a worker using a bundled synthetic speech clip."""
import asyncio
from contextlib import suppress
import os
from pathlib import Path
import platform
import shutil
import sys
from tempfile import TemporaryDirectory
import time

import psutil

from backend.app.core.config import settings
from backend.app.core.ffmpeg_bin import (
    get_ffmpeg_source,
    resolve_ffmpeg_bin,
    resolve_ffprobe_bin,
)
from backend.app.shared import hardware_policy
from backend.app.modules.render.render_encoders import (
    VIDEO_ENCODER_CANDIDATES,
    _video_encoder_args,
    video_encoder_label,
    video_encoder_summary,
)

SAMPLE = Path(__file__).with_name("benchmark_sample.mp4")
LIMIT = 4


async def command(*args, cwd=None):
    process = await asyncio.create_subprocess_exec(
        *map(str, args), cwd=cwd, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        output, _ = await process.communicate()
        if process.returncode:
            raise RuntimeError("Lệnh xử lý video thất bại.")
        return output.decode(errors="replace").strip()
    finally:
        if process.returncode is None:
            with suppress(ProcessLookupError):
                process.kill()
            await process.wait()


async def probe_render_encoder(encoder, folder):
    ffmpeg_bin = resolve_ffmpeg_bin()
    try:
        async with asyncio.timeout(10):
            await command(
                ffmpeg_bin,
                "-hide_banner",
                "-nostdin",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=c=black:s=256x256:d=0.1",
                *_video_encoder_args(encoder),
                "-f",
                "null",
                "-",
                cwd=folder,
            )
        return True
    except Exception:
        return False


async def render_level(folder, count, encoder="libx264"):
    ffmpeg_bin = resolve_ffmpeg_bin()
    codec_args = _video_encoder_args(encoder)
    timings = []
    for _ in range(2):
        start = time.monotonic()
        async with asyncio.TaskGroup() as group:
            for i in range(count):
                group.create_task(command(
                    ffmpeg_bin, "-nostdin", "-loglevel", "error", "-y", "-i", SAMPLE,
                    "-vf", "scale=1920:1080,subtitles=captions.srt", "-r", "24",
                    *codec_args,
                    "-c:a", "aac", f"render-{encoder}-{i}.mp4", cwd=folder,
                ))
        timings.append(time.monotonic() - start)
    return max(timings)


async def bounded_level(coro, folder):
    task = asyncio.create_task(coro)
    peak_ram = 0
    try:
        async with asyncio.timeout(600):
            while not task.done():
                ram = psutil.virtual_memory()
                peak_ram = max(peak_ram, ram.percent)
                if ram.available < 512 * 1024**2 or shutil.disk_usage(folder).free < 256 * 1024**2:
                    raise RuntimeError("Máy sắp hết bộ nhớ hoặc dung lượng đĩa.")
                await asyncio.wait({task}, timeout=0.25)
            return float(task.result()), peak_ram
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


def summarize(rows):
    if not rows:
        return None
    best = max(row["speed"] for row in rows)
    return {
        "highest": rows[-1]["count"], "atLeast": rows[-1]["count"] == LIMIT,
        "recommended": next(row["count"] for row in rows if row["speed"] >= best * 0.95),
    }


async def benchmark(workspace, publish):
    ffmpeg_bin = resolve_ffmpeg_bin()
    ffprobe_bin = resolve_ffprobe_bin()
    result = {
        "cpu": platform.processor() or platform.machine(), "cores": os.cpu_count(),
        "ramGiB": round(psutil.virtual_memory().total / 1024**3, 1),
        "gpu": hardware_policy.probe_gpu_capabilities().to_dict(),
        "model": settings.FASTER_WHISPER_MODEL, "device": settings.FASTER_WHISPER_DEVICE,
        "precision": settings.FASTER_WHISPER_COMPUTE_TYPE,
        "ffmpegSource": get_ffmpeg_source(),
        "render": video_encoder_summary("libx264"),
        "renderEncoders": [],
        "recommendedRender": None,
        "tests": {},
    }
    await publish(result)
    for tool, binary in (("ffmpeg", ffmpeg_bin), ("ffprobe", ffprobe_bin)):
        try:
            result[tool] = (await command(binary, "-version")).splitlines()[0].split(" Copyright")[0]
        except (OSError, RuntimeError, IndexError):
            result["error"] = f"Không chạy được {tool}."
            return result
    duration = float(await command(ffprobe_bin, "-v", "error", "-show_entries", "format=duration",
                                   "-of", "csv=p=0", SAMPLE))
    result["sampleSeconds"] = duration
    with TemporaryDirectory(prefix="benchmark-", dir=workspace) as scratch:
        folder = Path(scratch)
        (folder / "captions.srt").write_text(
            "1\n00:00:00,000 --> 00:00:07,320\nĐang kiểm tra phụ đề của video mẫu.\n", encoding="utf-8")

        # 1. ASR concurrency benchmark
        srt_rows = []
        srt_test = result["tests"]["srt"] = {"levels": srt_rows}
        for count in range(1, LIMIT + 1):
            srt_test["testing"] = count
            await publish(result)
            try:
                work = command(sys.executable, "-m", __package__ + ".benchmark_asr", folder, count)
                seconds, peak = await bounded_level(work, folder)
            except Exception as error:
                srt_test["error"] = ("Hết thời gian đo." if isinstance(error, TimeoutError)
                                     else "Máy không hoàn tất mức thử này. Kiểm tra bộ nhớ, mô hình hoặc bộ mã hóa.")
                break
            srt_rows.append({"count": count, "seconds": round(seconds, 2),
                             "speed": round(count * duration / seconds, 3), "ramPercent": peak})
            srt_test.update(summarize(srt_rows))
        srt_test.pop("testing", None)
        await publish(result)

        # 2. Multi-encoder render comparison (1-stream speed benchmark for every working encoder)
        render_rows = []
        render_test = result["tests"]["render"] = {"levels": render_rows}
        encoder_rows = []
        result["renderEncoders"] = encoder_rows

        for encoder in VIDEO_ENCODER_CANDIDATES:
            label = video_encoder_label(encoder)
            render_test["probingEncoder"] = label
            await publish(result)

            if encoder != "libx264":
                available = await probe_render_encoder(encoder, folder)
                if not available:
                    encoder_rows.append({
                        "encoder": encoder,
                        "label": label,
                        "available": False,
                        "selected": False,
                    })
                    await publish(result)
                    continue

            try:
                seconds, peak = await bounded_level(render_level(folder, 1, encoder), folder)
            except Exception as error:
                encoder_rows.append({
                    "encoder": encoder,
                    "label": label,
                    "available": False,
                    "selected": False,
                    "error": "Hết thời gian đo." if isinstance(error, TimeoutError) else "Không thể xuất thử bằng bộ mã hóa này.",
                })
                await publish(result)
                continue

            speed = round(duration / seconds, 3)
            encoder_rows.append({
                "encoder": encoder,
                "label": label,
                "available": True,
                "seconds": round(seconds, 2),
                "speed": speed,
                "ramPercent": peak,
                "selected": False,
            })
            await publish(result)

        render_test.pop("probingEncoder", None)

        working_encoders = [row for row in encoder_rows if row.get("available")]
        if working_encoders:
            best_entry = max(working_encoders, key=lambda row: row["speed"])
            best_entry["selected"] = True
            best_encoder = best_entry["encoder"]
            result["render"] = video_encoder_summary(best_encoder)
            render_rows.append({
                "count": 1,
                "seconds": best_entry["seconds"],
                "speed": best_entry["speed"],
                "ramPercent": best_entry["ramPercent"],
            })
            render_test.update(summarize(render_rows))
            result["recommendedRender"] = {
                "encoder": best_encoder,
                "label": best_entry["label"],
                "speed": best_entry["speed"],
                "concurrency": render_test["recommended"],
            }
            await publish(result)

            # 3. Concurrency scaling (2..LIMIT) using the fastest encoder
            for count in range(2, LIMIT + 1):
                render_test["testing"] = count
                await publish(result)
                try:
                    seconds, peak = await bounded_level(
                        render_level(folder, count, best_encoder), folder
                    )
                except Exception as error:
                    render_test["error"] = ("Hết thời gian đo." if isinstance(error, TimeoutError)
                                            else "Máy không hoàn tất mức thử này. Kiểm tra bộ nhớ, mô hình hoặc bộ mã hóa.")
                    break
                render_rows.append({"count": count, "seconds": round(seconds, 2),
                                    "speed": round(count * duration / seconds, 3), "ramPercent": peak})
                render_test.update(summarize(render_rows))
                result["recommendedRender"]["concurrency"] = render_test["recommended"]
            render_test.pop("testing", None)
        else:
            render_test["error"] = "Không tìm thấy bộ mã hóa video hoạt động trên máy này."

        await publish(result)
    return result
