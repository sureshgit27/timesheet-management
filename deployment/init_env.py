"""Generate private, separate Docker environment files without overwriting credentials."""
import argparse
import ipaddress
from pathlib import Path
import re
import secrets
import subprocess
import os


def domain_name(value: str) -> str:
    labels = value.split(".")
    if (len(value) > 253 or len(labels) < 2 or
            any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", x) for x in labels)
            or not re.search(r"[a-z]", labels[-1])
            or labels[-1] in {"local", "localhost", "invalid", "test", "example", "internal"}):
        raise ValueError("Use a lowercase public DNS hostname, without a URL, port, or path.")
    return value


def proxy_network(value: str) -> tuple[str, str]:
    network = ipaddress.IPv4Network(value)
    private = [ipaddress.IPv4Network(x) for x in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]
    if network.prefixlen != 24 or not any(network.subnet_of(block) for block in private):
        raise ValueError("Use an unused private IPv4 /24 subnet.")
    return str(network), str(network.network_address + 250)


def make_values(mode: str, domain: str | None, subnet: str | None) -> dict[str, str]:
    if mode == "production":
        if not domain:
            raise ValueError("Production requires --domain.")
        host = domain_name(domain)
        origin, delivery, default_subnet = f"https://{host}", "disabled", "172.30.248.0/24"
    elif mode == "local":
        if domain:
            raise ValueError("Do not specify --domain in local mode.")
        host, origin, delivery, default_subnet = "localhost", "http://localhost:8080", "local", "172.30.247.0/24"
    else:
        raise ValueError("Unknown mode.")
    network, proxy = proxy_network(subnet or default_subnet)
    passwords = [secrets.token_hex(32) for _ in range(3)]
    while len(set(passwords)) != 3:
        passwords = [secrets.token_hex(32) for _ in range(3)]
    return {
        "TS_DOCKER_ROOT_PASSWORD": passwords[0],
        "TS_DOCKER_MIGRATE_PASSWORD": passwords[1],
        "TS_DOCKER_APP_PASSWORD": passwords[2],
        "TS_DOCKER_JWT_SECRET": secrets.token_hex(48),
        "TS_DOCKER_PUBLIC_ORIGIN": origin,
        "TS_DOCKER_DOMAIN": host,
        "TS_DOCKER_PROXY_SUBNET": network,
        "TS_DOCKER_PROXY_IP": proxy,
        "TS_DOCKER_RECOVERY_DELIVERY": delivery,
        "TS_DOCKER_NOTIFICATION_DELIVERY": delivery,
    }


def git_status(root: Path, args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=False)


def require_ignored(root: Path, name: str) -> None:
    tracked = git_status(root, ["ls-files", "--", name])
    if tracked.returncode or tracked.stdout.strip():
        raise ValueError(f"{name} must not be tracked by Git.")
    if git_status(root, ["check-ignore", "--quiet", "--", name]).returncode != 0:
        raise ValueError(f"Add /{name} to your root .gitignore before generating credentials.")


def write_env(root: Path, mode: str, values: dict[str, str]) -> Path:
    name = ".env.docker.production" if mode == "production" else ".env.docker"
    require_ignored(root, name)
    if mode == "production":
        require_ignored(root, ".env.docker.production.mail")
    target = root / name
    # O_EXCL prevents accidental secret rotation and refuses any existing symlink.
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
        stream.write("# Private Docker credentials. Never commit or share.\n")
        stream.writelines(f"{key}={value}\n" for key, value in values.items())
    return target


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["local", "production"], default="local")
    parser.add_argument("--domain")
    parser.add_argument("--proxy-subnet")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    try:
        values = make_values(args.mode, args.domain, args.proxy_subnet)
        path = write_env(root, args.mode, values)
    except FileExistsError:
        parser.error("Environment file already exists; preserve it. Existing MySQL volumes use the original credentials.")
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(f"Created {path.name}; credentials were not displayed.")
    if os.name == "nt":
        print("Windows: restrict access to this file using NTFS permissions.")


if __name__ == "__main__":
    main()
