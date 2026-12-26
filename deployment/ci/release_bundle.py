"""Package, verify, load, or publish exactly the smoke-tested images on CI only."""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

SERVICES = ("db", "migrate", "api", "worker", "web")
ROOT = Path(__file__).resolve().parents[2]
SHA = re.compile(r"[a-f0-9]{40}\Z")
IMAGE = re.compile(r"sha256:[a-f0-9]{64}\Z")
CID = re.compile(r"[a-f0-9]{12,64}\Z")
VERSION = re.compile(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\Z")
REPOSITORY = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\Z")
ARCHIVE = "images.tar.gz"


class DeliveryError(Exception):
    pass


def release_context(environ=None) -> tuple[str, str]:
    env = os.environ if environ is None else environ
    commit, version = env.get("GITHUB_SHA", ""), env.get("RELEASE_VERSION", "")
    if (env.get("GITHUB_ACTIONS") != "true" or env.get("RUNNER_ENVIRONMENT") != "github-hosted"
            or env.get("GITHUB_EVENT_NAME") != "workflow_dispatch"
            or env.get("GITHUB_REF") != "refs/heads/main"):
        raise DeliveryError("Release operations require a manual main-branch GitHub-hosted run.")
    if not SHA.fullmatch(commit) or not VERSION.fullmatch(version):
        raise DeliveryError("Invalid release commit or semantic version label.")
    return commit, version


def tag(service: str, commit: str) -> str:
    if service not in SERVICES or not SHA.fullmatch(commit):
        raise DeliveryError("Invalid service or commit.")
    return f"timesheet-ci-{service}:{commit}"


def registry_name(repository: str, service: str, commit: str) -> str:
    if not REPOSITORY.fullmatch(repository) or service not in SERVICES or not SHA.fullmatch(commit):
        raise DeliveryError("Invalid registry package identity.")
    return f"ghcr.io/{repository.lower()}/{service}:sha-{commit}"


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def run(*args: str, capture=False) -> str:
    result = subprocess.run(args, cwd=ROOT, check=True,
                            stdout=subprocess.PIPE if capture else None, text=True)
    return result.stdout.strip() if capture else ""


def images_for_running_stack(commit: str) -> dict:
    base = ("docker", "compose", "--env-file", ".env.docker", "-p", "timesheet-lab")
    images = {}
    for service in SERVICES:
        cid = run(*base, "ps", "-a", "-q", service, capture=True)
        if not CID.fullmatch(cid):
            raise DeliveryError(f"Expected one tested container for service {service}.")
        image_id = run("docker", "inspect", "--format", "{{.Image}}", cid, capture=True)
        if not IMAGE.fullmatch(image_id):
            raise DeliveryError("Invalid Docker image identity.")
        local_tag = tag(service, commit)
        run("docker", "image", "tag", image_id, local_tag)
        images[service] = {"id": image_id, "tag": local_tag}
    return images


def save_images(path: Path, tags: list[str]) -> None:
    # Export image layers/config only, never a running container or data volume.
    with gzip.open(path, "wb", compresslevel=6) as output:
        with subprocess.Popen(["docker", "image", "save", *tags], stdout=subprocess.PIPE) as proc:
            try:
                shutil.copyfileobj(proc.stdout, output, 1024 * 1024)
                if proc.wait():
                    raise DeliveryError("Docker image export failed.")
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()


def verify_manifest(directory: Path, commit: str, version: str) -> dict:
    directory = directory.resolve()
    meta, archive = directory / "manifest.json", directory / ARCHIVE
    for file in (meta, archive):
        if not file.is_file() or file.is_symlink() or file.resolve().parent != directory:
            raise DeliveryError("Image bundle is missing or unsafe.")
    try:
        if meta.stat().st_size > 65536:
            raise DeliveryError("Manifest is unexpectedly large.")
        value = json.loads(meta.read_text(encoding="utf-8"))
        if (value["format"] != 1 or value["commit"] != commit or value["release_version"] != version
                or value["archive"] != ARCHIVE or set(value["images"]) != set(SERVICES)):
            raise DeliveryError("Image bundle identity does not match the requested release.")
        for service, image in value["images"].items():
            if image["tag"] != tag(service, commit) or not IMAGE.fullmatch(image["id"]):
                raise DeliveryError("Image identity mismatch.")
        if (type(value["compressed_bytes"]) is not int or value["compressed_bytes"] <= 0
                or value["compressed_bytes"] != archive.stat().st_size or digest(archive) != value["sha256"]):
            raise DeliveryError("Image bundle checksum or byte size mismatch.")
        return value
    except (KeyError, TypeError, ValueError, OSError):
        raise DeliveryError("Invalid release manifest.") from None


def create(directory: Path, commit: str, version: str) -> None:
    directory.mkdir(parents=True, exist_ok=False)
    images = images_for_running_stack(commit)
    archive = directory / ARCHIVE
    save_images(archive, [item["tag"] for item in images.values()])
    manifest = {"format": 1, "commit": commit, "release_version": version, "images": images,
                "archive": ARCHIVE, "sha256": digest(archive), "compressed_bytes": archive.stat().st_size}
    (directory / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    verify_manifest(directory, commit, version)
    print(f"Created verified image bundle for {version}: {manifest['compressed_bytes']} compressed bytes.")


def verify_loaded(manifest: dict) -> None:
    for item in manifest["images"].values():
        actual = run("docker", "image", "inspect", "--format", "{{.Id}}", item["tag"], capture=True)
        if actual != item["id"]:
            raise DeliveryError("Loaded image differs from tested image.")


def load(directory: Path, commit: str, version: str) -> None:
    manifest = verify_manifest(directory, commit, version)
    run("docker", "image", "load", "--input", str(directory / ARCHIVE))
    verify_loaded(manifest)
    print("All five restored Docker image identities match the tested images.")


def publish(directory: Path, commit: str, version: str) -> None:
    manifest = verify_manifest(directory, commit, version)
    verify_loaded(manifest)
    repository = os.environ.get("GITHUB_REPOSITORY", "")
    references = []
    for service, item in manifest["images"].items():
        target = registry_name(repository, service, commit)
        run("docker", "image", "tag", item["tag"], target)
        # Capture registry digest and publish it; SHA tags are mutable in registries.
        output = run("docker", "image", "push", target, capture=True)
        matches = re.findall(r"digest: (sha256:[a-f0-9]{64})", output)
        if not matches:
            raise DeliveryError("Registry push succeeded but digest could not be verified.")
        reference = target.rsplit(":", 1)[0] + "@" + matches[-1]
        references.append(reference)
        print(reference)
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as f:
            f.write(f"### Published image digests for {version}\n\n")
            f.writelines(f"- `{ref}`\n" for ref in references)
            f.write("\nNo live deployment was performed.\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["create", "load", "publish"])
    parser.add_argument("--directory", type=Path, required=True)
    args = parser.parse_args()
    try:
        commit, version = release_context()
        path = args.directory.resolve()
        temp = Path(os.environ["RUNNER_TEMP"]).resolve()
        if path == temp or not path.is_relative_to(temp):
            raise DeliveryError("Release artifacts must remain in the CI temporary directory.")
        {"create": create, "load": load, "publish": publish}[args.action](path, commit, version)
        return 0
    except (DeliveryError, OSError, subprocess.SubprocessError, KeyError) as exc:
        detail = str(exc) if isinstance(exc, DeliveryError) else type(exc).__name__
        print(f"Release failed: {detail}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
