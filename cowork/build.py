"""Builds the Microsoft 365 Copilot Cowork plugin package (ZIP) for the agent-harness MCP server.

    python3 cowork/build.py --mcp-url https://<host>/mcp --oauth-reference-id <Teams Developer Portal OAuth id>

The ZIP holds manifest.json, color.png, outline.png and skills/ at its root (upload it in Cowork:
Plugins -> Add -> Upload). Stdlib only; the icons are generated.
"""
from __future__ import annotations

import argparse
import json
import re
import string
import struct
import sys
import zipfile
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
VERSION = "1.3.0"
ACCENT = (0x0F, 0x6C, 0xBD)


def png(size: int, pixel) -> bytes:
    """RGBA PNG; pixel(x, y) returns an (r, g, b, a) tuple."""
    raw = b"".join(b"\0" + b"".join(bytes(pixel(x, y)) for x in range(size)) for y in range(size))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


def color_icon() -> bytes:
    # Accent square with a white "play" triangle (start a job).
    def pixel(x, y):
        inside = 64 <= x <= 136 and abs(y - 96) <= (x - 64) * 0.6 and abs(y - 96) <= 44
        return (255, 255, 255, 255) if inside else (*ACCENT, 255)
    return png(192, pixel)


def outline_icon() -> bytes:
    # 32x32, white on transparent (Teams rule for outline icons).
    def pixel(x, y):
        edge = x in (1, 30) or y in (1, 30)
        inside = 11 <= x <= 23 and abs(y - 16) <= (x - 11) * 0.6 and abs(y - 16) <= 8
        return (255, 255, 255, 255) if edge or inside else (0, 0, 0, 0)
    return png(32, pixel)


def skill_errors(folder: Path) -> list[str]:
    """Checks the Cowork skill rules: SKILL.md front matter, name == folder (kebab-case), description length."""
    text = (folder / "SKILL.md").read_text(encoding="utf-8")
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    if not m:
        return [f"{folder.name}: SKILL.md has no front matter"]
    front = m.group(1)
    name = re.search(r"^name:\s*(\S+)\s*$", front, re.M)
    desc = re.search(r"^description:\s*\|?\n?(.*?)(?=^\w+:|\Z)", front, re.M | re.S)
    errors = []
    if not name or name.group(1) != folder.name or not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", name.group(1)) \
            or len(name.group(1)) > 64:
        errors.append(f"{folder.name}: name must be kebab-case, <= 64 chars and equal the folder name")
    description = " ".join(desc.group(1).split()) if desc else ""
    if not 1 <= len(description) <= 1024:
        errors.append(f"{folder.name}: description must be 1-1024 chars (is {len(description)})")
    return errors


def manifest(mcp_url: str, oauth_reference_id: str, version: str = VERSION) -> dict:
    if not mcp_url.startswith("https://"):
        raise ValueError("--mcp-url must be https://")
    if not oauth_reference_id.strip():
        raise ValueError("--oauth-reference-id is required (Teams Developer Portal -> Tools -> OAuth client registration)")
    text = string.Template((HERE / "manifest.template.json").read_text(encoding="utf-8")).substitute(
        mcp_url=mcp_url, oauth_reference_id=oauth_reference_id.strip(), version=version)
    return json.loads(text)


def build(mcp_url: str, oauth_reference_id: str, out: Path) -> Path:
    data = manifest(mcp_url, oauth_reference_id)
    skills = [HERE / s["folder"] for s in data["agentSkills"]]
    errors = [e for s in skills for e in skill_errors(s)]
    if errors:
        raise ValueError("; ".join(errors))
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(data, indent=2) + "\n")
        z.writestr("color.png", color_icon())
        z.writestr("outline.png", outline_icon())
        for skill in skills:
            for f in sorted(skill.rglob("*")):
                if f.is_file():
                    z.write(f, f.relative_to(HERE).as_posix())
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--mcp-url", required=True, help="public MCP endpoint, https://<host>/mcp")
    ap.add_argument("--oauth-reference-id", required=True, help="OAuth client registration ID (Teams Developer Portal)")
    ap.add_argument("--out", type=Path, default=Path("dist") / f"agent-harness-cowork-{VERSION}.zip")
    args = ap.parse_args(argv)
    try:
        path = build(args.mcp_url, args.oauth_reference_id, args.out)
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
