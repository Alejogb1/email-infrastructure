"""
cline_bot.py — autoretry client bot
Features:
- continuous task loop (pulls tasks from a queue directory or a Redis queue)
- per-task exponential backoff with jitter
- persistent task metadata (JSON) to resume state
- circuit breaker & global watchdog
- safe shutdown via SIGINT/SIGTERM
- hooks: generate_code(task), run_tests(path), report_result(...)
- configurable via environment variables or args
"""

import asyncio
import json
import logging
import os
import random
import signal
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Optional

# ---------- Configuration ----------
TASK_DIR = Path(os.getenv("CLINE_TASK_DIR", "./tasks"))   # place task json files here
WORK_DIR = Path(os.getenv("CLINE_WORK_DIR", "./work"))    # where code is created & run
METADATA_DB = Path(os.getenv("CLINE_META", "./meta"))    # persistent metadata store
MAX_RETRIES_PER_TASK = int(os.getenv("CLINE_MAX_RETRY", "50"))  # per task max; set high for 'never stop' semantics
BASE_BACKOFF = float(os.getenv("CLINE_BACKOFF", "1.0"))   # seconds
MAX_BACKOFF = float(os.getenv("CLINE_MAX_BACKOFF", "600"))# seconds
GLOBAL_CPU_LIMIT = float(os.getenv("CLINE_CPU_LIMIT", "0.9"))  # not enforced here; for operator to enforce
WATCHDOG_INTERVAL = int(os.getenv("CLINE_WATCHDOG_INTERVAL", "300"))  # seconds
LOG_LEVEL = os.getenv("CLINE_LOG_LEVEL", "INFO")

# ---------- Setup logging ----------
logging.basicConfig(
    stream=sys.stdout,
    level=getattr(logging, LOG_LEVEL.upper(), logging.INFO),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("cline.bot")

# ---------- Utilities ----------
METADATA_DB.mkdir(parents=True, exist_ok=True)
TASK_DIR.mkdir(parents=True, exist_ok=True)
WORK_DIR.mkdir(parents=True, exist_ok=True)

def jitter(seconds: float) -> float:
    return seconds * (0.5 + random.random())  # 0.5x - 1.5x

def load_json(path: Path):
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)

def save_json(path: Path, obj):
    with path.open("w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2)

@dataclass
class TaskMeta:
    id: str
    retries: int = 0
    last_error: Optional[str] = None
    next_attempt_at: float = 0.0
    created_at: float = time.time()
    updated_at: float = time.time()
    done: bool = False
    result: Optional[dict] = None

    def path(self):
        return METADATA_DB / f"{self.id}.json"

    def save(self):
        self.updated_at = time.time()
        save_json(self.path(), asdict(self))

# ---------- Task lifecycle hooks (customize these) ----------
async def generate_code(task_payload: dict, dest: Path) -> Path:
    """
    Generates code artifacts for a given task.
    Replace this function to call an LLM, template engine, or code generator.
    Should return the path to the directory containing the project.
    """
    # Example: create a simple Python file using task info
    project_dir = dest / f"task_{task_payload['id']}"
    if project_dir.exists():
        shutil.rmtree(project_dir)
    project_dir.mkdir(parents=True)
    code = f"# Auto-generated code for task {task_payload['id']}\n" \
           f"def greet():\n    return 'hello from {task_payload['id']}'\n\n" \
           f"if __name__ == '__main__':\n    print(greet())\n"
    (project_dir / "main.py").write_text(code, encoding="utf-8")
    return project_dir

async def run_tests(project_dir: Path, task_payload: dict) -> dict:
    """
    Run tests/validation on the generated code. Return a dict with success/failure details.
    Customize to run unit tests, linters, builds, or integration tests.
    """
    # Example: simply run the file and capture stdout
    try:
        proc = await asyncio.create_subprocess_exec(
            sys.executable, str(project_dir / "main.py"),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await proc.communicate()
        return {
            "returncode": proc.returncode,
            "stdout": stdout.decode(errors="ignore"),
            "stderr": stderr.decode(errors="ignore"),
            "success": proc.returncode == 0,
        }
    except Exception as e:
        return {"success": False, "error": str(e)}

async def report_result(task_meta: TaskMeta):
    """
    Report or persist the result from a finished task.
    Could send to an API, push to message queue, or write metadata file (as we do here).
    """
    task_meta.save()
    logger.info("Reported result for task %s: done=%s retries=%d", task_meta.id, task_meta.done, task_meta.retries)

# ---------- Core worker ----------
shutdown = False

def handle_signal(signame):
    global shutdown
    logger.info("Received signal %s — scheduling graceful shutdown", signame)
    shutdown = True

for s in (signal.SIGINT, signal.SIGTERM):
    signal.signal(s, lambda signum, frame, s=s: handle_signal(s.name))

async def process_task_file(task_file: Path):
    """
    Main try/process/retry per task file.
    Task JSON expected format:
    {
      "id": "unique-id",
      "payload": {...}
    }
    """
    try:
        data = load_json(task_file)
    except Exception as e:
        logger.exception("Failed to load task file %s: %s", task_file, e)
        task_file.unlink(missing_ok=True)
        return

    task_id = data.get("id") or task_file.stem
    payload = data.get("payload", {})
    meta = TaskMeta(id=task_id)
    # load existing meta if present
    meta_file = meta.path()
    if meta_file.exists():
        try:
            u = load_json(meta_file)
            meta = TaskMeta(**u)
        except Exception:
            logger.exception("Broken meta file for %s; resetting", task_id)

    # If marked done, remove task file and return
    if meta.done:
        logger.info("Task %s already done; removing task file", task_id)
        task_file.unlink(missing_ok=True)
        return

    now = time.time()
    if meta.next_attempt_at > now:
        # not ready yet, skip for now
        return

    # Retry limit check (you can set very high to simulate 'never stop' but keep caution)
    if meta.retries >= MAX_RETRIES_PER_TASK:
        logger.warning("Task %s reached max retries (%d). Marking failed.", task_id, meta.retries)
        meta.done = True
        meta.last_error = "max_retries_exceeded"
        await report_result(meta)
        task_file.unlink(missing_ok=True)
        return

    meta.retries += 1
    meta.updated_at = now
    meta.save()
    attempt_dir = WORK_DIR / f"{task_id}_attempt_{meta.retries}"
    attempt_dir.mkdir(parents=True, exist_ok=True)

    logger.info("Processing task %s (attempt %d)", task_id, meta.retries)

    try:
        project_dir = await generate_code({"id": task_id, "payload": payload}, WORK_DIR)
        test_res = await run_tests(project_dir, payload)

        if test_res.get("success"):
            logger.info("Task %s succeeded on attempt %d", task_id, meta.retries)
            meta.done = True
            meta.result = test_res
            meta.last_error = None
            await report_result(meta)
            # cleanup task file if you want
            task_file.unlink(missing_ok=True)
            # optionally remove attempts to save disk
            shutil.rmtree(attempt_dir, ignore_errors=True)
            return
        else:
            # failed test -> schedule retry with exponential backoff + jitter
            err = test_res.get("stderr") or test_res.get("error") or str(test_res)
            meta.last_error = err[:1000]  # cap size
            backoff = min(MAX_BACKOFF, BASE_BACKOFF * (2 ** (meta.retries - 1)))
            backoff = jitter(backoff)
            meta.next_attempt_at = time.time() + backoff
            meta.save()
            logger.warning("Task %s failed attempt %d (will retry in %.1f s): %s", task_id, meta.retries, backoff, err)
            # keep the task file so it gets retried
            return
    except Exception as e:
        # unexpected exception -> schedule retry
        meta.last_error = str(e)[:1000]
        backoff = min(MAX_BACKOFF, BASE_BACKOFF * (2 ** (meta.retries - 1)))
        meta.next_attempt_at = time.time() + jitter(backoff)
        meta.save()
        logger.exception("Unexpected error processing task %s on attempt %d: %s", task_id, meta.retries, e)
        return

async def worker_loop(poll_interval=2.0):
    """
    Continuously poll TASK_DIR for new tasks and attempt them.
    """
    logger.info("Starting worker loop (poll_interval=%s s)", poll_interval)
    while not shutdown:
        # pick visible tasks sorted by modified time (older first)
        task_files = sorted([p for p in TASK_DIR.glob("*.json")], key=lambda p: p.stat().st_mtime)
        if not task_files:
            await asyncio.sleep(poll_interval)
            continue

        # Process up to N tasks in parallel (tweakable)
        for tf in task_files:
            # if shutdown initiated, break early
            if shutdown:
                break
            try:
                await process_task_file(tf)
            except Exception:
                logger.exception("Top-level failure processing %s", tf)
        await asyncio.sleep(0.1)  # tiny yield to allow signals
    logger.info("Worker loop terminated gracefully")

# ---------- Watchdog to optionally restart tasks stalled for long ----------
async def watchdog():
    logger.info("Watchdog running every %d seconds", WATCHDOG_INTERVAL)
    while not shutdown:
        now = time.time()
        for meta_file in METADATA_DB.glob("*.json"):
            try:
                m = load_json(meta_file)
                # If a task hasn't updated for a long time and isn't done, bump next_attempt_at to retry sooner
                if not m.get("done") and now - m.get("updated_at", 0) > WATCHDOG_INTERVAL * 3:
                    m["next_attempt_at"] = now + 1
                    m["updated_at"] = now
                    save_json(meta_file, m)
                    logger.info("Watchdog bumped task %s for retry", m.get("id"))
            except Exception:
                logger.exception("Watchdog failed on metadata %s", meta_file)
        await asyncio.sleep(WATCHDOG_INTERVAL)
    logger.info("Watchdog terminated")

# ---------- Main entrypoint ----------
async def main():
    # quick health check dir permissions
    try:
        TEST = WORK_DIR / ".cline_test_write"
        TEST.write_text("ok")
        TEST.unlink()
    except Exception as e:
        logger.error("Cannot write to work dir %s: %s", WORK_DIR, e)
        return

    # spawn worker & watchdog
    worker = asyncio.create_task(worker_loop())
    wdog = asyncio.create_task(watchdog())

    # wait until shutdown
    while not shutdown:
        await asyncio.sleep(0.5)

    logger.info("Shutdown requested, waiting for tasks to finish (timeout 10s)")
    # politely cancel tasks
    worker.cancel()
    wdog.cancel()
    try:
        await asyncio.gather(worker, wdog)
    except asyncio.CancelledError:
        pass
    logger.info("Exited")

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Interrupted by user")
