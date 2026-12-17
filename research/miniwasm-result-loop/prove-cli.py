#!/usr/bin/env python3
"""Exact bounded result-loop CLI proof; no timing measurements."""
import argparse
from hashlib import sha256
import json
import os
import re
from pathlib import Path
import selectors
import signal
import subprocess
import tempfile
from time import monotonic


PREREG = "164a4584b4dca97ae5fcb3e3628ea90aadbc453fc3916f7a68b17a971a28891c"
HELPER = "68cc981969b6f733b52f22981d9227718f9ecfe1beea0f4aaa8dd33ca7d0e03e"
OUT_CAP = 4096
TIMEOUT = 10
MAX_FUEL = 1_000_000
WASM = "64972f4c8bc878a4bbc0943eab015f13fae49e11dfcb060e1ac4503f7ec545d9"
CASES = {
    'annual': ([-30, 180, 100, 365], 17370, 14629),
    'max_days': ([-30, 180, 100, 3660], 174964, 146429),
    'constant': ([20, 0, 150, 365], 47450, 14629),
    'warm': ([150, 200, 100, 365], 0, 14629),
    'zero': ([-30, 180, 100, 0], 0, 26),
    'week': ([-300, 50, 50, 7], 2447, 309),
    'too_many_days': ([-30, 180, 100, 3661], None, 21),
    'negative_amplitude': ([-30, -1, 100, 365], None, 21),
}

def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def sha(b):
    return sha256(b).hexdigest()


def verified(path, digest, cap):
    need(path.is_file() and not path.is_symlink(), "input not regular")
    with path.open("rb") as f:
        b = f.read(cap + 1)
    need(0 < len(b) <= cap and sha(b) == digest, "input pin differs")
    return b


def journal(stream, data):
    stream.write(json.dumps(data, sort_keys=True, allow_nan=False) + "\n")
    stream.flush()
    os.fsync(stream.fileno())


def capture(argv, cwd):
    bufs = [bytearray(), bytearray()]
    seen = [0, 0]
    state = "normal"
    code = None
    try:
        proc = subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, start_new_session=True,
                                env={"PATH": "", "HOME": str(cwd), "LC_ALL": "C.UTF-8"})
    except OSError:
        state = "launch_error"
    else:
        deadline = monotonic() + TIMEOUT
        try:
            with selectors.DefaultSelector() as selector:
                for i, f in enumerate((proc.stdout, proc.stderr)):
                    selector.register(f, selectors.EVENT_READ, i)
                while selector.get_map() and state == "normal":
                    events = selector.select(max(0, deadline - monotonic()))
                    if not events or monotonic() >= deadline:
                        state = "timeout"
                        break
                    for key, _ in events:
                        i = key.data
                        b = os.read(key.fd, 4096)
                        if not b:
                            selector.unregister(key.fileobj)
                            continue
                        seen[i] += len(b)
                        bufs[i].extend(b[:max(0, OUT_CAP - len(bufs[i]))])
                        if seen[i] > OUT_CAP:
                            state = "output_cap"
                            break
            if state == "normal":
                try:
                    code = proc.wait(timeout=max(0, deadline - monotonic()))
                except subprocess.TimeoutExpired:
                    state = "timeout"
        except OSError:
            state = "capture_error"
        except KeyboardInterrupt:
            state = "interrupted"
        finally:
            if code is None:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                code = proc.wait()
            proc.stdout.close()
            proc.stderr.close()
    return state, code, tuple(map(bytes, bufs)), seen


def proof(f, tmp, files, arm, case, grant, expectation, argv):
    engine, unit = ("wasmi", "wasmi_cost_unit") if arm == "reference" else ("miniwasm", "miniwasm_ir_step")
    identity = {"engine": engine, "arm": arm, "case": case, "arguments": argv,
                "grant": grant, "fuel_unit": unit, "runs": 1}
    journal(f, {"kind":"attempt", **identity})
    command = [tmp/"helper", tmp/arm, tmp/"fixture.wasm", "--fuel", str(grant), "--runs", "1",
               "--", *map(str,argv)]
    capture_state, code, (out,err), counts = capture(command, tmp)
    verdict = capture_state if capture_state != "normal" else "ok"
    used = None
    result = None
    if verdict == "ok":
        if not re.fullmatch(rb"maxrss_kib=\d{1,20}\nchild_cpu_us=\d{1,20}\n", err):
            verdict = "unexpected_stderr"
        else:
            try:
                row = json.loads(out)
                if arm == "baseline":
                    want = {"schema_version":1, "ok":False, "engine":"miniwasm",
                            "error":{"stage":"prepare","code":"miniwasm_unsupported"}}
                    need(code == 1 and row == want, "baseline_prepare")
                    result = row["error"]
                else:
                    need(code == 0 and row.get("ok") is True and row.get("schema_version") == 1
                         and row.get("engine") == engine and row.get("fuel_unit") == unit
                         and row.get("input_bytes") == len(files["fixture.wasm"])
                         and row.get("parameter_types") == ["i32"]*4 and row.get("result_type") == "i32"
                         and row.get("arguments") == list(map(str,argv)) and row.get("runs") == 1
                         and row.get("fuel_budget_per_run") == grant, "report_identity")
                    used, result = row["fuel_used_per_run"], row["outcome"]
                    need(type(used) is int and 0 <= used <= grant and result == expectation["outcome"],
                         "terminal_or_budget")
                    if expectation.get("fuel_used") is not None:
                        need(used == expectation["fuel_used"], "exact_mini_units")
                need({p.name for p in tmp.iterdir()} == files.keys()
                     and all(verified(tmp/n,sha(b),len(b)) == b for n,b in files.items()), "private_state")
            except (ValueError, KeyError, TypeError, OSError, AttributeError, RecursionError) as e:
                verdict = str(e) if str(e) in {"baseline_prepare","report_identity","terminal_or_budget",
                                               "exact_mini_units","private_state"} else "invalid_report_or_input"
    record = {"kind":"result", **identity, "status":code, "classification":verdict,
              "fuel_used":used, "outcome":result,
              "stdout":{"observed_bytes":counts[0], "captured_bytes":len(out),"sha256":sha(out)},
              "stderr":{"observed_bytes":counts[1], "captured_bytes":len(err),"sha256":sha(err)}}
    journal(f,record)
    need(verdict == "ok","invalid exact CLI result; see bounded durable receipt")
    return record


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("baseline","candidate","reference","helper","module","output-dir"):
        p.add_argument("--"+name,type=Path,required=True)
    for name in ("baseline","candidate","reference"):
        p.add_argument("--"+name+"-sha256",required=True)
    a=p.parse_args()
    need(os.geteuid()!=0,"proof requires nonroot")
    verified(Path(__file__).with_name("prereg.md"),PREREG,16384)
    need(WASM is not None and len(CASES)==8,"fixture/oracle not sealed")
    pins={n:getattr(a,n+"_sha256") for n in ("baseline","candidate","reference")}
    pins["helper"]=HELPER
    files={n:verified(getattr(a,n),h,16<<20) for n,h in pins.items()}
    files["fixture.wasm"]=verified(a.module,WASM,16384)
    dest=a.output_dir.resolve()
    dest.mkdir(mode=0o700)
    rows=[]
    annual={}
    with (dest/"attempts.jsonl").open("x",encoding="utf-8") as f:
        journal(f,{"kind":"setup", "prereg_sha256":PREREG,"driver_sha256":sha(Path(__file__).read_bytes()),
                   "pins":pins,"wasm_sha256":WASM,"per_child_as_mib":128})
        with tempfile.TemporaryDirectory(prefix="toy-mini-loop-proof-") as td:
            tmp=Path(td)
            for n,b in files.items():
                with (tmp/n).open("xb") as g:
                    g.write(b)
                (tmp/n).chmod(0o600 if n=="fixture.wasm" else 0o700)
            rows.append(proof(f,tmp,files,"baseline","annual",MAX_FUEL,{},CASES["annual"][0]))
            for case,(argv,n,units) in CASES.items():
                expected={"kind":"trap","reason":"unreachable"} if n is None else {
                          "kind":"returned","type":"i32","value":str(n)}
                for arm in ("candidate","reference"):
                    row=proof(f,tmp,files,arm,case,MAX_FUEL,{"outcome":expected,
                              "fuel_used":units if arm=="candidate" else None},argv)
                    rows.append(row)
                    if case=="annual":
                        annual[arm]=row["fuel_used"]
            for arm,total in annual.items():
                need(total>1,"invalid annual fuel witness")
                outcome={"kind":"fuel_exhausted"}
                rows.append(proof(f,tmp,files,arm,"annual_short",total-1,{"outcome":outcome,
                                  "fuel_used":total-1 if arm=="candidate" else None},CASES["annual"][0]))
    with (dest/"proof.json").open("x",encoding="utf-8") as f:
        journal(f,{"prereg_sha256":PREREG,"pins":pins,"wasm_sha256":WASM,
                   "per_child_as_mib":128,"all_verified":True,"results":rows})


if __name__=="__main__":
    main()
