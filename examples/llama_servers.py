"""Verify and launch two local llama.cpp servers for IntelliRepo."""

import argparse
import os
from pathlib import Path
import signal
import subprocess
import time

from examples.benchmark_models import checksum
from intellirepo.llama import EMBEDDERS, GENERATORS


def local_server():
    """Support the official, unpacked Linux CUDA release or a binary on PATH."""
    if os.environ.get("LLAMA_SERVER"):
        return os.environ["LLAMA_SERVER"]
    root = Path(".venv/llama").resolve()
    binary = root / "llama-b13735" / "llama-server"
    if binary.is_file():
        cuda = root / "cudart-llama-b13735-bin-ubuntu-cuda-12.8-x64"
        directories = [str(binary.parent), str(cuda), os.environ.get("LD_LIBRARY_PATH")]
        os.environ["LD_LIBRARY_PATH"] = os.pathsep.join(d for d in directories if d)
        return str(binary)
    return "llama-server"


def weights(folder, model, download):
    path = folder / model.filename
    if download and not path.exists():
        folder.mkdir(parents=True, exist_ok=True)
        url = f"https://huggingface.co/{model.repository}/resolve/{model.revision}/{model.filename}"
        partial = path.with_suffix(".part")
        subprocess.run(["curl", "--fail", "--location", "--retry", "3", "--continue-at", "-",
                        "--output", str(partial), url], check=True)
        if checksum(partial) != model.sha256:
            raise ValueError(f"Checksum mismatch for {partial}")
        partial.replace(path)
    elif not path.exists() or checksum(path) != model.sha256:
        raise ValueError(f"Missing or incorrect weights at {path}")
    return path


def command(server, path, model, layers):
    args = [server, "-m", str(path), "--alias", model.alias, "--host", "127.0.0.1", "--port", str(model.port),
            "--parallel", "1", "--no-ui", "--no-warmup", "--n-gpu-layers", layers, "--threads", "6"]
    if model in EMBEDDERS.values():
        return args + ["--embedding", "--pooling", "last", "-c", "8192", "-b", "4096", "-ub", "4096"]
    return args + ["-c", "12288", "-b", "512", "-ub", "256"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--embedding", choices=EMBEDDERS, default="jina-0.5b")
    parser.add_argument("--generator", choices=GENERATORS, default="llama.cpp")
    parser.add_argument("--server")
    parser.add_argument("--directory", type=Path, default=Path(".venv/llama/models"))
    parser.add_argument("--download", action="store_true", help="Download missing pinned weights first")
    parser.add_argument("--download-only", action="store_true")
    parser.add_argument("--cpu", action="store_true", help="Run both servers on CPU")
    parser.add_argument("--gpu-embeddings", action="store_true", help="Also offload Jina to GPU")
    args = parser.parse_args()
    paths = {model: weights(args.directory, model, args.download or args.download_only) for model in (EMBEDDERS[args.embedding], GENERATORS[args.generator])}
    if args.download_only:
        return
    server = args.server or local_server()
    children = []

    def stop(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)
    try:
        for model, path in paths.items():
            layers = "0" if args.cpu or (model in EMBEDDERS.values() and not args.gpu_embeddings) else "99"
            children.append(subprocess.Popen(command(server, path, model, layers)))
        while all(child.poll() is None for child in children):
            time.sleep(1)
        raise SystemExit("A llama-server stopped. Check model settings, free memory and ports 18080/18081.")
    except KeyboardInterrupt:
        pass
    finally:
        for child in children:
            if child.poll() is None:
                child.terminate()
        for child in children:
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


if __name__ == "__main__":
    main()
