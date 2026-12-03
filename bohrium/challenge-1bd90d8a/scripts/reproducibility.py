#!/usr/bin/env python3
"""Shared, stdlib-only deterministic IDs and reproducibility fingerprints.

Fingerprint schema ``bohr.reproducibility/1.0`` records canonical JSON objects,
individual raw input-file hashes, resolved font/renderer parameters, and one combined
SHA-256. Paths are evidence, not identity: the combined hash uses file content and
roles, so moving the same inputs to another directory does not change it.

Optional ``--data PATH`` and ``--asset PATH`` flags on SVG builders are repeatable
provenance inputs. They do not alter drawing semantics; their exact bytes are bound
into the fingerprint. ``--ledger`` likewise binds an optional canonical JSON ledger.
"""
import hashlib
import json
import os
import platform
import shutil
import subprocess

SCHEMA = "bohr.reproducibility"
SCHEMA_VERSION = "1.0"
UNAVAILABLE = "unavailable"
_UNSET = object()


def canonical_json(value):
    """Canonical UTF-8 JSON text (sorted keys, no insignificant whitespace)."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False)


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def stable_id(label_or_payload, prefix="id"):
    """Return a process-independent SVG id from a label or canonical JSON payload."""
    if isinstance(label_or_payload, str):
        raw = label_or_payload.encode("utf-8")
    else:
        raw = canonical_json(label_or_payload).encode("utf-8")
    return prefix + "-" + sha256_bytes(raw)[:20]


def file_record(path, role, canonical=_UNSET):
    """Hash exact file bytes; optionally add the hash of its parsed canonical JSON."""
    with open(path, "rb") as fh:
        raw = fh.read()
    record = {"role": role, "path": os.fspath(path),
              "bytes": len(raw), "sha256": sha256_bytes(raw)}
    if canonical is not _UNSET:
        record["canonical_sha256"] = sha256_bytes(
            canonical_json(canonical).encode("utf-8"))
    return record


def stdlib_renderer(builder_name):
    """The actual serializer/runtime used by the pure-stdlib SVG builders."""
    return {"name": builder_name + " (Python stdlib SVG)",
            "version": platform.python_version(),
            "version_source": "platform.python_version()"}


def probe_renderer(name, executable=None):
    """Query the selected real export tool, never a hard-coded renderer version."""
    if name == "cairosvg":
        try:
            import cairosvg  # type: ignore
            version = str(cairosvg.__version__)
            return {"name": name, "version": version,
                    "version_source": "cairosvg.__version__"}
        except (ImportError, AttributeError):
            return {"name": name, "version": UNAVAILABLE,
                    "version_source": UNAVAILABLE}
    command_name = executable or name
    if name == "libreoffice" and executable is None:
        command_name = shutil.which("soffice") or shutil.which("libreoffice") or "soffice"
    executable_path = shutil.which(command_name) if os.path.basename(command_name) == command_name else command_name
    if not executable_path:
        return {"name": name, "version": UNAVAILABLE, "version_source": UNAVAILABLE}
    try:
        proc = subprocess.run([executable_path, "--version"], capture_output=True,
                              text=True, timeout=30)
        output = (proc.stdout or proc.stderr or "").strip()
        if proc.returncode == 0 and output:
            return {"name": name, "version": output.splitlines()[0],
                    "version_source": " ".join([executable_path, "--version"])}
    except (OSError, subprocess.TimeoutExpired):
        pass
    return {"name": name, "version": UNAVAILABLE, "version_source": UNAVAILABLE}


def renderer_identity(renderer):
    """Only renderer name/version participate in content identity, not install paths."""
    return {"name": renderer.get("name", UNAVAILABLE),
            "version": renderer.get("version") or UNAVAILABLE}


def _content_records(records):
    fields = ("role", "bytes", "sha256", "canonical_sha256")
    normalized = [{key: rec[key] for key in fields if key in rec} for rec in records]
    return sorted(normalized, key=canonical_json)


def make_fingerprint(builder, builder_version, renderer, canonical, input_files,
                     font, parameters):
    """Build the common builder fingerprint payload and its combined identity.

    ``canonical`` contains spec and optional ledger/layout/style/vocabulary objects.
    Every raw file is listed individually in ``input_files``; data/assets additionally
    receive standard filtered views. The combined hash includes canonical object
    hashes *and* raw bytes hashes, plus actual fonts, layout parameters and versions.
    """
    canonical = dict(canonical)
    canonical_hashes = {key: (sha256_bytes(canonical_json(value).encode("utf-8"))
                              if value is not None else None)
                        for key, value in canonical.items()}
    material = {
        "schema": SCHEMA, "schema_version": SCHEMA_VERSION,
        "builder": {"name": builder, "version": str(builder_version)},
        "renderer": renderer_identity(renderer),
        "canonical_sha256": canonical_hashes,
        "font": font, "parameters": parameters,
        "input_content": _content_records(input_files),
    }
    combined = sha256_bytes(canonical_json(material).encode("utf-8"))
    payload = {
        "schema": SCHEMA, "schema_version": SCHEMA_VERSION,
        "builder": builder, "builder_version": str(builder_version),
        "renderer": dict(renderer),
        "canonical": canonical, "canonical_sha256": canonical_hashes,
        "font": font, "parameters": parameters,
        "input_files": input_files,
        "source_data": [rec for rec in input_files if rec["role"] == "data"],
        "assets": [rec for rec in input_files if rec["role"] == "asset"],
        "fingerprint": combined, "combined_fingerprint": combined,
        "algorithm": "sha256(canonical_json(schema+builder+renderer+canonical hashes+font+parameters+raw input content hashes))",
    }
    # Backward-compatible, explicit spec/data fields; spec_sha256 remains canonical.
    spec_rec = next((rec for rec in input_files if rec["role"] == "spec"), None)
    if spec_rec is not None:
        payload.update({"spec_file": spec_rec["path"],
                        "spec_raw_sha256": spec_rec["sha256"],
                        "spec_sha256": canonical_hashes.get("spec")})
    data = payload["source_data"]
    if data:
        payload["data_files"] = [rec["path"] for rec in data]
        payload["data_sha256"] = data[0]["sha256"] if len(data) == 1 else None
        payload["data_file"] = data[0]["path"] if len(data) == 1 else None
    return payload


def write_fingerprint(path, payload):
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2, sort_keys=True,
                  allow_nan=False)
        fh.write("\n")
    print(f"FINGERPRINT {payload['fingerprint']} -> {path}")
    return payload


def make_delivery_fingerprint(svg_path, renderer, parameters, artifacts=None):
    """Bind exact input SVG bytes, actual export renderer/version and CLI parameters."""
    svg = file_record(svg_path, "svg")
    artifact_content = []
    for fmt, path in sorted((artifacts or {}).items()):
        if path and os.path.isfile(path):
            rec = file_record(path, fmt)
            artifact_content.append({"format": fmt, "bytes": rec["bytes"],
                                     "sha256": rec["sha256"]})
    material = {"schema": SCHEMA + ".delivery", "schema_version": SCHEMA_VERSION,
                "svg_sha256": svg["sha256"], "renderer": renderer_identity(renderer),
                "export_parameters": parameters}
    combined = sha256_bytes(canonical_json(material).encode("utf-8"))
    return {"schema": SCHEMA + ".delivery", "schema_version": SCHEMA_VERSION,
            "input_svg": svg, "renderer": dict(renderer),
            "export_parameters": parameters, "artifacts": artifact_content,
            "fingerprint": combined, "algorithm": "sha256(canonical_json(input SVG sha256+actual renderer name/version+export parameters)); artifact hashes are evidence only"}
