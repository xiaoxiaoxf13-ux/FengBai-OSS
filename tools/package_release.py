"""Build the public source archive using only explicitly reviewed files."""
import ast
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
FILES = (
    ".gitignore", "LICENSE", "README.md",
    "启动工作台.cmd", "停止工作台.cmd", "添加任务.cmd",
    "fengbai.py", "server.py", "workbench.py", "jobs.py", "account_store.py",
    "demo/__init__.py", "demo/job.py", "demo/worker.py", "examples/hello.py",
    "web/index.html", "web/leaf.svg", "web/app.js", "web/style.css",
    "web/accounts.js", "web/accounts.css", "docs/workbench.png", "docs/repair.png",
    "tests/test_accounts.py", "tests/test_demo.py", "tests/test_jobs.py",
    "tests/test_launcher.py", "tests/test_workbench.py", "tools/package_release.py",
    "requirements-sync.txt", "docs/devices.png", "fb_package.py", "managed.py", "managed_worker.py",
    "model_provider.py", "sync_transport.py", "sync_center.py", "project_runs.py",
    "project_store.py", "project_control.py", "web/projects.js", "web/projects.css",
    "tests/test_managed.py", "tests/test_project_runs.py", "tests/test_provider.py",
    "tests/test_transport.py", "tests/test_sync_center.py",
    "fengbai_sdk.py", "challenge.py", "examples/quickstart_heal.py",
    "tests/test_v03_features.py",
    "examples/repair_project/project.json", "examples/repair_project/main.py",
    "examples/repair_project/requirements.txt", "examples/repair_project/validation.py",
    "examples/repair_project/modules/__init__.py", "examples/repair_project/modules/job.py",
    "examples/repair_project/tests/test_job.py",
)


def build():
    module = ast.parse((ROOT / "workbench.py").read_text(encoding="utf-8"))
    version = next(ast.literal_eval(n.value) for n in module.body if isinstance(n, ast.Assign)
                   and getattr(n.targets[0], "id", "") == "VERSION")
    if not version or not all(c.isalnum() or c in ".-" for c in version):
        raise ValueError("Invalid release version")
    base = "FengBai-OSS-" + version
    out = ROOT / "dist"
    out.mkdir(exist_ok=True)
    if out.resolve() != out:
        raise ValueError("Use a local dist directory")
    archive = out / (base + ".zip")
    temp = out / (base + ".part")
    with ZipFile(temp, "x") as z:
        for name in sorted(FILES):
            path = ROOT / name
            if not path.is_file() or path.resolve() != path:
                raise ValueError(f"Missing or linked release file: {name}")
            entry = ZipInfo(f"{base}/{name}", date_time=(2026, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            z.writestr(entry, path.read_bytes(), compress_type=ZIP_DEFLATED, compresslevel=9)
    with ZipFile(temp) as z:
        if z.testzip() or len(z.namelist()) != len(set(FILES)):
            raise ValueError("Archive verification failed")
    temp.replace(archive)
    digest = sha256(archive.read_bytes()).hexdigest()
    archive.with_suffix(".zip.sha256").write_text(digest + "  " + archive.name + "\n", encoding="ascii")
    print(f"{archive.name} ({len(FILES)} files)  SHA256 {digest}")


if __name__ == "__main__":
    build()
