"""The routes of films and their character tables."""

from uuid import uuid4

from fastapi import FastAPI
import httpx
import pytest
import pytest_asyncio

from backend.app.core import local_db
from backend.app.core.config import settings
from backend.app.core.database import get_db
from backend.app.core.security import get_current_profile
from backend.app.models.market import Market
from backend.app.models.profile import Profile
from backend.app.models.transvoice import DubBatch, DubTask
from backend.app.modules.pipeline import transvoice_service
from backend.app.modules.translation import film_characters as fc
from backend.app.modules.translation import film_files, films_router
from backend.app.schemas.transvoice import CreateDriveBatchRequest, InitUploadBatchRequest

ROW = {"source": "林动", "target": "Lâm Động", "gender": "male", "address": "", "isNew": False}


@pytest.fixture
def review_first(monkeypatch):
    """The first table waits for the user's approval."""
    monkeypatch.setattr(fc, "REVIEW_FIRST_TABLE", True)


class _Case:
    def __init__(self):
        self.market = Market(id=uuid4(), code="KR", name="Hàn Quốc", target_language="Tiếng Hàn")
        self.profile = Profile(id=uuid4(), role="member", allowed_market_ids=[str(self.market.id)])
        self.resumed = []


@pytest_asyncio.fixture
async def case(monkeypatch):
    env = _Case()
    app = FastAPI()
    app.include_router(films_router.router, prefix="/films")

    class Cloud:
        async def get(self, _model, market_id):
            return env.market if market_id == env.market.id else None

    async def cloud():
        yield Cloud()

    app.dependency_overrides[get_db] = cloud
    app.dependency_overrides[get_current_profile] = lambda: env.profile
    monkeypatch.setattr(films_router.srt_translator, "resume_waiting", lambda *key: env.resumed.append(key))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        env.client = client
        env.film = (await client.post("/films", json={"name": " Võ  Động "})).json()
        env.url = f"/films/{env.film['id']}/characters/{env.market.id}"
        yield env
    await local_db.dispose_local_engine()


@pytest.mark.asyncio
async def test_films_are_made_renamed_and_listed(case):
    assert case.film["name"] == "Võ Động"
    assert (await case.client.post("/films", json={"name": "võ động"})).json() == case.film
    other = (await case.client.post("/films", json={"name": "Phim 2"})).json()
    renamed = await case.client.patch(f"/films/{other['id']}", json={"name": "A"})
    assert (await case.client.get("/films")).json() == [renamed.json(), case.film]
    assert (await case.client.patch(f"/films/{other['id']}", json={"name": "võ động"})).status_code == 409
    assert (await case.client.patch(f"/films/{uuid4()}", json={"name": "B"})).status_code == 404
    for name in ("", "   ", "x" * 121):
        assert (await case.client.post("/films", json={"name": name})).status_code == 422


@pytest.mark.asyncio
async def test_a_table_is_read_and_saved(case):
    empty = (await case.client.get(case.url)).json()
    assert (empty["status"], empty["version"], empty["rows"], empty["waitingCount"]) == ("none", 0, [], 0)
    saved = await case.client.put(case.url, json={"version": 0, "rows": [{**ROW, "source": " 林动 "}], "approve": False})
    assert saved.status_code == 200
    assert (saved.json()["rows"], saved.json()["version"], saved.json()["unsavedFiles"]) == ([ROW], 1, [])
    assert (await case.client.get(case.url)).json()["rows"] == [ROW]
    old = await case.client.put(case.url, json={"version": 0, "rows": [], "approve": True})
    assert (old.status_code, old.json()["detail"]) == (409, "Bảng vừa có thay đổi. Hãy tải lại.")


@pytest.mark.usefixtures("review_first")
@pytest.mark.asyncio
async def test_waiting_episodes_are_counted_and_started_only_when_the_table_is_ready(case):
    film_id, mid = fc.UUID(case.film["id"]), str(case.market.id)
    await fc.add_found(film_id, case.market.id, "KR", [ROW], task_id=uuid4(), srt_hash="h")
    async with local_db.LocalAsyncSessionLocal() as db:
        batch = DubBatch(id=uuid4(), user_id=case.profile.id, total_files=1, output_mode="per_video", status="completed")
        db.add(batch)
        await db.flush()
        for status in ("waiting_names", "completed"):
            db.add(DubTask(
                id=uuid4(), batch_id=batch.id, user_id=case.profile.id, file_name="a.mp4", file_size=1,
                source_type="upload", target_output_folder_id="a", status="completed", film_id=film_id,
                target_market_ids=[mid], market_translations={mid: {"status": status}}, translate_status=status,
            ))
        await db.commit()
    assert (await case.client.get(case.url)).json()["waitingCount"] == 1
    saved = (await case.client.put(case.url, json={"version": 1, "rows": [ROW], "approve": False})).json()
    assert (saved["status"], case.resumed) == ("review", [])
    saved = (await case.client.put(case.url, json={"version": 2, "rows": [ROW], "approve": True})).json()
    assert (saved["status"], case.resumed) == ("ready", [(film_id, case.market.id)])


@pytest.mark.asyncio
async def test_a_market_that_was_not_given_is_refused_before_anything_is_read(case, monkeypatch):
    async def fail(*_args, **_kwargs):
        raise AssertionError("reached the store")

    case.profile.allowed_market_ids = []
    monkeypatch.setattr(films_router.film_characters, "load_table", fail)
    monkeypatch.setattr(films_router.film_characters, "save_table", fail)
    file = {"file": ("a.csv", film_files.render_copy([ROW]))}
    answers = [
        await case.client.get(case.url),
        await case.client.put(case.url, json={"version": 0, "rows": [], "approve": True}),
        await case.client.post(f"{case.url}/import", files=file),
    ]
    assert [a.status_code for a in answers] == [403, 403, 403]


@pytest.mark.asyncio
@pytest.mark.parametrize("rows", [
    [{**ROW, "source": " "}], [{**ROW, "target": ""}], [ROW, {**ROW, "target": "khác"}], [{**ROW, "gender": "x"}],
    [{**ROW, "source": "x" * 121}], [{**ROW, "address": "x" * 301}], [{**ROW, "source": str(i)} for i in range(301)],
])
async def test_rows_that_cannot_be_used_are_refused(case, rows):
    assert (await case.client.put(case.url, json={"version": 0, "rows": rows, "approve": True})).status_code == 422
    assert await fc.load_table(fc.UUID(case.film["id"]), case.market.id) is None


@pytest.mark.asyncio
async def test_unknown_films_and_markets(case):
    body = {"version": 0, "rows": [], "approve": True}
    assert (await case.client.get(f"/films/{uuid4()}/characters/{case.market.id}")).status_code == 404
    assert (await case.client.put(f"/films/{uuid4()}/characters/{case.market.id}", json=body)).status_code == 404
    gone = uuid4()
    case.profile.allowed_market_ids = [str(gone)]
    assert (await case.client.put(f"/films/{case.film['id']}/characters/{gone}", json=body)).status_code == 404


@pytest.mark.asyncio
async def test_importing_saves_nothing(case):
    answer = await case.client.post(f"{case.url}/import", files={"file": ("a.csv", film_files.render_copy([ROW]))})
    assert answer.json() == {"rows": [ROW]}
    assert (await case.client.get(case.url)).json()["rows"] == []
    bad = await case.client.post(f"{case.url}/import", files={"file": ("a.csv", b"x,y")})
    assert bad.status_code == 422 and "Tên gốc" in bad.json()["detail"]


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["drive", "upload"])
async def test_new_videos_keep_their_film(case, monkeypatch, source):
    async def nothing(*_args, **_kwargs):
        return None

    events = []

    async def capture(_db, payload, *_args):
        events.append(payload)

    monkeypatch.setattr(transvoice_service, "require_active_drive_connection", nothing)
    monkeypatch.setattr(transvoice_service.transvoice_logs, "safe_record_event_log", nothing)
    monkeypatch.setattr(transvoice_service.job_tracker, "record_job_run_milestone", nothing)
    monkeypatch.setattr(transvoice_service.batch_state.sse_hub, "emit_pg_notify", capture)

    async def create(film_id):
        item = {"fileName": "tap 1.mp4", "fileSize": 5, "filmId": film_id}
        async with local_db.LocalAsyncSessionLocal() as db:
            if source == "drive":
                payload = CreateDriveBatchRequest(files=[{**item, "fileId": "a" * 20}])
                return await transvoice_service.create_drive_batch(case.profile.id, payload, db)
            payload = InitUploadBatchRequest(files=[item])
            return (await transvoice_service.init_local_upload_batch(case.profile.id, payload, db)).batch

    task = (await create(case.film["id"])).tasks[0]
    assert task.model_dump(mode="json", by_alias=True)["filmId"] == case.film["id"]
    assert (await create(None)).tasks[0].film_id is None
    with pytest.raises(transvoice_service.HTTPException) as error:
        await create(str(uuid4()))
    assert error.value.status_code == 404

    async with local_db.LocalAsyncSessionLocal() as db:
        await transvoice_service.batch_state.emit_task_update(db, await db.get(DubTask, task.id))
    assert events[-1]["filmId"] == case.film["id"]
    assert settings.MEDIA_DATA_DIR
