import asyncio
import json
import logging
import os
import re
import shutil
import tempfile
import time
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

import pymupdf
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

import bridge
from accounts import Accounts
from parameters import FIELDS, GROUPS, check_values
from sample import sample_pdf

HERE = Path(__file__).resolve().parent
STATE = Path(os.environ.get("STUDIO_STATE", Path.home() / ".local/state/pdf2zh-studio"))
accounts = Accounts(STATE)
COOKIE = "duiye_session"
PUBLIC = {"/login", "/login.html", "/login.js", "/studio.css", "/api/health", "/api/auth/login"}
PUBLIC_ORIGIN = os.environ.get("STUDIO_PUBLIC_ORIGIN", "").strip().rstrip("/")
public_url = urlsplit(PUBLIC_ORIGIN)
if PUBLIC_ORIGIN and (public_url.scheme != "https" or not public_url.hostname or
                      public_url.username is not None or public_url.password is not None or
                      public_url.path or public_url.query or public_url.fragment or "*" in public_url.netloc):
    raise ValueError("STUDIO_PUBLIC_ORIGIN must be an HTTPS origin, for example https://translate.example.com")
PROXY_HOSTS = [host.strip().lower() for host in os.environ.get("STUDIO_PROXY_HOSTS", "").split(",") if host.strip()]
if any("*" in host or "/" in host for host in PROXY_HOSTS):
    raise ValueError("STUDIO_PROXY_HOSTS accepts exact hostnames or IP addresses")
TASKS = STATE / "tasks"
LIMIT = 200 * 1024 * 1024
LANGS = {"en", "zh-CN", "zh-TW", "ja", "ko", "fr", "de", "es", "ru", "pt", "it"}
TERMINAL = {"done", "failed", "cancelled"}
jobs = {}
engine_info = {}
engine_checked = 0.0
engine_lock = asyncio.Lock()
wakeup = None
running = None
running_id = None
stopping = False
log = logging.getLogger("uvicorn.error")


def save(job):
    path = TASKS / job["id"] / "job.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(job, ensure_ascii=False))
    tmp.replace(path)


def update(job, **fields):
    job.update(fields, updated=time.time())
    save(job)


def get_job(job_id, user, *, write=False):
    job = jobs.get(str(job_id))
    if job is None or (job.get("owner") != user and not job.get("example")):
        raise HTTPException(404, "任务不存在。")
    if write and job.get("owner") != user:
        raise HTTPException(403, "共享示例仅供阅读。")
    return job


def public_job(job):
    data = {k: v for k, v in job.items() if k != "owner"}
    data["options"] = {k: v for k, v in job["options"].items() if k != "advanced"}
    data["custom_count"] = len(job["options"].get("advanced", {}))
    return data


async def engines():
    global engine_info, engine_checked
    async with engine_lock:
        now = time.monotonic()
        if not engine_info or now - engine_checked > (45 if engine_info.get("online") else 4):
            try:
                info = await bridge.describe()
                engine_info = dict(info, online=bool(info["engines"]))
            except (OSError, bridge.EngineError, asyncio.TimeoutError):
                engine_info = dict(version=None, engines=[], default=None, online=False)
            engine_checked = now
    return engine_info


def page_count(path):
    with pymupdf.open(path) as doc:
        if not doc.is_pdf or doc.needs_pass or not doc.page_count:
            raise ValueError("无法读取 PDF。请确认文件有效且已经解锁。")
        return doc.page_count


async def translate(job):
    if job["status"] != "queued":
        return
    folder = TASKS / job["id"]
    update(job, status="running", stage="正在连接翻译引擎", started=time.time(), progress=0)

    def progress(event):
        job.update(progress=min(99, max(job["progress"], round(event["progress"] or 0))),
                   stage=event["stage"], current=event.get("current"), total=event.get("total"))

    try:
        files = await bridge.run(job["id"], folder, job["options"], progress)
        counts = {kind: page_count(folder / (kind + ".pdf")) for kind in files - {"glossary"}}
        update(job, status="done", progress=100, stage="翻译完成", outputs=counts,
               has_glossary="glossary" in files, finished=time.time())
    except asyncio.CancelledError:
        if stopping:
            update(job, status="failed", error="服务已重启，可重新翻译。", finished=time.time())
        else:
            update(job, status="cancelled", stage="已取消", finished=time.time())
        raise
    except Exception as exc:
        message = str(exc) if isinstance(exc, bridge.EngineError) else "处理 PDF 时出错，请检查文件后重试。"
        log.warning("Job %s failed (%s)", job["id"], type(exc).__name__)
        update(job, status="failed", error=message, stage="翻译失败", finished=time.time())


async def process_queue():
    global running, running_id
    while not stopping:
        queued = [job for job in jobs.values() if job["status"] == "queued"]
        if not queued:
            wakeup.clear()
            await wakeup.wait()
            continue
        job = min(queued, key=lambda item: item["queued"])
        running_id = job["id"]
        running = asyncio.create_task(translate(job))
        with suppress(asyncio.CancelledError):
            await running
        running, running_id = None, None


@asynccontextmanager
async def lifespan(app):
    global stopping, wakeup
    wakeup = asyncio.Event()
    os.umask(0o077)
    TASKS.mkdir(mode=0o700, parents=True, exist_ok=True)
    accounts.initialize()
    stopping = False
    for path in TASKS.glob("*/job.json"):
        job = json.loads(path.read_text())
        if not job.get("owner") and not job.get("example") and os.environ.get("STUDIO_LEGACY_OWNER"):
            update(job, owner=os.environ["STUDIO_LEGACY_OWNER"])
        if job["status"] in {"running", "cancelling"}:
            update(job, status="failed", error="上次服务中断，可重新翻译。", finished=time.time())
            with suppress(Exception):
                await bridge.clear_workdir(job["id"])
        jobs[job["id"]] = job
    queue_task = asyncio.create_task(process_queue())
    try:
        yield
    finally:
        stopping = True
        if running:
            running.cancel()
        wakeup.set()
        await queue_task


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
public_hosts = set(PROXY_HOSTS)
if public_url.hostname:
    public_hosts.add(public_url.hostname)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "[::1]", *public_hosts])


def valid_origin(request, origin):
    if PUBLIC_ORIGIN and origin == PUBLIC_ORIGIN:
        return True
    if public_url.hostname and request.url.hostname == public_url.hostname:
        return False
    try:
        value = urlsplit(origin)
        return (value.scheme in {"http", "https"} and not (value.path or value.query or value.fragment) and
                value.netloc.lower() == request.headers.get("host", "").lower())
    except ValueError:
        return False


@app.middleware("http")
async def local_requests(request, call_next):
    path = request.url.path
    response = None
    if request.method not in {"GET", "HEAD"}:
        origin = request.headers.get("origin")
        if (request.headers.get("x-studio-request") != "1" or
                (origin and not valid_origin(request, origin))):
            response = JSONResponse({"detail": "请求来源无效。"}, status_code=403)
    if response is None and path not in PUBLIC:
        request.state.user = accounts.user(request.cookies.get(COOKIE))
        if request.state.user is None:
            response = (RedirectResponse("/login", status_code=303) if path in ("/", "/index.html") else
                        JSONResponse({"detail": "请先登录工作台。"}, status_code=401))
        elif (request.headers.get("x-studio-account") and
              request.headers["x-studio-account"] != accounts.digest(request.state.user)):
            response = JSONResponse({"code": "account_changed", "detail": "当前登录账号已切换。"}, status_code=409)
    if response is None:
        response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/login")
@app.get("/login.html")
async def login_page(request: Request):
    if accounts.user(request.cookies.get(COOKIE)):
        return RedirectResponse("/", status_code=303)
    return FileResponse(HERE / "web/login.html")


@app.post("/api/auth/login")
async def login(request: Request):
    async with request.form() as form:
        user, password = form.get("username"), form.get("password")
        if not isinstance(user, str) or not isinstance(password, str):
            raise HTTPException(401, "请输入账号和密码。")
        remember = form.get("remember") == "yes"
        token, ttl = accounts.authenticate(user.strip(), password, remember)
    accounts.logout(request.cookies.get(COOKIE))
    response = JSONResponse({"authenticated": True})
    secure = (request.url.scheme == "https" or
              bool(PUBLIC_ORIGIN and (request.headers.get("origin") == PUBLIC_ORIGIN or
                   request.url.hostname in public_hosts)))
    response.set_cookie(COOKIE, token, max_age=ttl if remember else None, httponly=True,
                        samesite="strict", secure=secure, path="/")
    return response


@app.post("/api/auth/logout")
async def logout(request: Request):
    accounts.logout(request.cookies.get(COOKIE))
    response = JSONResponse({"authenticated": False})
    response.delete_cookie(COOKIE, path="/", httponly=True, samesite="strict")
    return response


@app.get("/api/settings")
async def get_settings(request: Request):
    user = request.state.user
    return {"username": user, "account_tag": accounts.digest(user), "groups": GROUPS, "fields": FIELDS,
            "values": accounts.preferences(user)}


@app.put("/api/settings")
async def set_settings(request: Request):
    try:
        values = check_values(await request.json())
    except (ValueError, UnicodeError) as exc:
        raise HTTPException(422, str(exc))
    accounts.save_preferences(request.state.user, values)
    return {"values": values}


@app.get("/api/health")
async def health():
    return {"service": "pdf2zh-studio"}


@app.get("/api/engine")
async def engine():
    return await engines()


@app.get("/api/jobs")
async def history(request: Request):
    visible = (public_job(j) for j in jobs.values() if j.get("owner") == request.state.user or j.get("example"))
    return sorted(visible, key=lambda job: job["created"], reverse=True)


def parse_options(raw, available):
    try:
        spec = json.loads(raw)
        if not isinstance(spec, dict):
            raise ValueError
        result = {key: spec[key] for key in ("source", "target", "engine", "output", "pages")}
        if any(not isinstance(v, str) for v in result.values()):
            raise ValueError
        if result["source"] not in LANGS | {"auto"} or result["target"] not in LANGS:
            raise ValueError
        if result["source"] == result["target"]:
            raise HTTPException(422, "原文语言和译文语言相同。")
        if result["engine"] not in available or result["output"] not in {"both", "mono", "dual"}:
            raise ValueError
    except (ValueError, TypeError, KeyError):
        raise HTTPException(422, "请检查语言、翻译引擎和输出格式。")
    pages = re.sub(r"\s+", "", result["pages"].replace("，", ",").replace("–", "-"))
    if pages and (len(pages) > 240 or not re.fullmatch(r"[1-9]\d{0,5}(?:-[1-9]\d{0,5})?(?:,[1-9]\d{0,5}(?:-[1-9]\d{0,5})?)*", pages)):
        raise HTTPException(422, "页码格式应为 1-3,5。")
    result["pages"] = pages
    try:
        result["advanced"] = check_values(spec.get("advanced", {}), result["engine"], available)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    return result


def check_range(pages, count):
    for part in filter(None, pages.split(",")):
        bounds = [int(n) for n in part.split("-")]
        if bounds[0] > bounds[-1] or bounds[-1] > count:
            raise HTTPException(422, f"页码范围无效，这份 PDF 共 {count} 页。")


@app.post("/api/jobs")
async def create_job(request: Request, request_id: UUID = Form(...), options: str = Form(...), file: UploadFile = File(...)):
    ident = str(request_id)
    if ident in jobs:
        return public_job(get_job(ident, request.state.user, write=True))
    info = await engines()
    if not info["online"]:
        raise HTTPException(503, "翻译容器暂时离线，请稍后重试。")
    spec = parse_options(options, info["engines"])
    name = re.sub(r"[\x00-\x1f\x7f]", "", Path((file.filename or "").replace("\\", "/")).name).strip()
    if not name.lower().endswith(".pdf"):
        raise HTTPException(422, "请选择 PDF 文件。")
    folder = Path(tempfile.mkdtemp(prefix=".upload-", dir=TASKS))
    try:
        size = 0
        path = folder / "source.pdf"
        with path.open("wb") as out:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > LIMIT:
                    raise HTTPException(413, "每份 PDF 最大支持 200 MB。")
                out.write(chunk)
        try:
            count = page_count(path)
        except (RuntimeError, ValueError, pymupdf.FileDataError):
            raise HTTPException(422, "无法打开这份 PDF，请确认文件完整且已解锁。")
        check_range(spec["pages"], count)
        if ident in jobs:
            return public_job(get_job(ident, request.state.user, write=True))
        now = time.time()
        job = dict(id=ident, owner=request.state.user, name=name[:220], status="queued", size=size, pages=count, options=spec,
                   created=now, queued=now, updated=now, started=None, finished=None, progress=0,
                   stage="等待翻译", current=None, total=None, error=None, outputs={})
        (folder / "job.json").write_text(json.dumps(job, ensure_ascii=False))
        folder.rename(TASKS / ident)
        jobs[ident] = job
        wakeup.set()
        return public_job(job)
    finally:
        await file.close()
        if folder.exists():
            shutil.rmtree(folder)


@app.post("/api/jobs/{job_id}/cancel")
async def cancel(job_id: UUID, request: Request):
    job = get_job(job_id, request.state.user, write=True)
    if job["status"] == "queued":
        update(job, status="cancelled", stage="已取消", finished=time.time())
    elif job["status"] == "running" and running_id == job["id"]:
        update(job, status="cancelling", stage="正在取消", current=None, total=None)
        running.cancel()
    return public_job(job)


@app.post("/api/jobs/{job_id}/retry")
async def retry(job_id: UUID, request: Request):
    job = get_job(job_id, request.state.user, write=True)
    if job["status"] not in {"failed", "cancelled"}:
        raise HTTPException(409, "仅失败或取消的任务可重试。")
    update(job, status="queued", stage="等待翻译", progress=0, current=None, total=None,
           error=None, outputs={}, queued=time.time(), started=None, finished=None)
    wakeup.set()
    return public_job(job)


@app.delete("/api/jobs/{job_id}")
async def remove(job_id: UUID, request: Request):
    job = get_job(job_id, request.state.user, write=True)
    if job["status"] not in TERMINAL:
        raise HTTPException(409, "请先取消翻译，再删除任务。")
    folder = TASKS / job["id"]
    trash = folder.with_name(".delete-" + job["id"])
    folder.rename(trash)
    del jobs[job["id"]]
    shutil.rmtree(trash)
    return {"deleted": True}


@app.get("/api/jobs/{job_id}/settings")
async def job_settings(job_id: UUID, request: Request):
    return get_job(job_id, request.state.user)["options"]


def artifact(job, kind):
    if kind != "source" and (job["status"] != "done" or kind not in job["outputs"]):
        raise HTTPException(404, "文件尚未生成。")
    return TASKS / job["id"] / (kind + ".pdf")


@app.get("/api/jobs/{job_id}/file/{kind}")
async def get_file(job_id: UUID, kind: str, request: Request):
    job = get_job(job_id, request.state.user)
    if kind == "glossary" and job["status"] == "done" and job.get("has_glossary"):
        return FileResponse(TASKS / job["id"] / "glossary-result.csv", media_type="text/csv",
                            filename=Path(job["name"]).stem + "-术语.csv")
    path = artifact(job, kind)
    label = {"mono": "译文", "dual": "双语"}.get(kind)
    filename = f"{Path(job['name']).stem}-{label}.pdf" if label else job["name"]
    return FileResponse(path, media_type="application/pdf", filename=filename)


@app.get("/api/jobs/{job_id}/preview/{kind}/{page}")
async def preview(job_id: UUID, kind: str, page: int, request: Request):
    path = artifact(get_job(job_id, request.state.user), kind)
    with pymupdf.open(path) as doc:
        if not 1 <= page <= len(doc):
            raise HTTPException(404, "页码超出范围。")
        sheet = doc[page - 1]
        scale = min(2.1, 1850 / max(sheet.rect.width, sheet.rect.height, 1))
        pix = sheet.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
        return Response(pix.tobytes("jpeg", jpg_quality=84), media_type="image/jpeg")


@app.get("/api/sample.pdf")
async def sample():
    return Response(sample_pdf(), media_type="application/pdf")


app.mount("/", StaticFiles(directory=HERE / "web", html=True), name="web")
