import hashlib,json,os,resource,subprocess,sys,tempfile
from pathlib import Path

def digest(data): return hashlib.sha256(data).hexdigest()
def pinned(path, expected):
    data = path.read_bytes()
    assert digest(data) == expected, "digest mismatch"
    return data
def cap(): resource.setrlimit(resource.RLIMIT_AS,(128*1024**2,)*2)
def run(elf, guest, files, manifest, parent):
    with tempfile.TemporaryDirectory(dir=parent) as d:
        p=Path(d)
        for name,data in files.items():
            (p/name).write_bytes(data)
        before={q.name:(q.read_bytes(),q.stat().st_mtime_ns) for q in p.iterdir()}
        r=subprocess.run([elf,'run',manifest,'--json'],cwd=p,env={'PATH':'','TOYBOXES_PYTHON':str(guest),
            'LC_ALL':'C','HOME':d,'TOYBOXES_HOME':str(p/'absent')},stdin=subprocess.DEVNULL,
            capture_output=True,preexec_fn=cap,timeout=20)
        assert r.returncode==0 and r.stderr==b'', (r.returncode,r.stdout,r.stderr)
        assert {q.name:(q.read_bytes(),q.stat().st_mtime_ns) for q in p.iterdir()}==before
        reply=json.loads(r.stdout)
        assert set(reply)=={'ok','data'} and reply['ok'] is True and len(reply['data'])==1
        result=reply['data'][0]
        assert result['error'] is None and 0 < result['fuel_used'] <= 100_000_000
        return {'log':result['logs'],'fuel_used':result['fuel_used']}

simple_manifest=b'name="exercise"\nentry="exercise.py"\nruntime="python"\nmemory="9MiB"\nstorage="0B"\nfilesystem="none"\nnetwork="deny"\n'
control_source=b'import json\nprint(json.dumps({"ordinary": "quote: \\\" backslash: \\\\ newline: \\n return: \\r tab: \\t backspace: \\b"}))\nprint(repr("a" + chr(12) + "b"))\n'+ 'print(json.dumps({"station": "水瀬"}))\n'.encode()
key_source=b'import json\nkey = "page" + chr(12) + "break"\nrecord = {key: 2}\nwire = json.dumps(record)\nprint(wire)\nprint("MATCH" if json.loads(wire) == record else "DIFFERENT")\n'
def scratch_run(elf, guest, source, parent):
    return run(elf,guest,{'exercise.py':source,'exercise.toybox':simple_manifest},'exercise.toybox',parent)
def main():
    elf,stock,candidate,repo,output,t0 = map(lambda x:Path(x).resolve(),sys.argv[1:7])
    candidate_sha,fixture_sha=sys.argv[7:9]
    assert os.geteuid()!=0 and not output.exists()
    elfsha='fa904723d8013a45dfed47b0e9ac2ebd078f5b150ba12ee5eba0e770caf0f9d5'
    stocksha='f2035cbd670cee38d5d9e85f3606c45ca972acb35233bd6ae90dc67c5a46ff1c'
    pinned(elf,elfsha); pinned(stock,stocksha); pinned(candidate,candidate_sha)
    prior=json.loads(pinned(t0,'c44ba0a7b17678c8be188eaf16e3b6d71c6994a5e5d959249432582a10874b8f'))
    assert prior['elf_sha256']==elfsha and prior['guest_sha256']==stocksha
    assert prior['serializer']['strict_host_error']=='Invalid \\escape'
    fixture=pinned(repo/'research/pocketpy-form-feed/document.py',fixture_sha)
    msha='f5fd2dcf2b85736efea81bfdc80fb8d4486988239aa3c4502d06b8da3cb67116'
    manifest=pinned(repo/'research/pocketpy-form-feed/document.toybox',msha)
    document=run(elf,candidate,{'document.py':fixture,'document.toybox':manifest},'document.toybox',output.parent)
    expected={'text':'水瀬 / Page 1: "はい"'+chr(12)+'森下 / Page 2: C:\\notes'}
    assert document['log']==json.dumps(expected,ensure_ascii=False)+'\n', document
    assert json.loads(document['log'])==expected
    key=scratch_run(elf,candidate,key_source,output.parent)
    assert key['log']==json.dumps({'page\fbreak':2})+'\nMATCH\n', key
    controls=[scratch_run(elf,g,control_source,output.parent) for g in (stock,candidate)]
    assert controls[0]['log']==controls[1]['log'], controls
    assert json.loads(controls[0]['log'].split('\n')[0])=={'ordinary':'quote: " backslash: \\ newline: \n return: \r tab: \t backspace: \b'}
    assert json.loads(controls[0]['log'].split('\n')[2])=={'station':'水瀬'}
    base=repo/'examples/python'
    files={
        'report.toybox':pinned(base/'report.toybox','6709e1d946ed0c1ee87b11cb352e6525889573d60221b7c0826defba76ba61d9'),
        'main.py':pinned(base/'main.py','177b846fb6a638be19fbdc4e85c9b28ccbdc133c3714f7bef627d0e98a706fa5'),
    }
    reports=[run(elf,g,files,'report.toybox',output.parent) for g in (stock,candidate)]
    assert all(r['log']=='Above 34 : [37]\n' for r in reports), reports
    for original,new in (controls,reports):
        assert new['fuel_used']*100<=original['fuel_used']*105,(original,new)
    receipt={'elf_sha256':elfsha,'stock_sha256':stocksha,'candidate_sha256':candidate_sha,
        'fixture_sha256':fixture_sha,'external_per_child_as_mib':128,'source_tree':'6594f341ca61b7750d1f4fe7a2f1b4055a2afa51',
        'stock_document_witness':prior['serializer'],'candidate_document':document,'candidate_key':key,
        'controls_stock_then_candidate':controls,'reports_stock_then_candidate':reports}
    with output.open('x') as f: f.write(json.dumps(receipt,indent=2,ensure_ascii=True)+'\n')
if __name__=='__main__': main()
