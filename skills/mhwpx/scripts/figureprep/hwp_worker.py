"""Bridge to the private-desktop Hancom Automation worker."""

import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from .package import write_json

ROOT = Path(__file__).resolve().parent
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class HwpRegistrationError(Exception):
    """The native worker cannot access any document in this session."""


def native_export(jobs, *, partial=False):
    if not jobs:
        return []
    with TemporaryDirectory(dir=jobs[0][1].parent) as tmp:
        request = Path(tmp) / "request.json"
        entries = []
        for i, job in enumerate(jobs):
            hwpx, out = job[:2]
            entry = {
                "input": str(hwpx.resolve()),
                "pdf": str(out.resolve()),
                "record": str(Path(tmp).resolve() / f"{i}.json"),
            }
            if len(job) >= 3:
                entry["normalized"] = str(job[2].resolve())
            if len(job) == 4:
                entry["equation"] = job[3]
            entries.append(entry)
        write_json(request, entries)
        command = [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(ROOT / "native_export.ps1"),
            "-Request",
            str(request.resolve()),
        ]
        worker_error = None
        try:
            run = subprocess.run(
                command,
                capture_output=True,
                check=False,
                # The shared Hancom session may wait up to 120 s before the first job.
                timeout=120 + max(90, len(jobs) * 20),
                creationflags=NO_WINDOW,
            )
        except subprocess.TimeoutExpired as exc:
            subprocess.run(
                command + ["-CleanupTimedOut"],
                capture_output=True,
                check=False,
                timeout=10,
                creationflags=NO_WINDOW,
            )
            if not partial:
                raise
            worker_error = str(exc)
        else:
            if run.returncode == 23:
                error = json.loads(Path(str(request) + ".init-error.json").read_text(encoding="utf-8-sig"))
                raise HwpRegistrationError(f"한글 Automation 보안 모듈 초기화 실패: {error['reason']}")
            if run.returncode:
                worker_error = (
                    run.stderr.decode(errors="replace")[-1500:] or f"한글 워커 종료 코드 {run.returncode}"
                )
                if not partial:
                    raise RuntimeError(worker_error)
        records = []
        for entry in entries:
            try:
                record = json.loads(Path(entry["record"]).read_text(encoding="utf-8-sig"))
                if record["status"] not in ("exported", "failed"):
                    raise ValueError("한글 워커의 작업 결과를 확인할 수 없습니다.")
            except (OSError, ValueError, KeyError, TypeError) as exc:
                if not partial:
                    raise
                started = Path(str(request) + ".owner.json").is_file()
                record = {
                    "status": "interrupted" if started else "failed",
                    "reason": worker_error or str(exc),
                }
            records.append(record)
        if partial and worker_error:
            # Only the verified suffix beyond the last started job can be regrouped.
            try:
                last = int(Path(str(request) + ".started").read_text(encoding="ascii"))
            except (OSError, ValueError):
                last = -1
            if (0 <= last < len(records) and
                    all(r["status"] in ("exported", "failed") for r in records[:last]) and
                    all(r["status"] == "interrupted" for r in records[last + 1:])):
                for record in records[last + 1:]:
                    record["status"] = "unstarted"
        return records
