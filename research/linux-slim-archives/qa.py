#!/usr/bin/env python3
"""Build one cold seed and check both exact extracted archives without timing."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import resource
import subprocess

PREREG = "e166fecdc9353f9d958940f8d91cf30eaffd0cce1b5f2a9d7aea8a0cb055f34f"
WASM = "db4d93522512d3a697bf11b52d61bf94d22368c2c7340ab34123f44efc88b144"
ORACLE = "00388ef06d91443f2ab23779ae4ea266476137f7599de2028f1523fa88dad0b5"
CAPACITY = {"memory": 32 << 20, "storage": 0, "cpu": 4000}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def pinned(path, digest):
    data = path.read_bytes()
    assert sha(data) == digest, path.name
    return data


def cap():
    resource.setrlimit(resource.RLIMIT_AS, (128 << 20, 128 << 20))


def compact(obj, lf=False):
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode() + (b"\n" if lf else b"")


def write(path, data):
    with path.open("xb") as f:
        f.write(data)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("gnu", "musl", "fixture", "scratch", "receipt", "provenance"):
        p.add_argument("--" + key, type=Path, required=True)
    for key in ("gnu-sha256", "musl-sha256"):
        p.add_argument("--" + key, required=True)
    a = p.parse_args()
    assert os.geteuid() != 0 and not a.receipt.exists()
    pinned(Path(__file__).resolve().with_name("prereg.md"), PREREG)
    installed = {"gnu": a.gnu.resolve(strict=True), "musl": a.musl.resolve(strict=True)}
    seals = {"gnu": a.gnu_sha256, "musl": a.musl_sha256}
    provenance_pin = "71992e48fc2cc020e870658f18383fd143dec293b6d745f8e287a5118d9cee97"
    prov = json.loads(pinned(a.provenance, provenance_pin))
    assert prov["run_id"] == 49983045533
    for arm, package in installed.items():
        binary = package / "toyboxes"
        item = prov["arms"][arm]
        assert item["variant"] == "slim" and item["elf_sha256"] == seals[arm]
        assert item["target"] == "x86_64-unknown-linux-" + arm
        assert len(pinned(binary, seals[arm])) == item["elf_size"]
        canonical, = package.glob("*.zip")
        assert len(pinned(canonical, item["inner_sha256"])) == item["inner_size"]
        pinned(Path(str(canonical)+".sha256"), item["sidecar_sha256"])
        pinned(package / "hello.toybox", "b704703a1558a951cf6cee8d2f7cc362d21ab684afc7cf8cb7ae0b52554dda1b")
        pinned(package / "hello.wasm", "a62bd9bea6a738f741876f9ef579574e5d63cdcc82ae638a84e4b494e9e0eba5")
    q = a.scratch.resolve()
    q.mkdir(mode=0o700)
    report_oracle = json.loads(pinned(a.fixture / "expected.json", ORACLE))
    names = list(report_oracle)
    assert names == ["diffusion-17","diffusion-29","diffusion-43","diffusion-61"]
    seed_root = q / "seed"
    seed_root.mkdir()
    source = seed_root / "fixtures"
    source.mkdir()
    write(source / "expected.json", pinned(a.fixture / "expected.json", ORACLE))
    write(source / "diffusion.wasm", pinned(a.fixture / "diffusion.wasm", WASM))
    manifest_pins = {}
    exact_manifest = {
        "diffusion-17": "532de7e1c63b6a03308931ee41f1400a781507f8909861d9faae653abc02b3d8",
        "diffusion-29": "f40abd733501d9c62fdd6530549b04e4f58f62d555852373d12721f92bb964c3",
        "diffusion-43": "543a7bb5942d756d1191fbc635c9450d15e8c75a177747bd7ec3ab433afb2287",
        "diffusion-61": "b23eb61192f5dfdb8a351b1bf48242e575184ce5f4b912c6c65d81825f1cae5b",
    }
    for name in names:
        path = a.fixture / (name + ".toybox")
        data = pinned(path, exact_manifest[name])
        manifest_pins[path.name] = sha(data)
        write(source / path.name, data)
    original = {f.name:(sha(f.read_bytes()),f.stat().st_mtime_ns) for f in source.iterdir()}
    attempts = q / "attempts.jsonl"

    def journal(row):
        with attempts.open("a") as f:
            f.write(json.dumps(row,sort_keys=True)+"\n")
            f.flush()
            os.fsync(f.fileno())

    def invoke(arm, label, home, cwd, *args):
        binary = installed[arm] / "toyboxes"
        journal({"kind":"attempt","arm":arm,"case":label})
        result = subprocess.run([binary,*args,"--json"],cwd=cwd,
            env={"PATH":"","LC_ALL":"C","HOME":str(q),"TOYBOXES_HOME":str(home)},
            stdin=subprocess.DEVNULL,capture_output=True,timeout=35,preexec_fn=cap)
        bounded = result.stdout[:8192]
        row = {"kind":"result","arm":arm,"case":label,"exit":result.returncode,"stdout_sha256":sha(result.stdout),
               "stdout_bytes":len(result.stdout),"stderr_bytes":len(result.stderr)}
        try:
            candidate = json.loads(bounded)
            if type(candidate.get("ok")) is bool:
                row["ok"] = candidate["ok"]
            foods = candidate.get("data")
            if isinstance(foods,list) and len(foods)<=4:
                row["fuel"] = [x["fuel_used"] for x in foods if isinstance(x,dict) and type(x.get("fuel_used")) is int]
            err = candidate.get("error")
            if isinstance(err,dict) and err.get("code") in {"E_FUEL","E_TRAP","E_IO","E_POOL","E_MEMORY","E_CONFIG","E_BUSY"}:
                row["error"] = err["code"]
        except (ValueError,AttributeError):
            pass
        journal(row)
        assert result.returncode==0 and not result.stderr and len(result.stdout)<=8192,row
        message=json.loads(result.stdout)
        assert set(message)=={"ok","data"} and message["ok"] is True
        return message["data"],result.stdout

    seed=seed_root/"pool"
    data,_=invoke("gnu","init",seed,q,"init","--memory","32MiB","--storage","0B","--cpu","4core")
    assert data==CAPACITY
    for name in names:
        data,_=invoke("gnu","create-"+name,seed,q,"create",str(source/(name+".toybox")))
        assert data=={"action":"created","name":name}
    baseline=(seed/"pool.json").read_bytes()
    initial=json.loads(baseline)
    assert initial["capacity"]==CAPACITY and baseline==compact(initial)
    assert {f.name for f in seed.iterdir()}=={"pool.json","pool.lock"}
    assert [row["spec"]["name"] for row in initial["rows"]]==names
    for row in initial["rows"]:
        spec=row["spec"]
        assert row["state"]=="created" and row["fuel_used"]==0 and row["error"] is None
        assert spec["limits"]=={"memory":8<<20,"storage":0,"cpu":1000}
        assert spec["fuel"]==100_000_000 and spec["filesystem"] is False
        assert Path(spec["entry"])==source/"diffusion.wasm" and spec["env"]=={"SEED":spec["name"].split("-")[1]}
    assert original=={f.name:(sha(f.read_bytes()),f.stat().st_mtime_ns) for f in source.iterdir()}
    meta = {"catalog_sha256":sha(baseline),"catalog_bytes":len(baseline),"manifest_sha256":manifest_pins,
            "oracle_sha256":ORACLE,"wasm_sha256":WASM}
    write(seed_root/"seed.json", compact(meta,True))
    result={"prereg_sha256":PREREG,"elf_sha256":seals,"oracle_sha256":ORACLE,"wasm_sha256":WASM,
            "manifest_sha256":manifest_pins,"seed_catalog_sha256":sha(baseline),"seed_catalog_bytes":len(baseline),
            "external_per_child_as_mib":128,"untimed":True,"arms":{}}
    wanted={name:{"name":name,"fuel_used":20_552_179,"logs":report_oracle[name],"error":None} for name in names}
    for arm,package in installed.items():
        absent=q/(arm+"-absent")
        data,wire=invoke(arm,"hello",absent,package,"run","hello.toybox")
        hello=[{"name":"hello","fuel_used":70,"logs":"Hello, ToyBoxes!\n","error":None}]
        assert data==hello and wire==compact({"ok":True,"data":hello},True) and not absent.exists()
        home=q/(arm+"-home");home.mkdir(mode=0o700)
        write(home/"pool.json",baseline)
        write(home/"pool.lock",b"")
        data,raw=invoke(arm,"diffusion",home,q,"start",*names)
        assert len(data)==4 and {x["name"]:x for x in data}==wanted
        assert raw==compact({"ok":True,"data":[wanted[x["name"]] for x in data]},True)
        after={**initial,"rows":[{**row,"state":"succeeded","fuel_used":20_552_179} for row in initial["rows"]]}
        assert (home/"pool.json").read_bytes()==compact(after)
        members={"pool.json","pool.lock"}
        for n,log in report_oracle.items():
            key="box-"+n.encode().hex()
            assert (home/(key+".log")).read_bytes()==log.encode()
            with (home/(key+".lease")).open("rb") as lease:
                fcntl.flock(lease,fcntl.LOCK_EX|fcntl.LOCK_NB)
            members|={key+".log",key+".lease"}
        assert {f.name for f in home.iterdir()}==members
        result["arms"][arm]={"hello_stdout_sha256":sha(wire),"diffusion_stdout_sha256":sha(raw),
                            "hello_fuel":70,"diffusion_fuel_each":20_552_179,"reports":wanted,
                            "hello_home_absent":True,"all_leases_released":True}
        assert (seed/"pool.json").read_bytes()==baseline
        assert original=={f.name:(sha(f.read_bytes()),f.stat().st_mtime_ns) for f in source.iterdir()}
        pinned(package/"toyboxes",seals[arm])
    result.update({"pass":True,"provenance_sha256":provenance_pin})
    write(a.receipt, (json.dumps(result,indent=2,sort_keys=True)+"\n").encode())
    print(sha(a.receipt.read_bytes()))


if __name__ == "__main__":
    main()
