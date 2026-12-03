#!/usr/bin/env python3
"""Shared deterministic serialization, hashing and tool-version utilities.

This module deliberately contains no timestamps, random values or process-dependent
IDs.  Absolute paths are evidence in reports, but callers exclude them from the
combined content fingerprint so identical content is portable between directories.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import zipfile

FINGERPRINT_SCHEMA = "pptx-reproducibility/1.0"
ZIP_TIMESTAMP = (1980, 1, 1, 0, 0, 0)
ZIP_COMPRESSLEVEL = 6


def canonical_bytes(value):
    """Canonical UTF-8 JSON: sorted keys, compact separators, no NaN/Infinity."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def stable_id(value):
    """Stable SHA-256 ID independent of interpreter hash randomization."""
    return "id-" + sha256_bytes(str(value).encode("utf-8"))[:24]


def file_record(path, role, logical_path=None):
    """Hash the exact input bytes; unavailable declared inputs remain visible."""
    record = {"role": role, "logical_path": logical_path or os.path.basename(path),
              "path": os.path.abspath(path), "available": False,
              "size_bytes": None, "sha256": None}
    try:
        if not os.path.isfile(path):
            return record
        record["size_bytes"] = os.path.getsize(path)
        record["sha256"] = sha256_file(path)
        record["available"] = True
    except OSError as exc:
        record["error"] = str(exc)
    return record


def fingerprint_file_record(record):
    """Only stable, semantic fields participate in the combined fingerprint."""
    return {"role": record["role"], "logical_path": record["logical_path"],
            "available": record["available"], "size_bytes": record["size_bytes"],
            "sha256": record["sha256"]}


def write_deterministic_zip(path, parts):
    """Write a PPTX/ZIP with sorted names and normalized per-entry metadata.

    ``parts`` maps archive names to bytes or strings.  Building the complete map
    first also prevents accidental duplicate entries during template adaptation.
    """
    normalized = {}
    for name, data in parts.items():
        if not name or name.startswith("/") or ".." in name.split("/"):
            raise ValueError(f"unsafe ZIP entry name: {name!r}")
        if name in normalized:
            raise ValueError(f"duplicate ZIP entry: {name}")
        normalized[name] = data.encode("utf-8") if isinstance(data, str) else bytes(data)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED,
                         compresslevel=ZIP_COMPRESSLEVEL) as zf:
        for name in sorted(normalized):
            info = zipfile.ZipInfo(name, ZIP_TIMESTAMP)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = 0o600 << 16
            info.internal_attr = 0
            info.comment = b""
            info.extra = b""
            zf.writestr(info, normalized[name], compress_type=zipfile.ZIP_DEFLATED,
                        compresslevel=ZIP_COMPRESSLEVEL)


def read_zip_parts(path):
    """Read raw uncompressed parts deterministically; reject ambiguous duplicates."""
    parts = {}
    with zipfile.ZipFile(path) as zf:
        for info in sorted(zf.infolist(), key=lambda item: item.filename):
            if info.filename in parts:
                raise ValueError(f"duplicate ZIP entry in input: {info.filename}")
            parts[info.filename] = zf.read(info.filename)
    return parts


def _version_output(path, arguments):
    try:
        proc = subprocess.run([path] + list(arguments), capture_output=True, text=True,
                              timeout=20, check=False)
        output = "\n".join(x for x in (proc.stdout, proc.stderr) if x).strip()
        lines = [line.strip() for line in output.splitlines() if line.strip()]
        return {"returncode": proc.returncode,
                "version": lines[0] if lines else None,
                "version_output_sha256": sha256_bytes(output.encode("utf-8"))}
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"returncode": 127, "version": None, "error": str(exc),
                "version_output_sha256": None}


def probe_tool(kind, executable_names, version_arguments=("--version",)):
    """Record executable availability and its actual reported version."""
    if isinstance(executable_names, str):
        executable_names = (executable_names,)
    path = None
    for name in executable_names:
        path = shutil.which(name)
        if path:
            break
    record = {"kind": kind, "name": (os.path.basename(path) if path
                                      else executable_names[0]),
              "path": path, "available": bool(path), "version": None}
    if path:
        record.update(_version_output(path, version_arguments))
    else:
        record.update({"returncode": 127, "version_output_sha256": None})
    return record


def renderer_inventory():
    """Capture every tool that participates in PPTX delivery/render checking."""
    return {
        "libreoffice": probe_tool("libreoffice", ("soffice", "libreoffice"),
                                  ("--version",)),
        "pdftoppm": probe_tool("pdftoppm", "pdftoppm", ("-v",)),
        "pdftocairo": probe_tool("pdftocairo", "pdftocairo", ("-v",)),
        "pdfinfo": probe_tool("pdfinfo", "pdfinfo", ("-v",)),
    }


def tool_identity(record):
    """Environment identity used in fingerprints (paths intentionally excluded)."""
    return {key: record.get(key) for key in
            ("kind", "name", "available", "version", "returncode",
             "version_output_sha256")}


def combined_fingerprint(payload):
    return sha256_bytes(canonical_bytes(payload))


def natural_slide_key(name):
    match = re.search(r"(\d+)\.xml$", name)
    return (int(match.group(1)) if match else 0, name)
