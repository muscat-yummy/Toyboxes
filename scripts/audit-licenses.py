"""Check the entire Cargo lockfile and refresh redistributable notices. Python 3.11+."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import subprocess
import tomllib

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = "registry+https://github.com/rust-lang/crates.io-index"

# Exact reviewed expressions; no substring matches, even on OR alternatives.
# Slash is deprecated Cargo notation for OR.
POLICY = {
    "MIT": "MIT",
    "MIT/Apache-2.0": "MIT",
    "MIT OR Apache-2.0": "MIT",
    "Apache-2.0 OR MIT": "MIT",
    "Unlicense OR MIT": "MIT",
    "Apache-2.0 WITH LLVM-exception OR Apache-2.0 OR MIT": "MIT",
    "(MIT OR Apache-2.0) AND Unicode-3.0": "MIT AND Unicode-3.0",
    "Zlib": "Zlib",
}

# Some crate archives omit their workspace-root LICENSE-MIT. Only accept those
# archives whose .cargo_vcs_info.json refers to the exact reviewed commit.
WASMI = "https://github.com/wasmi-labs/wasmi/blob/73043945031ca07ab283bcad9d0d45c0c01cb4c7/LICENSE-MIT"
WASM_TOOLS = "https://github.com/bytecodealliance/wasm-tools/blob/e66235859a6ec0502bf6f9dcc358953eda4cafcc/LICENSE-MIT"
UPSTREAM = dict.fromkeys(("wasmi", "wasmi_collections", "wasmi_core", "wasmi_ir"), WASMI)
UPSTREAM["wasmparser"] = WASM_TOOLS


def notices(package, choice):
    root = Path(package["manifest_path"]).parent
    files = {p.name.upper(): p for p in root.iterdir() if p.is_file()}
    primary = next((files[key] for key in ("LICENSE-MIT", "LICENSE.TXT", "LICENSE", "LICENSE.MD") if key in files), None)
    if primary:
        yield primary.read_text(encoding="utf-8")
    else:
        link = UPSTREAM.get(package["name"])
        rev = json.loads((root / ".cargo_vcs_info.json").read_bytes())["git"]["sha1"]
        if not link or not rev or link.split("/")[-2] != rev:
            raise SystemExit(f"license text missing; review {package['name']} {package['version']}")
        yield (ROOT / "THIRD_PARTY" / f"{rev}.txt").read_text(encoding="utf-8")
    if "Unicode-3.0" in choice:
        yield files["LICENSE-UNICODE"].read_text(encoding="utf-8")
    for key in ("NOTICE", "NOTICE.TXT", "COPYRIGHT"):
        if key in files:
            yield files[key].read_text(encoding="utf-8")


def inventory():
    metadata = json.loads(subprocess.check_output(
        ["cargo", "metadata", "--locked", "--offline", "--format-version", "1", "--all-features"],
        cwd=ROOT,
    ))
    locked = tomllib.loads((ROOT / "Cargo.lock").read_text(encoding="utf-8"))["package"]
    expected = {(p["name"], p["version"], p.get("source")) for p in locked}
    packages = metadata["packages"]
    if expected != {(p["name"], p["version"], p["source"]) for p in packages}:
        raise SystemExit("metadata does not cover the entire lockfile; review manually")
    rows = []
    texts = defaultdict(list)
    for p in sorted(packages, key=lambda p: (p["name"], p["version"])):
        name, version, license_id = p["name"], p["version"], p["license"]
        if p["id"] in metadata["workspace_members"]:
            if license_id != "MIT":
                raise SystemExit(f"{name}: workspace license must be MIT")
            continue
        if p["source"] != REGISTRY or license_id not in POLICY:
            raise SystemExit(f"dependency requires review: {name} {version} {p['source']} {license_id}")
        choice = POLICY[license_id]
        for notice in notices(p, choice):
            normalized = "\n".join(line.rstrip() for line in notice.splitlines()).strip()
            if not normalized:
                raise SystemExit(f"missing text for {name} {version}")
            texts[normalized].append(f"{name} {version}")
        rows.append(f"| [{name}](https://crates.io/crates/{name}/{version}) | {version} | {license_id} | {choice} |")

    heading = f"""# Third-party Rust dependencies

ToyBoxes code is MIT. Dependencies retain their own terms. Include
[the notices](THIRD_PARTY_NOTICES.txt) when redistributing. This inventory
covers all {len(rows)} non-workspace packages in Cargo.lock across every target,
including development and build dependencies; not all are linked in the CLI.
The [Python runtime notices](runtimes/python/licenses/) cover the embedded
interpreter separately. This inventory excludes OS libraries, the system
toolchain and user-supplied payloads.

Generated with Python 3.11+ and Cargo: `cargo fetch --locked`, then
`python3 scripts/audit-licenses.py --write`. Review changed package sources and
notices before merging. CI omits `--write` and rejects unknown terms, non-registry
dependencies and stale files. This check reads declared licenses, not every line
of third-party code. Copies for omitted workspace-root license texts come from
[Wasmi]({WASMI}) and [wasm-tools]({WASM_TOOLS}).

| Crate | Version | Declared | Selected |
| --- | --- | --- | --- |
"""
    blocks = [f"{', '.join(names)}\n{'=' * 65}\n{text}" for text, names in texts.items()]
    return {
        "THIRD_PARTY.md": heading + "\n".join(rows) + "\n",
        "THIRD_PARTY_NOTICES.txt": "\n\n\n".join(blocks) + "\n",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    for name, contents in inventory().items():
        path = ROOT / name
        if args.write:
            path.write_text(contents, encoding="utf-8", newline="\n")
        elif not path.exists() or path.read_text(encoding="utf-8") != contents:
            raise SystemExit(f"{name} is stale; inspect and refresh with --write")
    print("Cargo license policy and notices: OK")
