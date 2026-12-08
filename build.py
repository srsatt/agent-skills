#!/usr/bin/env python3
"""Compile the tracked skill sources and their pinned dependencies."""

import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parent
NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
REFERENCE = re.compile(r"\$([a-z][a-z0-9]*(?:-[a-z0-9]+)*)")
MANIFEST = ".skill-build.json"


def files(directory):
    result = {}
    if directory.exists():
        for path in directory.rglob("*"):
            if path.is_symlink():
                raise ValueError(f"Refusing symlink in generated skills: {path}")
            if path.is_file() and path != directory / MANIFEST:
                result[path.relative_to(directory).as_posix()] = (
                    hashlib.sha256(path.read_bytes()).hexdigest() + f":{path.stat().st_mode & 0o111:o}"
                )
    return result


def render(stage):
    catalog = json.loads(subprocess.check_output(
        [os.environ.get("PKL", "pkl"), "eval", str(ROOT / "src/meta-skills/catalog.pkl")],
        text=True,
    ))
    pins = json.loads((ROOT / "src/skill-pins.json").read_text())
    if pins.get("version") != 2 or not isinstance(pins.get("skills"), dict):
        raise ValueError("Invalid source skill pins")
    source = ROOT / "src/skills"
    output = stage / "skills"
    if any(path.is_symlink() for path in source.rglob("*")):
        raise ValueError("Refusing symlink in source skills")
    shutil.copytree(source, output)
    selected = set(catalog["standalonePins"])
    definitions = set()
    for skill in catalog["skills"]:
        name, document, dependencies = skill["name"], skill["document"], skill["dependencies"]
        if not NAME.fullmatch(name) or not name.startswith("meta-") or name in definitions:
            raise ValueError(f"Invalid or duplicate meta-skill: {name}")
        definitions.add(name)
        frontmatter = document.split("---\n", 2)
        description = re.search(r"(?m)^description:\s*(.+)$", frontmatter[1]) if len(frontmatter) == 3 else None
        if (len(frontmatter) != 3 or frontmatter[0] != ""
                or not re.search(r"(?m)^name:\s*" + re.escape(name) + r"\s*$", frontmatter[1])
                or not description):
            raise ValueError(f"Invalid skill frontmatter: {name}")
        try:
            if not isinstance(json.loads(description.group(1)), str):
                raise ValueError()
        except ValueError:
            raise ValueError(f"Description must be a quoted YAML string: {name}") from None
        missing = set(REFERENCE.findall(document)) - dependencies.keys()
        if missing:
            raise ValueError(f"{name} has undeclared skill references: {', '.join(sorted(missing))}")
        if (output / name).exists():
            raise ValueError(f"Meta-skill conflicts with normal skill: {name}")
        for dependency, spec in dependencies.items():
            if not NAME.fullmatch(dependency):
                raise ValueError(f"Invalid skill dependency: {dependency}")
            origin = spec["source"]
            if origin == "locked":
                selected.add(dependency)
            elif origin == "package" and not (source / dependency / "SKILL.md").is_file():
                raise ValueError(f"Missing package dependency: {dependency}")
            elif origin not in ("package", "dotfiles", "work"):
                raise ValueError(f"Unknown dependency source: {origin}")
        assets = ROOT / "src/meta-skills/assets" / name
        if assets.exists():
            if any(path.is_symlink() for path in assets.rglob("*")):
                raise ValueError(f"Refusing symlink in meta-skill assets: {name}")
            shutil.copytree(assets, output / name)
        else:
            (output / name).mkdir()
        (output / name / "SKILL.md").write_text(document)
    source_names = {path.stem for path in (ROOT / "src/meta-skills").glob("meta-*.pkl")}
    if source_names != definitions:
        raise ValueError("Meta-skill catalog does not match definitions: " + ", ".join(sorted(source_names ^ definitions)))
    missing_pins = selected - pins["skills"].keys()
    if missing_pins:
        raise ValueError("Missing pinned skill metadata: " + ", ".join(sorted(missing_pins)))
    for name in selected:
        entry = pins["skills"][name]
        if (not NAME.fullmatch(name) or not isinstance(entry, dict)
                or not all(entry.get(k) for k in ("source", "sourceType", "computedHash"))
                or not re.fullmatch(r"[a-f0-9]{64}", entry["computedHash"])):
            raise ValueError(f"Invalid pinned skill metadata: {name}")
    lock = {"version": 2, "skills": {name: pins["skills"][name] for name in sorted(selected)}}
    lock_path = stage / "skills-lock.json"
    lock_path.write_text(json.dumps(lock, indent=2, ensure_ascii=False) + "\n")
    manifest = {"files": files(output), "lock": hashlib.sha256(lock_path.read_bytes()).hexdigest()}
    (output / MANIFEST).write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")


def check_existing(output, desired, current_lock, desired_lock):
    old = files(output)
    new = files(desired)
    manifest = output / MANIFEST
    previous_manifest = json.loads(manifest.read_text()) if manifest.exists() else {}
    previous = previous_manifest.get("files", {})
    for name in previous.keys() - old.keys():
        if name in new:
            raise ValueError(f"Refusing to recreate removed generated file: {name}")
    for name, digest in old.items():
        if name not in previous and name not in new:
            raise ValueError(f"Refusing to remove unmanaged generated file: {name}")
        if name in previous and digest != previous[name] and digest != new.get(name):
            raise ValueError(f"Refusing to overwrite edited generated file: {name}")
    if current_lock.exists():
        current_hash = hashlib.sha256(current_lock.read_bytes()).hexdigest()
        desired_hash = hashlib.sha256(desired_lock.read_bytes()).hexdigest()
        if (current_hash not in (previous_manifest.get("lock"), desired_hash)
                and json.loads(current_lock.read_text()) != json.loads(desired_lock.read_text())):
            raise ValueError("Refusing to overwrite edited skills-lock.json")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="Check that generated outputs are current")
    args = parser.parse_args()
    with (ROOT / ".build.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with tempfile.TemporaryDirectory(prefix=".skills-build-", dir=ROOT) as temp:
            stage = Path(temp)
            render(stage)
            output, desired = ROOT / "skills", stage / "skills"
            current_lock = ROOT / "skills-lock.json"
            desired_lock = stage / "skills-lock.json"
            if output.is_symlink() or current_lock.is_symlink():
                raise ValueError("Refusing symlinked generated output")
            unchanged = (output.exists() and files(output) == files(desired)
                         and (output / MANIFEST).is_file()
                         and (output / MANIFEST).read_bytes() == (desired / MANIFEST).read_bytes()
                         and current_lock.is_file() and current_lock.read_bytes() == desired_lock.read_bytes())
            if args.check:
                if not unchanged:
                    raise ValueError("Generated skills are stale; run python3 build.py")
                return
            if unchanged:
                return
            check_existing(output, desired, current_lock, desired_lock)
            backup = stage / "previous-skills"
            had_output = output.exists()
            if had_output:
                output.rename(backup)
            try:
                desired.rename(output)
                os.replace(desired_lock, current_lock)
            except BaseException:
                if output.exists():
                    shutil.rmtree(output)
                if had_output:
                    backup.rename(output)
                raise
    print("Built skills and skills-lock.json")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        print(f"skill build: {error}", file=sys.stderr)
        sys.exit(1)
