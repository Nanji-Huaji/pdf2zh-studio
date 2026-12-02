import asyncio
import json
import os
import shutil
from contextlib import suppress
from pathlib import Path
from uuid import UUID

CONTAINER = os.environ.get("STUDIO_CONTAINER", "pdfmathtranslate")
ENGINE_ENV = ("--env", "STUDIO_ENGINE_CONFIG") if os.environ.get("STUDIO_ENGINE_CONFIG") else ()
WORKER = Path(__file__).with_name("engine_worker.py")
PARAMETERS = Path(__file__).with_name("parameters.py")
PREFIX = b"STUDIO_EVENT "


class EngineError(Exception):
    pass


async def docker(*args, data=None, timeout=45):
    proc = await asyncio.create_subprocess_exec(
        "docker", *args, stdin=asyncio.subprocess.PIPE if data is not None else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        stdout, _ = await asyncio.wait_for(proc.communicate(data), timeout)
    finally:
        if proc.returncode is None:
            with suppress(ProcessLookupError):
                proc.kill()
            await proc.wait()
    if proc.returncode:
        raise EngineError("无法访问服务器上的 pdfmathtranslate 容器，请检查引擎状态。")
    return stdout


async def describe():
    output = await docker("exec", "-i", *ENGINE_ENV, CONTAINER, "python", "-", data=PARAMETERS.read_bytes(), timeout=15)
    for line in output.splitlines():
        if line.startswith(PREFIX):
            return json.loads(line[len(PREFIX):])
    raise EngineError("无法读取翻译引擎配置。")


def container_folder(job_id):
    return "/tmp/pdf2zh-studio-" + str(UUID(job_id))


async def clear_workdir(job_id):
    folder = container_folder(job_id)
    await docker("exec", CONTAINER, "python", "-c",
                 "import shutil,sys; shutil.rmtree(sys.argv[1], ignore_errors=True)", folder)


async def run(job_id, folder, options, on_progress):
    remote = container_folder(job_id)
    proc = None
    pending = folder / "pending"
    pending.mkdir(exist_ok=True)
    try:
        await clear_workdir(job_id)
        await docker("exec", CONTAINER, "mkdir", "-m", "700", remote)
        for source, name in ((WORKER, "worker.py"), (PARAMETERS, "parameters.py"), (folder / "source.pdf", "source.pdf")):
            await docker("cp", str(source), f"{CONTAINER}:{remote}/{name}", timeout=180)
        (pending / "options.json").write_text(json.dumps(options))
        await docker("cp", str(pending / "options.json"), f"{CONTAINER}:{remote}/options.json")
        proc = await asyncio.create_subprocess_exec(
            "docker", "exec", "-i", *ENGINE_ENV, CONTAINER, "python", "-u", remote + "/worker.py",
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        )
        files = []
        async for line in proc.stdout:
            if not line.startswith(PREFIX):
                continue
            event = json.loads(line[len(PREFIX):])
            if event["type"] == "progress":
                on_progress(event)
            elif event["type"] == "error":
                raise EngineError(event["message"])
            elif event["type"] == "finish":
                files = event["files"]
        exit_code = await proc.wait()
        expected = {"mono", "dual"} if options["output"] == "both" else {options["output"]}
        if exit_code or set(files) - {"glossary"} != expected:
            raise EngineError("翻译引擎没有返回所选的 PDF 文件，请重试。")
        names = ["glossary-result.csv" if v == "glossary" else v + ".pdf" for v in files]
        for name in names:
            await docker("cp", f"{CONTAINER}:{remote}/{name}", str(pending / name), timeout=180)
        for name in names:
            (pending / name).replace(folder / name)
        return set(files)
    finally:
        if proc and proc.returncode is None:
            with suppress(BrokenPipeError, ConnectionResetError):
                proc.stdin.write(b"!")
                await proc.stdin.drain()
            proc.stdin.close()
            try:
                await asyncio.wait_for(proc.wait(), 8)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()
        shutil.rmtree(pending, ignore_errors=True)
        with suppress(EngineError, OSError, asyncio.TimeoutError):
            await clear_workdir(job_id)
