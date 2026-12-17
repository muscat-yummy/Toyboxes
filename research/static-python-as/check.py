#!/usr/bin/env python3
"""Three or fewer exact functional checks; no timings or RSS."""
import argparse
import hashlib
import json
import os
import platform
from pathlib import Path
import resource
import selectors
import signal
import subprocess
import tempfile
from time import monotonic

PREREG = "d1654bd07dd19692444d4082e7396912cf9f65c5b5429ecf3f20289bab6cff65"
ELF = "8d501898f5fb3ce6b707c66a6d424d78b88f2db707e127d53623a152aebc63d7"
GUEST = "f2035cbd670cee38d5d9e85f3606c45ca972acb35233bd6ae90dc67c5a46ff1c"
FILES = {"report.toybox": "6709e1d946ed0c1ee87b11cb352e6525889573d60221b7c0826defba76ba61d9",
         "main.py": "177b846fb6a638be19fbdc4e85c9b28ccbdc133c3714f7bef627d0e98a706fa5"}
CODES = {"E_FUEL", "E_QUOTA", "E_IO", "E_TRAP", "E_ENGINE", "E_SIZE", "E_DENIED",
         "E_CONFIG", "E_MEMORY", "E_ENTRY", "E_ALLOC", "E_PYTHON", "E_RUNTIME",
         "E_MODULE", "E_QUANTUM", "E_STATE", "E_PYTHON_RUNTIME", "E_IMPORT", "E_SOURCE", "E_INSTANTIATE"}
OUT_CAP = 8192
TIMEOUT = 30


def sha(data):
    return hashlib.sha256(data).hexdigest()


def pin(path, digest):
    data = path.read_bytes()
    assert sha(data) == digest, path.name
    return data


def write(path, data):
    with path.open("xb") as stream:
        stream.write(data)


def journal(path, obj):
    with path.open("a", encoding="ascii") as f:
        f.write(json.dumps(obj,sort_keys=True,ensure_ascii=True)+"\n")
        f.flush()
        os.fsync(f.fileno())


def capture(argv, cwd, env, cap_mib):
    data = [bytearray(), bytearray()]
    seen = [0, 0]
    state = "normal"
    code = None
    def limit():
        size = cap_mib << 20
        resource.setrlimit(resource.RLIMIT_AS,(size,size))
        if resource.getrlimit(resource.RLIMIT_AS) != (size, size):
            raise RuntimeError("address-space limit could not be verified")
    try:
        proc = subprocess.Popen(argv,cwd=cwd,env=env,stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,stderr=subprocess.PIPE,start_new_session=True,preexec_fn=limit)
    except (OSError, subprocess.SubprocessError):
        return "launch_error",None,(b"",b""),seen
    deadline = monotonic() + TIMEOUT
    try:
        with selectors.DefaultSelector() as s:
            for i, f in enumerate((proc.stdout,proc.stderr)):
                s.register(f,selectors.EVENT_READ,i)
            while s.get_map() and state=="normal":
                events=s.select(max(0,deadline-monotonic()))
                if not events or monotonic()>=deadline:
                    state="timeout";break
                for key,_ in events:
                    i=key.data
                    chunk=os.read(key.fd,4096)
                    if not chunk:
                        s.unregister(key.fileobj);continue
                    seen[i]+=len(chunk)
                    data[i].extend(chunk[:max(0,OUT_CAP-len(data[i]))])
                    if seen[i]>OUT_CAP:
                        state="output_cap";break
        if state=="normal":
            try:
                code=proc.wait(timeout=max(0,deadline-monotonic()))
            except subprocess.TimeoutExpired:
                state="timeout"
    except OSError:
        state="capture_error"
    except KeyboardInterrupt:
        state="interrupted"
    finally:
        if code is None:
            try:
                os.killpg(proc.pid,signal.SIGKILL)
            except ProcessLookupError:
                pass
            code=proc.wait()
        proc.stdout.close();proc.stderr.close()
    return state,code,tuple(map(bytes,data)),seen


def disposition(stdout):
    d={}
    try:
        value=json.loads(stdout)
    except (ValueError,RecursionError,UnicodeError):
        return d
    if not isinstance(value,dict):return d
    if type(value.get("ok")) is bool:d["ok"]=value["ok"]
    err=value.get("error")
    if isinstance(err,dict) and isinstance(err.get("code"),str) and err["code"] in CODES:
        d["error"]=err["code"]
    rows=value.get("data")
    if isinstance(rows,list):
        d["report_count"]=len(rows)
        d["report_has_success"]=any(isinstance(r,dict) and "error" in r and r["error"] is None for r in rows)
        if len(rows)==1 and isinstance(rows[0],dict):
            row=rows[0]
            n=row.get("fuel_used")
            if type(n) is int and 0<=n<=100_000_000:d["fuel_used"]=n
            log=row.get("logs")
            if isinstance(log,str):
                try:
                    b=log.encode()
                except UnicodeError:
                    pass
                else:
                    d["log_bytes"]=len(b)
                    d["log_sha256"]=sha(b)
    return d


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for key in ("binary","pack","provenance","receipt"):
        p.add_argument("--"+key,type=Path,required=True)
    p.add_argument("--provenance-sha256",required=True)
    a=p.parse_args()
    assert os.geteuid()!=0 and platform.system()=="Linux" and platform.machine()=="x86_64"
    assert not a.receipt.exists()
    pin(Path(__file__).with_name("prereg.md"),PREREG)
    provenance=a.provenance.resolve(strict=True)
    assert a.provenance_sha256=="2c53e17c20f7446bd284744eaaf8397f0f0476f5ccd7d7e8f1adc9c04a728eda"
    pin(provenance,a.provenance_sha256)
    elf=a.binary.resolve(strict=True)
    pack=a.pack.resolve(strict=True)
    guest=pack/"pocketpy.wasm"
    assert len(pin(elf,ELF))==2_052_352 and len(pin(guest,GUEST))==370_569
    originals={n:pin(pack/"examples"/n,sha256) for n,sha256 in FILES.items()}
    want={"ok":True,"data":[{"name":"report","fuel_used":15_560_953,"logs":"Above 34 : [37]\n","error":None}]}
    canonical=(json.dumps(want,separators=(",",":"))+"\n").encode("ascii")
    info={"kind":"study","elf_sha256":ELF,"guest_sha256":GUEST,"file_sha256":FILES,
          "provenance_sha256":a.provenance_sha256,"prereg_sha256":PREREG,"timeout_s":TIMEOUT,
          "stream_capture_cap_bytes_each":OUT_CAP,"planned_as_mib":[128,64,32]}
    write(a.receipt,b"")
    journal(a.receipt,info)
    for limit in (128,64,32):
        with tempfile.TemporaryDirectory(prefix="static-python-as-",dir=a.receipt.resolve().parent) as tmp:
            cwd=Path(tmp)
            for n,data in originals.items():write(cwd/n,data)
            before={n:(cwd/n).stat().st_mtime_ns for n in FILES}
            absent=cwd/"absent-home"
            journal(a.receipt,{"kind":"attempt","hard_as_mib":limit,"soft_as_mib":limit})
            state,code,(stdout,stderr),seen=capture([elf,"run","report.toybox","--json"],cwd,
                {"PATH":"","LC_ALL":"C","HOME":tmp,"TOYBOXES_HOME":str(absent),"TOYBOXES_PYTHON":str(guest)},limit)
            verified = True
            try:
                unchanged={x.name for x in cwd.iterdir()}==set(FILES) and all(
                    (cwd/n).is_file() and not (cwd/n).is_symlink() and (cwd/n).stat().st_size==len(originals[n])
                    and (cwd/n).stat().st_mtime_ns==before[n] and (cwd/n).read_bytes()==originals[n] for n in FILES)
                home_absent=not os.path.lexists(absent)
                report_absent=not os.path.lexists(cwd/"report.json")
            except OSError:
                verified=unchanged=home_absent=report_absent=False
            typed=disposition(stdout) if state=="normal" else {}
            exact=state=="normal" and code==0 and not stderr and stdout==canonical and unchanged and home_absent and report_absent
            journal(a.receipt,{"kind":"result","as_mib":limit,"status":state,
               "exit":code if code is None or code>=0 else None,"signal":-code if code is not None and code<0 else None,
               "stdout_bytes_observed":seen[0],"stderr_bytes_observed":seen[1],
               "stdout_captured_sha256":sha(stdout),"stderr_captured_sha256":sha(stderr),
               "owned_tree_verified":verified,"owned_tree_unchanged":unchanged,"home_absent":home_absent,
               "host_report_absent":report_absent,"preexec_limit_readback_ok":state!="launch_error",
               "exact_success":exact,**typed})
            if not exact:
                print(sha(a.receipt.read_bytes()))
                return 1
    print(sha(a.receipt.read_bytes()))
    return 0


if __name__=="__main__":
    raise SystemExit(main())
