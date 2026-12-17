"""Generate the fixed diffusion manifests and an independent 2D oracle."""
import argparse
import hashlib
import json
from pathlib import Path

SIDE = 128
SEEDS = (17, 29, 43, 61)


def oracle(seed):
    grid = [
        [512 + (17 * seed + 3 * r**2 + 5 * c**2 + 7 * r * c) % 997
         if min(r, c) == 0 or max(r, c) == SIDE - 1 else seed
         for c in range(SIDE)]
        for r in range(SIDE)
    ]
    for _ in range(32):
        next_grid = [row.copy() for row in grid]
        for r in range(1, SIDE - 1):
            for c in range(1, SIDE - 1):
                next_grid[r][c] = (
                    grid[r - 1][c] + grid[r + 1][c] + grid[r][c - 1] + grid[r][c + 1]
                ) // 4
        grid = next_grid
    flat = [value for row in grid for value in row]
    return f"sum={sum(flat):016x} weighted={sum(i * v for i, v in enumerate(flat, 1)):016x}\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wasm", required=True, type=Path)
    parser.add_argument("--out-dir", required=True, type=Path)
    args = parser.parse_args()
    with args.wasm.open("rb") as f:
        wasm = f.read(847)
    if hashlib.sha256(wasm).hexdigest() != "db4d93522512d3a697bf11b52d61bf94d22368c2c7340ab34123f44efc88b144":
        parser.error("Wasm must be the pinned diffusion module")
    args.out_dir.mkdir()
    (args.out_dir / "diffusion.wasm").write_bytes(wasm)
    expected = {}
    for seed in SEEDS:
        name = f"diffusion-{seed}"
        data = (
            f'name = "{name}"\nentry = "diffusion.wasm"\nruntime = "wasm"\n'
            'memory = "8MiB"\nstorage = "0B"\ncpu = "1core"\n'
            'filesystem = "none"\nnetwork = "deny"\nrestart = "never"\n\n[env]\n'
            f'SEED = "{seed}"\n'
        )
        (args.out_dir / f"{name}.toybox").write_bytes(data.encode("ascii"))
        expected[name] = oracle(seed)
        assert len(expected[name]) == 47
    (args.out_dir / "expected.json").write_bytes(
        (json.dumps(expected, indent=2) + "\n").encode("ascii")
    )


if __name__ == "__main__":
    main()
