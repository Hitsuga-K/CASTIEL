"""Maintainer-only offline Windows installer builder. No global installation."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import stat
import subprocess
import sys
import tempfile
from urllib.request import Request, urlopen
import zipfile

ROOT = Path(__file__).resolve().parents[1]
CHUNK = 1024 * 1024

@dataclass(frozen=True)
class Artifact:
    url: str
    sha256: str
    size: int | None = None

MODEL = Artifact(
    "https://huggingface.co/bartowski/Qwen_Qwen3-0.6B-GGUF/resolve/"
    "f9184d8b4c371cb52af5b8cb3d38e55e3cf0f4a0/Qwen_Qwen3-0.6B-Q4_K_M.gguf",
    "9acfc1e001311f34b4252001b626f2e466d592a42065f66571bff3790d4e1b14", 484220320,
)
RUNTIME = Artifact(
    "https://github.com/ggml-org/llama.cpp/releases/download/b13335/llama-b13335-bin-win-cpu-x64.zip",
    "aca0b3e0b4869932c8ff912c44b581c607361711c81a82dac134d93301b63c49", 27314733,
)
NSIS = Artifact(
    "https://downloads.sourceforge.net/project/nsis/NSIS%203/3.13/nsis-3.13.zip",
    "ba63dffc4410ee89193e1cb5a41989991bd77c61068da17e3156d136b7b0b3d8",
)
RUNTIME_SERVER_SHA = "183d46bb17e1882673a7ace0047a6e9eae12603b18394c456dbb5b158b5bb893"


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify(path: Path, artifact: Artifact) -> Path:
    if not path.is_file() or (artifact.size is not None and path.stat().st_size != artifact.size):
        raise ValueError(f"Missing file or unexpected byte count: {path}")
    if digest(path) != artifact.sha256:
        raise ValueError(f"SHA256 mismatch: {path}")
    return path.resolve()


def obtain(artifact: Artifact, target: Path, supplied: Path | None = None) -> Path:
    """Reuse a trusted file only after exact digest validation. Atomically cache downloads."""
    if supplied is not None:
        return verify(supplied, artifact)
    if target.exists():
        return verify(target, artifact)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=target.name + ".", suffix=".part", dir=target.parent)
    partial = Path(temporary)
    try:
        # Keep the source immutable, use only HTTPS URLs and verify the actual bytes.
        request = Request(artifact.url, headers={"User-Agent": "CASTIEL-release-builder/0.1"})
        total = 0
        with os.fdopen(fd,"wb") as out, urlopen(request, timeout=60) as response:
            if not response.geturl().startswith("https://"):
                raise ValueError("Non-HTTPS redirect rejected")
            while chunk := response.read(CHUNK):
                total += len(chunk)
                if artifact.size is not None and total > artifact.size:
                    raise ValueError("Download exceeded pinned size")
                out.write(chunk)
                if total % (32*CHUNK) < CHUNK:
                    print(f"{target.name}: {total // CHUNK} MiB", flush=True)
        verify(partial, artifact)
        os.replace(partial, target)
        return target.resolve()
    finally:
        partial.unlink(missing_ok=True)


def safe_extract(archive: Path, destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as src:
        for record in src.infolist():
            name = record.filename
            parts = PurePosixPath(name).parts
            mode = record.external_attr >> 16
            if (not parts or ".." in parts or name.startswith("/") or "\\" in name
                    or any(":" in p for p in parts) or stat.S_ISLNK(mode)):
                raise ValueError(f"Unsafe archive member: {name}")
            final = destination.joinpath(*parts).resolve()
            if not final.is_relative_to(destination.resolve()):
                raise ValueError(f"Archive member escapes destination: {name}")
        src.extractall(destination)


def select_runtime(unpacked: Path, destination: Path) -> None:
    servers = list(unpacked.rglob("llama-server.exe"))
    if len(servers) != 1 or digest(servers[0]) != RUNTIME_SERVER_SHA:
        raise ValueError("Official runtime server binary mismatch")
    directory = servers[0].parent
    for name in ("ggml-cpu-sse42.dll", "ggml-cpu-x64.dll"):
        if not (directory/name).is_file():
            raise ValueError(f"CPU compatibility backend missing: {name}")
    destination.mkdir(parents=True)
    # Keep all runtime DLLs and supplied license notices, but not CLI/test executables.
    for source in directory.iterdir():
        if source.is_file() and (source.suffix.casefold()==".dll"
           or source.name=="llama-server.exe" or source.name.upper().startswith(("LICENSE","NOTICE"))):
            shutil.copy2(source,destination/source.name)


def checked_run(command: list[str], cwd: Path) -> None:
    print("RUN", subprocess.list2cmdline(command),flush=True)
    subprocess.run(command,cwd=cwd,check=True)


def main() -> int:
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work-dir",type=Path,required=True,help="Isolated staging and artifact directory")
    parser.add_argument("--model-file",type=Path,help="Reuse exact pinned GGUF, read-only")
    parser.add_argument("--runtime-zip",type=Path,help="Reuse exact official CPU ZIP")
    parser.add_argument("--nsis-zip",type=Path,help="Reuse exact portable compiler ZIP")
    args=parser.parse_args()
    if sys.platform != "win32" or sys.maxsize <= 2**32:
        parser.error("Build requires 64-bit Windows and 64-bit Python")
    work=args.work_dir.resolve()
    if work == ROOT or ROOT.is_relative_to(work):
        parser.error("Use a separate staging folder, not the source folder nor its parent")
    work.mkdir(parents=True,exist_ok=True)
    session=Path(tempfile.mkdtemp(prefix="build-",dir=work))
    cache=work/"downloads"
    model=obtain(MODEL,cache/"qwen3-0.6b-q4_k_m.gguf",args.model_file)
    runtime=obtain(RUNTIME,cache/"llama-b13335-bin-win-cpu-x64.zip",args.runtime_zip)
    compiler=obtain(NSIS,cache/"nsis-3.13.zip",args.nsis_zip)
    safe_extract(runtime,session/"runtime")
    safe_extract(compiler,session/"nsis")
    compilers=[p for p in (session/"nsis").rglob("makensis.exe") if (p.parent/"Bin"/"makensis.exe").is_file()]
    if len(compilers)!=1:
        raise ValueError("Expected one portable NSIS root launcher")
    checked_run([sys.executable,"-m","PyInstaller","--noconfirm","--clean",
                 "--distpath",str(session/"dist"),"--workpath",str(session/"pyi"),
                 str(ROOT/"packaging/CASTIEL.spec")],ROOT)
    app=session/"dist/CASTIEL"
    if not (app/"CASTIEL.exe").is_file() or not (app/"_internal/assets/interface/icon/castiel.ico").is_file():
        raise ValueError("PyInstaller layout missing application/resources")
    select_runtime(session/"runtime",app/"_internal/tools/llama.cpp")
    shutil.copytree(ROOT/"packaging/licenses", app/"licenses")
    shutil.copy2(ROOT/"docs/THIRD_PARTY_NOTICES.md", app/"THIRD_PARTY_NOTICES.md")
    # Keep full Python license from this exact installed interpreter if present.
    python_license=Path(sys.base_prefix)/"LICENSE.txt"
    if python_license.is_file():
        shutil.copy2(python_license,app/"licenses/python-runtime-LICENSE.txt")
    # Fail if the notice set is missing from source.
    for name in ("llama.cpp-MIT.txt","Qt-LGPL-3.0.txt","Qt-GPL-3.0.txt","Qwen-Apache-2.0.txt","PyInstaller-COPYING.txt","NSIS-LICENSE.txt"):
        if not (app/"licenses"/name).is_file():
            raise ValueError(f"Missing third-party license: {name}")
    result=session/"CASTIEL_Setup.exe"
    checked_run([str(compilers[0]),"/V3","/INPUTCHARSET","UTF8",f"/DAPP_DIR={app}",f"/DMODEL_FILE={model}",
                 f"/DOUTPUT_FILE={result}",str(ROOT/"packaging/CASTIEL.nsi")],ROOT/"packaging")
    if not result.is_file() or result.stat().st_size < MODEL.size:
        raise ValueError("Setup executable absent or unexpectedly small")
    check=digest(result)
    (session/"CASTIEL_Setup.sha256").write_text(f"{check}  CASTIEL_Setup.exe\n",encoding="ascii")
    (session/"build_manifest.json").write_text(json.dumps({
        "installer_sha256":check,"installer_bytes":result.stat().st_size,
        "runtime_sha256":RUNTIME.sha256,"model_sha256":MODEL.sha256,
        "nsis_sha256":NSIS.sha256,"python":sys.version,
        "status":"PRIVATE BUILD; run clean installation QA and satisfy third-party source obligations before public distribution"
    },indent=2),encoding="utf-8")
    print(f"Setup: {result}\nSHA256: {check}",flush=True)
    return 0


if __name__=="__main__":
    raise SystemExit(main())
