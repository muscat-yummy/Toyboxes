#!/usr/bin/env python3
"""One exact native heating-degree-days example-runner observation."""
import argparse
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import selectors
import signal
from statistics import median
import subprocess
import tempfile
from time import monotonic, monotonic_ns


PREREG = "27ba048326dab2f95d14e3dba147a6805a2961c0e3276f24ba7f3cd904e0e22c"
PINS = {
    "mini": "7479a29c853fda747429dace3d2417f7cc97e7a5e9489113606664b856680dea",
    "reference": "fc44334cf520543d48145c20f8b91f5954d1cad5ad1e0781ef79a8813784a57e",
    "module": "64972f4c8bc878a4bbc0943eab015f13fae49e11dfcb060e1ac4503f7ec545d9",
    "helper": "68cc981969b6f733b52f22981d9227718f9ecfe1beea0f4aaa8dd33ca7d0e03e",
}
CASES = {
    "sustained": {"args": [-30,180,100,3660], "runs": 64, "result":174964,
                  "fuel":{"mini":146429,"reference":153745}},
    "short": {"args":[-300,50,50,7], "runs":1, "result":2447,
              "fuel":{"mini":309,"reference":319}},
}
CONFIG = {"mini":("miniwasm","miniwasm_ir_step",200000),
          "reference":("wasmi","wasmi_cost_unit",250000)}
STAGES = {"prepare","instantiate_total","execute_total","iterations_total"}
OUT_CAP = 16384
TIMEOUT = 30
N = 31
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
    start = monotonic_ns()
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
    return state, code, monotonic_ns() - start, tuple(map(bytes, bufs)), seen


def validate(x, case, arm):
    c = CASES[case]
    engine, unit, grant = CONFIG[arm]
    want = {"schema_version":1,"ok":True,"engine":engine,"fuel_unit":unit,"input_bytes":166,
            "parameter_types":["i32"]*4,"arguments":list(map(str,c["args"])),"result_type":"i32",
            "runs":c["runs"],"fuel_budget_per_run":grant,"fuel_used_per_run":c["fuel"][arm],
            "outcome":{"kind":"returned","type":"i32","value":str(c["result"])}}
    need({k:v for k,v in x.items() if k!="timing_ns"} == want, "exact_semantics")
    t=x["timing_ns"]
    need(t.keys()==STAGES and all(type(v) is int and v>=0 for v in t.values())
         and t["execute_total"]>0 and t["instantiate_total"]+t["execute_total"]<=t["iterations_total"],
         "phase_boundaries")
    return t, sha(json.dumps(want,sort_keys=True,separators=(",",":")).encode())


def sample(j, identity, root, home, inputs):
    case,arm=identity["case"],identity["arm"]
    c=CASES[case]
    home.mkdir(mode=0o700)
    journal(j,{"kind":"attempt",**identity})
    argv=[root/"helper",root/arm,root/"module","--runs",str(c["runs"]),"--fuel",
          str(CONFIG[arm][2]),"--",*map(str,c["args"])]
    state,code,wall,(out,err),seen=capture(argv,home)
    hit=re.fullmatch(rb"maxrss_kib=(\d{1,20})\nchild_cpu_us=(\d{1,20})\n",err)
    rss,cpu=(int(hit[1]) or None,int(hit[2]) or None) if hit else (None,None)
    verdict=state if state!="normal" else ("exit_error" if code!=0 else "ok")
    phases=None
    semantic=None
    if verdict=="ok":
        if err and not hit:
            verdict="unexpected_stderr"
        else:
            try:
                phases,semantic=validate(json.loads(out),case,arm)
                need(not any(home.iterdir()) and all(verified(root/n,PINS[n],len(b))==b
                                                     for n,b in inputs.items()), "private_state_or_input")
            except (ValueError,KeyError,TypeError,AttributeError,OSError,RecursionError) as e:
                verdict=str(e) if str(e) in {"exact_semantics","phase_boundaries","private_state_or_input"} else "invalid_result"
    row={"kind":"result",**identity,"status":code,"classification":verdict,"wall_ns":wall,
         "cpu_us":cpu,"rss_kib":rss,"timing_ns":phases,"semantic_sha256":semantic,
         "usage":"valid" if hit and rss and cpu else ("zero" if hit else ("missing" if not err else "invalid")),
         "stdout":{"observed_bytes":seen[0],"captured_bytes":len(out),"sha256":sha(out)},
         "stderr":{"observed_bytes":seen[1],"captured_bytes":len(err),"sha256":sha(err)}}
    journal(j,row)
    need(verdict=="ok","invalid exact child; inspect bounded journal")
    return row


def quantile(v,q):
    i=math.ceil(q*len(v))-1
    return [z if math.isfinite(z) else None for z in [sorted(r[k] for r in v)[i] for k in (0,1)]]


def bounds(x):
    return (0,math.inf) if x is None else (x,x)


def metrics(r):
    return {"wall_ns":r["wall_ns"],"cpu_us":r["cpu_us"],"rss_kib":r["rss_kib"],**r["timing_ns"]}


def paired_ratio(a,b):
    return (0,math.inf) if a is None or b is None or b==0 else (a/b,a/b)


def analyze(rows, sizes, primary):
    need(len(rows)==N,"incomplete series")
    samples={a:[metrics(r[a]) for r in rows] for a in CONFIG}
    keys=tuple(samples["mini"][0])
    arms={a:{k:{n:quantile([bounds(r[k]) for r in batch],q) for n,q in (("p50",.5),("p95",.95))}
             for k in keys} for a,batch in samples.items()}
    pairs={}
    for k in keys:
        a=[r[k] for r in samples["mini"]]
        b=[r[k] for r in samples["reference"]]
        ratios=[paired_ratio(x,y) for x,y in zip(a,b)]
        diff=[(bounds(y)[0]-bounds(x)[1],bounds(y)[1]-bounds(x)[0]) for x,y in zip(a,b)]
        pairs[k]={"median_mini_div_reference":quantile(ratios,.5),
                  "median_reference_minus_mini":quantile(diff,.5),
                  "known_within_2x":sum(z[0]==z[1] and z[1]<=2 for z in ratios)}
    result={"arms":arms,"paired":pairs,
            "unknown":{a:{k:sum(r[k] is None for r in v) for k in ("cpu_us","rss_kib")}
                       for a,v in samples.items()}}
    if primary:
        criteria={}
        for k in ("cpu_us","execute_total"):
            p=pairs[k]
            med=p["median_mini_div_reference"][1]
            upper=arms["mini"][k]["p95"][1]
            lower=arms["reference"][k]["p95"][0]
            criteria[k+"_median"]=med is not None and med<=2
            criteria[k+"_wins"]=p["known_within_2x"]>=24
            criteria[k+"_tail"]=upper is not None and lower>0 and upper<=2.5*lower
        criteria["minimum_signal"]=all(arms[a]["execute_total"]["p50"][0]>=1_000_000 for a in CONFIG)
        footprint=sizes["mini"]*100<=sizes["reference"]*70
        lo=pairs["rss_kib"]["median_reference_minus_mini"][0]
        criteria["footprint"]=footprint or (lo is not None and lo>=1024)
        result.update(pass_screen=all(criteria.values()),checks=criteria)
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in (*PINS,"output-dir"):
        p.add_argument("--"+n,type=Path,required=True)
    a=p.parse_args()
    need(os.geteuid()!=0,"nonroot required")
    verified(Path(__file__).with_name("prereg.md"),PREREG,16384)
    fixed={n:verified(getattr(a,n),h,16<<20) for n,h in PINS.items()}
    sizes={n:len(b) for n,b in fixed.items()}
    need((sizes["mini"],sizes["reference"],sizes["module"])==(669096,1432720,166),"wrong exact sizes")
    dest=a.output_dir.resolve()
    dest.mkdir(mode=0o700)
    rows={c:[] for c in CASES}
    with (dest/"attempts.jsonl").open("x",encoding="utf-8") as j:
        journal(j,{"kind":"setup","driver_sha256":sha(Path(__file__).read_bytes()),
                   "prereg_sha256":PREREG,"pins":PINS,"sizes":sizes,"cases":CASES,"grants":CONFIG,
                   "per_child_as_mib":128})
        with tempfile.TemporaryDirectory(prefix="toy-heating-observe-") as td:
            root=Path(td)
            for n,b in fixed.items():
                with (root/n).open("xb") as f:
                    f.write(b)
                (root/n).chmod(0o600 if n=="module" else 0o700)
            for i in range(N):
                for slot,case in enumerate(tuple(CASES)[::1 if i%2==0 else -1]):
                    order=tuple(CONFIG)[::1 if (i+tuple(CASES).index(case))%2==0 else -1]
                    pair={"pair":i+1,"case_order":slot,"order":order}
                    for arm in order:
                        ident={"pair":i+1,"case":case,"case_order":slot,"arm":arm}
                        pair[arm]=sample(j,ident,root,root/f"{case}-{i}-{arm}",fixed)
                    rows[case].append(pair)
    summary={name:analyze(r,sizes,name=="sustained") for name,r in rows.items()}
    with (dest/"summary.json").open("x",encoding="utf-8") as f:
        journal(f,{"cases":summary,"pairs":rows,"research_only":True})
    print(json.dumps(summary["sustained"]["checks"],sort_keys=True))


if __name__=="__main__":
    main()
