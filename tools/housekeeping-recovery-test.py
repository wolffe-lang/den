"""Explicit interruption seams, foreign temporaries and independent closure client."""
import argparse,base64,hashlib,json,os,pathlib,re,shutil,subprocess,time
R=pathlib.Path(__file__).resolve().parent.parent
G=str(next((R/'target/oracle').glob('*/root/opt/git/bin/git')))
assert hashlib.sha256(pathlib.Path(G).read_bytes()).hexdigest()=='c4848492938c4ebfffbefe1fbbaa68b9af90c86d1f6a20e76816c5ff37fcfa60'
os.environ['GIT_EXEC_PATH']=str(pathlib.Path(G).parent.parent/'libexec/git-core')
# git-config(1): gc.auto=0 disables every auto-gc heuristic; gc.autoDetach
# controls background return. git-maintenance(1): maintenance.auto=false stops
# porcelain-triggered maintenance; autoDetach=false also keeps any auto work joined.
# Fresh owned repositories and joined commands mean no pre-existing writer exists.
# These are command-scoped controls, never persistent config or snapshot exclusions.
GIT_SETUP=['-c','gc.auto=0','-c','maintenance.auto=false','-c','gc.autoDetach=false','-c','maintenance.autoDetach=false']
a=argparse.ArgumentParser();a.add_argument('--tier',default='native');a.add_argument('--run',default='final');a.add_argument('--proof-only',action='store_true');args=a.parse_args()
C=R/'target'/args.tier/'housekeeping-client';W=C.with_name('pack-write-client');P=C.with_name('pack-client')
root=R/'target'/('recovery-'+args.tier+'-'+args.run);root.mkdir();rows=[];refusals=[];contents={};states={}
def snap(p):
 out={}
 for f in sorted(p.rglob('*')):
  data=os.fsencode(os.readlink(f)) if f.is_symlink() else f.read_bytes() if f.is_file() else b''
  key=hashlib.sha256(data).hexdigest();contents[key]=base64.b64encode(data).decode();out[str(f.relative_to(p))]=[f.lstat().st_mode,key]
 key=hashlib.sha256(json.dumps(out,sort_keys=True).encode()).hexdigest();states[key]=out;return key
def call(p,tool,*cmd,data=None,ok=True,setup=True,defaults=(),trace=None):
 argv=[str(tool),*defaults,*(GIT_SETUP if str(tool)==G and setup else []),*map(str,cmd)]
 env=dict(os.environ)
 if trace is not None:env['GIT_TRACE2_EVENT']=str(trace.resolve())
 before=snap(p);q=subprocess.run(argv,cwd=p,input=data,capture_output=True,env=env)
 row=dict(args=argv,before=before,after=snap(p),stdout=q.stdout.hex(),stderr=q.stderr.hex(),status=q.returncode,
          environment={k:v for k,v in env.items() if k.startswith(('GIT_','DEN_')) or k in ('HOME','TMPDIR','PATH','TZ','LC_ALL')});rows.append(row)
 if ok:assert q.returncode==0,row
 return q
def auto_work_proof():
 # git-maintenance(1): maintenance.auto=false prevents commands from invoking
 # maintenance run --auto; it does not stop explicitly started foreign writers.
 # Force the trigger on, with foreground completion, in a separate counterfactual
 # repository. Trace2 proves that setup controls remove the automatic child,
 # rather than hiding its transient lock from the complete snapshot.
 defaults=['-c','gc.auto=1','-c','maintenance.auto=true','-c','gc.autoDetach=false','-c','maintenance.autoDetach=false']
 observations=[]
 for name,controlled in (('counterfactual',False),('controlled',True)):
  p=root/('auto-'+name);p.mkdir();call(p,G,'init','-q','-b','main','--template=')
  trace=root/('auto-'+name+'.trace.jsonl')
  call(p,G,'commit','--allow-empty','-qm','maintenance proof',setup=controlled,defaults=defaults,trace=trace)
  events=[json.loads(line) for line in trace.read_text().splitlines()]
  children=[event for event in events if event.get('event')=='child_start' and 'maintenance' in event.get('argv',[]) and '--auto' in event.get('argv',[])]
  observations.append(dict(name=name,automatic_children=children,trace=str(trace)))
 (root/'auto-work-proof.json').write_text(json.dumps(observations,indent=2)+'\n')
 if not observations[0]['automatic_children']:
  print('FAIL vc14-auto-work-counterfactual',flush=True);return False
 print('PASS vc14-auto-work-counterfactual automatic helper observed; foreground joined',flush=True)
 if observations[1]['automatic_children']:
  print('FAIL vc14-setup-no-automatic-maintenance',flush=True);return False
 print('PASS vc14-setup-no-automatic-maintenance no helper started; every snapshot path retained',flush=True)
 return True
# The replacement pack altered between two removals, as another process acting on
# the repository would alter it, must stop retirement by name before the next
# removal: the remaining old pack and the retirement record stay, and once the
# replacement is restored a repeated repack recovers every object.
GUARD_REFUSALS={'in-place':'repack retirement replacement changed','removed':'repack retirement replacement changed'}
def rewrite_in_place(case,target):
 # One middle byte flipped through the same inode, size, mode and mtime: only
 # the bytes and ctime differ, and the fixture proves ctime moved.
 st=target.stat();data=target.read_bytes();mid=len(data)//2
 target.chmod(st.st_mode|0o200)
 with open(target,'r+b') as f:f.seek(mid);f.write(bytes([data[mid]^0xff]))
 target.chmod(st.st_mode&0o7777);os.utime(target,ns=(st.st_atime_ns,st.st_mtime_ns))
 now=target.stat()
 assert (now.st_ino,now.st_size,now.st_mode,now.st_mtime_ns)==(st.st_ino,st.st_size,st.st_mode,st.st_mtime_ns),(case,'not an in-place write')
 assert now.st_ctime_ns!=st.st_ctime_ns,(case,'fixture: ctime unchanged by the write')
def guard_case(fixture,case,ids,expected):
 p=root/('guard-'+case);shutil.copytree(fixture,p);packdir=p/'.git/objects/pack'
 journal=p/'.git/objects/info/den-repack-retire'
 old=sorted(x.name for x in packdir.glob('*.pack'))
 argv=[str(C),str(p/'.git'),'repack','hold-after-pack-removal']
 held=subprocess.Popen(argv,cwd=p,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
 try:guard_held(p,case,ids,expected,packdir,journal,old,argv,held)
 finally:
  if held.poll() is None:held.kill();held.wait()
def guard_held(p,case,ids,expected,packdir,journal,old,argv,held):
 deadline=time.monotonic()+120
 while sum((packdir/x).exists() for x in old)==len(old):
  assert held.poll() is None,(case,'the repack ended before its first removal',held.returncode)
  assert time.monotonic()<deadline,(case,'no old pack removed within 120 s')
  time.sleep(0.01)
 gone=[x for x in old if not (packdir/x).exists()];kept=[x for x in old if (packdir/x).exists()]
 assert len(gone)==1 and len(kept)==len(old)-1>=1 and journal.exists(),(case,gone,kept)
 new=[x for x in packdir.glob('*.pack') if x.name not in old];assert len(new)==1,(case,new)
 target=new[0];saved=root/('guard-'+case+'.saved');shutil.copy2(target,saved)
 # A coarse ctime clock must tick past the replacement's own install first.
 time.sleep(0.05)
 if case=='in-place':rewrite_in_place(case,target)
 else:target.unlink()
 out,err=held.communicate(b'',timeout=120)
 rows.append(dict(args=argv,case=case,stdout=out.hex(),stderr=err.hex(),status=held.returncode))
 refusal=GUARD_REFUSALS[case]
 assert held.returncode==1 and refusal.encode() in err,(case,'retirement did not stop by name',held.returncode,err[-400:])
 assert all((packdir/x).exists() and (packdir/x).with_suffix('.idx').exists() for x in kept),(case,'a remaining old pack was removed')
 assert journal.exists(),(case,'the retirement record was removed')
 if target.exists():target.unlink()
 shutil.copy2(saved,target)
 call(p,C,p/'.git','repack','');assert not journal.exists()
 assert not any((packdir/x).exists() for x in old),(case,'an old pack outlived recovery')
 assert call(p,G,'cat-file','--batch',data=ids).stdout==expected
 call(p,G,'fsck','--full')
 print('RECOVERY replacement',case,'between removals: stopped by name ('+refusal+'),',len(kept),'old pack kept; restored, recovered',flush=True)
# After the last removal no old pack is left to keep, and retirement checks
# nothing more; the same repack still names a replacement changed then, because
# prune-packed reads every remaining pack back whole before it returns. The
# unaltered control holds the same way and must succeed, so the row can tell.
def after_last(fixture,ids,expected):
 for variant in ('control','in-place'):
  p=root/('after-last-'+variant);shutil.copytree(fixture,p);packdir=p/'.git/objects/pack'
  journal=p/'.git/objects/info/den-repack-retire'
  old=sorted(x.name for x in packdir.glob('*.pack'))
  argv=[str(C),str(p/'.git'),'repack','hold-after-pack-removal']
  held=subprocess.Popen(argv,cwd=p,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
  try:
   deadline=time.monotonic()+120
   for removed in (1,len(old)):
    while sum(not (packdir/x).exists() for x in old)<removed:
     assert held.poll() is None,(variant,'the repack ended before removal',removed,held.returncode)
     assert time.monotonic()<deadline,(variant,'old pack removal',removed,'not within 120 s')
     time.sleep(0.01)
    # Each hold reads one byte: the first is released unaltered.
    if removed<len(old):held.stdin.write(b'x');held.stdin.flush()
   assert len(old)>=2 and journal.exists(),(variant,old)
   new=[x for x in packdir.glob('*.pack') if x.name not in old];assert len(new)==1,(variant,new)
   target=new[0];saved=root/('after-last-'+variant+'.saved');shutil.copy2(target,saved)
   time.sleep(0.05)
   if variant=='in-place':rewrite_in_place(variant,target)
   out,err=held.communicate(b'',timeout=120)
  finally:
   if held.poll() is None:held.kill();held.wait()
  rows.append(dict(args=argv,case='after-last-'+variant,stdout=out.hex(),stderr=err.hex(),status=held.returncode))
  if variant=='control':
   assert (held.returncode,err)==(0,b'') and not journal.exists(),(variant,held.returncode,err[-400:])
   continue
  assert held.returncode==1 and b'pack checksum' in err,(variant,'the change after the last removal was not named',held.returncode,err[-400:])
  if target.exists():target.unlink()
  shutil.copy2(saved,target)
  call(p,C,p/'.git','repack','');assert not journal.exists()
  assert call(p,G,'cat-file','--batch',data=ids).stdout==expected
  call(p,G,'fsck','--full')
 print('PASS retire-replacement-final a change after the last removal is named by the same repack (pack checksum); the unaltered control succeeds',flush=True)
# Reuse on the last source pack: the pack's stamp (lstat of the pack and its index, ctime included) is taken before the
# start's inspection and compared before the copy. At the reuse seam, held after counting and before the new pack is
# built, the pack is changed two ways: one byte rewritten in place (mtime restored), and a byte-identical copy
# renamed over it. Each must refuse by name with no new pack, no record and the old pack kept; restored, the
# repack then succeeds.
REUSE_REFUSAL='pack reuse source changed'
def reuse_source_changed(fixture,ids,expected,multi=False):
 label='reuse-multi-source-changed' if multi else 'reuse-source-changed'
 for case in ('in-place','renamed'):
  p=root/(label+'-'+case);shutil.copytree(fixture,p);packdir=p/'.git/objects/pack'
  journal=p/'.git/objects/info/den-repack-retire'
  old=sorted(packdir.iterdir());assert len(list(packdir.glob('*.pack')))==1+int(multi),(case,'source packs',old)
  target=sorted(packdir.glob('*.pack'))[-1];saved=root/(label+'-'+case+'.saved');shutil.copy2(target,saved)
  argv=[str(C),str(p/'.git'),'repack','hold-before-reuse']
  held=subprocess.Popen(argv,cwd=p,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
  try:
   line=held.stderr.readline()
   assert line==b'hold-before-reuse\n',(case,'the repack did not reach the reuse seam',line,held.poll())
   time.sleep(0.05)
   if case=='in-place':rewrite_in_place(case,target)
   else:
    twin=packdir/'twin.tmp';shutil.copy2(target,twin);os.replace(twin,target)
   out,err=held.communicate(b'',timeout=120)
  finally:
   if held.poll() is None:held.kill();held.wait()
  rows.append(dict(args=argv,case=label+'-'+case,stdout=out.hex(),stderr=err.hex(),status=held.returncode))
  assert held.returncode==1 and REUSE_REFUSAL.encode() in err,(case,'the change was not refused by name',held.returncode,err[-400:])
  assert sorted(packdir.iterdir())==old,(case,'the pack directory changed',sorted(packdir.iterdir()))
  assert not journal.exists(),(case,'a retirement record was written')
  target.unlink();shutil.copy2(saved,target)
  call(p,C,p/'.git','repack','')
  assert call(p,G,'cat-file','--batch',data=ids).stdout==expected
  call(p,G,'fsck','--full')
 print('PASS '+label+' in-place and renamed: refused by name ('+REUSE_REFUSAL+'), nothing published; restored, repacked',flush=True)
# The no-op: one pack, every object selected, nothing loose: the new pack is the old one. A repack stopped at each
# seam after install leaves exactly that pack and its index, unchanged and readable, with nothing beside them; only
# the retirement record may remain, and the next repack consumes it without removing the pack.
def reuse_noop_interrupted(fixture,ids,expected):
 packdir0=fixture/'.git/objects/pack'
 files={x.name:x.read_bytes() for x in packdir0.iterdir()}
 assert len([x for x in files if x.endswith('.pack')])==1 and not any(len(d.name)==2 for d in (fixture/'.git/objects').iterdir() if any(d.iterdir())),('fixture: one pack, nothing loose',sorted(files))
 for phase in ('after-publication','before-removal','after-retirement-record'):
  p=root/('reuse-noop-'+phase);shutil.copytree(fixture,p);packdir=p/'.git/objects/pack'
  journal=p/'.git/objects/info/den-repack-retire'
  q=call(p,C,p/'.git','repack',phase,ok=False);assert q.returncode==1,(phase,q.returncode)
  now={x.name:x.read_bytes() for x in packdir.iterdir()}
  assert now==files,(phase,'the pack directory is not exactly the one pack and its index, unchanged',sorted(now))
  assert journal.exists()==(phase=='after-retirement-record'),(phase,'retirement record',journal.exists())
  idx=next(packdir.glob('*.idx'));call(p,G,'verify-pack','-v',idx);call(p,G,'fsck','--full')
  assert call(p,G,'cat-file','--batch',data=ids).stdout==expected
  call(p,C,p/'.git','repack','');assert not journal.exists()
  assert {x.name:x.read_bytes() for x in packdir.iterdir()}==files,(phase,'the next repack changed the pack')
  before=snap(p);call(p,C,p/'.git','repack','');assert snap(p)==before,(phase,'a repeated repack changed the repository')
 print('PASS reuse-noop-interrupted after-publication before-removal after-retirement-record: the one pack kept unchanged',flush=True)
# The hold seam is the housekeeping client's alone. In den's source every failure
# argument of the repack entry points is "" or a forwarded fail parameter, and
# only housekeeping.lu names the seam; the CLI repack, with a stdin that stays
# open and silent, retires its packs and exits without waiting on it.
SEAM_CALL=re.compile(r'\b(repack|repack_observed|retire_packs|recover_repack)\((.*)\)')
SEAM_POSITION={'repack':3,'repack_observed':3,'retire_packs':3,'recover_repack':1}
def seam_unreachable(fixture):
 # Both halves run, so a break shows in each: the CLI run first, then the source.
 problems=[]
 p=root/'seam-unreachable';shutil.copytree(fixture,p);packdir=p/'.git/objects/pack'
 argv=[str(C.with_name('den')),'repack','-a','-d','-n','-q']
 cli=subprocess.Popen(argv,cwd=p,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
 status,out,err=None,b'',b''
 try:
  try:status=cli.wait(timeout=60)
  except subprocess.TimeoutExpired:problems.append('the CLI repack waited 60 s on its open stdin')
 finally:
  if cli.poll() is None:cli.kill();cli.wait()
  out,err=cli.stdout.read(),cli.stderr.read()
  for s in (cli.stdin,cli.stdout,cli.stderr):s.close()
 rows.append(dict(args=argv,case='seam-unreachable',stdout=out.hex(),stderr=err.hex(),status=status))
 if not problems and (status,out,err)!=(0,b'',b''):problems.append(('the CLI repack',status,out,err[-400:]))
 if not problems and (len(list(packdir.glob('*.pack')))!=1 or (p/'.git/objects/info/den-repack-retire').exists()):
  problems.append('the CLI repack did not retire')
 calls=[]
 for f in sorted((R/'src').rglob('*.lu')):
  text=f.read_text()
  for seam in ('hold-after-pack-removal','hold-before-reuse','hold-after-retirement','reuse-census'):
   if seam in text and (f!=R/'src/packcmd/housekeeping.lu' or text.count(seam)!=1):
    problems.append((str(f.relative_to(R)),'names the seam '+seam,text.count(seam)))
  for line in text.splitlines():
   m=SEAM_CALL.search(line)
   if not m or re.search(r'\bfn\s',line):continue
   arguments=[x.strip() for x in m.group(2).split(',')]
   calls.append((str(f.relative_to(R)),m.group(1),arguments[SEAM_POSITION[m.group(1)]]))
 hk=(R/'src/packcmd/housekeeping.lu').read_text()
 for seam in ('hold-after-pack-removal','hold-before-reuse','hold-after-retirement','reuse-census'):
  if hk.count(seam)!=1:problems.append(('housekeeping.lu names the seam '+seam,hk.count(seam)))
 if not calls or not all(x[2] in ('""','fail') for x in calls):problems.append(('a failure argument that is not "" or forwarded',calls))
 if ('src/packcmd/housekeeping.lu','repack_observed','""') not in calls:problems.append(('the CLI repack passes no seam',calls))
 assert not problems,problems
 print('PASS seam-unreachable the CLI retired with stdin open;',len(calls),'repack calls pass "" or forward fail',flush=True)
# The pack session repack opens for counting holds each pack's index descriptor until it is released (a caller that
# opened the session itself releases it). Held at the seam after retirement and prune-packed, before repack returns,
# the client must hold no descriptor on a pack index file, retired or kept. Counted from outside the process: its
# /proc fd links on Linux, lsof's names on macOS (both name a removed file by its old path).
INDEX_NAME=re.compile(r'/objects/pack/pack-[0-9a-f]{40}\.idx( \(deleted\))?$')
def index_descriptors(pid):
 fds=pathlib.Path('/proc/%d/fd'%pid)
 if fds.is_dir():
  names=[]
  for fd in fds.iterdir():
   try:names.append(os.readlink(fd))
   except OSError:pass
 else:
  q=subprocess.run(['lsof','-n','-P','-p',str(pid),'-Fn'],capture_output=True,text=True,timeout=60)
  assert q.returncode==0,('lsof',q.returncode,q.stderr[-400:])
  names=[l[1:] for l in q.stdout.splitlines() if l.startswith('n')]
 return sorted(n for n in names if INDEX_NAME.search(n))
def retire_index_descriptors(fixture,ids,expected):
 p=root/'retire-index-descriptors';shutil.copytree(fixture,p);packdir=p/'.git/objects/pack'
 old=sorted(x.name for x in packdir.glob('*.idx'));assert len(old)>=2,('fixture: two or more packs',old)
 argv=[str(C),str(p/'.git'),'repack','hold-after-retirement']
 held=subprocess.Popen(argv,cwd=p,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
 try:
  line=held.stderr.readline()
  assert line==b'hold-after-retirement\n',('the repack did not reach the seam after retirement',line,held.poll())
  open_indexes=index_descriptors(held.pid)
  out,err=held.communicate(b'',timeout=120)
 finally:
  if held.poll() is None:held.kill();held.wait()
 rows.append(dict(args=argv,case='retire-index-descriptors',stdout=out.hex(),stderr=err.hex(),status=held.returncode,held=open_indexes))
 print('READING retire-index-descriptors packs_before=%d held_index_descriptors=%d'%(len(old),len(open_indexes)),flush=True)
 assert held.returncode==0,('the held repack did not finish',held.returncode,err[-400:])
 assert len(list(packdir.glob('*.pack')))==1,('one pack left',sorted(packdir.iterdir()))
 assert call(p,G,'cat-file','--batch',data=ids).stdout==expected
 assert open_indexes==[],('index descriptors held after retirement',open_indexes)
 print('PASS retire-index-descriptors no pack index descriptor held after retirement ('+str(len(old))+' packs retired)',flush=True)
try:
 if not auto_work_proof():raise SystemExit(1)
 if args.proof_only:raise SystemExit(0)
 base=root/'base';base.mkdir();call(base,G,'init','-q','-b','main','--template=')
 for i in range(8):
  (base/'file').write_bytes((f'version {i}\n'*100).encode());call(base,G,'add','file');call(base,G,'commit','-qm',f'version {i}')
 call(base,G,'repack','-a','-d','-n','-q')
 (base/'file').write_bytes(b'new version\n');call(base,G,'add','file');call(base,G,'commit','-qm','new')
 (base/'index-only').write_bytes(b'index root\n');call(base,G,'add','index-only')
 git_ids=set(x[:40] for x in call(base,G,'rev-list','--objects','--all','--reflog','--indexed-objects').stdout.decode().splitlines())
 before=snap(base);actual=call(base,C,base/'.git','closure');assert snap(base)==before and set(actual.stdout.decode().splitlines())==git_ids
 ids=call(base,G,'cat-file','--batch-all-objects','--batch-check=%(objectname)').stdout
 expected=call(base,G,'cat-file','--batch',data=ids).stdout
 for phase in ('before-publication','after-publication','before-removal','after-retirement-record','after-pack-removal'):
  p=root/phase;shutil.copytree(base,p);q=call(p,C,p/'.git','repack',phase,ok=False);assert q.returncode==1
  # The interrupted operation never removes unique bodies. The pinned reader
  # confirms the complete namespace even if an obsolete idx has no companion.
  assert call(p,G,'cat-file','--batch',data=ids).stdout==expected
  call(p,C,p/'.git','repack','');assert call(p,G,'cat-file','--batch',data=ids).stdout==expected
  call(p,G,'fsck','--full');before=snap(p);call(p,C,p/'.git','repack','');assert snap(p)==before
  names=root/(phase+'.names');names.write_bytes(ids)
  assert call(p,P,p/'.git','--batch',names,'16777216').stdout==expected
  print('RECOVERY',phase,'all objects retained; recovered; repeated',flush=True)
 for number,(cmd,feature) in enumerate([
  (['gc'],'gc expiry'),
  (['repack','-a','-q'],'server-info'),
  (['repack','-a','-n','-k'],'-k without -d'),
  (['repack','-a','-n','-q','-k'],'-k without -d'),
  (['repack','-d'],'incremental selection'),
  (['repack','-A','-d','-n','-q'],'repack -A'),
  (['prune-packed','--expire=now'],'prune-packed --expire=now'),
 ]):
  p=root/('refusal-'+str(number));shutil.copytree(base,p);before=snap(p)
  q=call(p,C.with_name('den'),*cmd,ok=False)
  assert q.returncode==2 and feature.encode() in q.stderr and snap(p)==before
  refusals.append(dict(command=cmd,feature=feature,process=len(rows)-1))
 p=root/'foreign-temporary';shutil.copytree(base,p);foreign=p/'.git/objects/pack/tmp_den_foreign.pack';foreign.write_bytes(b'foreign temporary')
 before=snap(p);q=call(p,C,p/'.git','repack','',ok=False);assert q.returncode==1 and snap(p)==before
 p=root/'foreign-journal';shutil.copytree(base,p);(p/'.git/objects/info/den-repack-retire').write_bytes(b'foreign incomplete record')
 before=snap(p);q=call(p,C,p/'.git','repack','',ok=False);assert q.returncode==1 and snap(p)==before
 p=root/'orphan-publication';shutil.copytree(base,p);names=root/'orphan.names';names.write_bytes(ids)
 name=call(p,W,p/'.git',names,'ofs','orphan-publication').stdout.strip().decode();idx=p/'.git/objects/pack'/('pack-'+name+'.idx')
 call(p,G,'verify-pack',idx);assert call(p,G,'cat-file','--batch',data=ids).stdout==expected
 print('RECOVERY orphan publication restored through unchanged reader',flush=True)
 guard=root/'guard-base';shutil.copytree(base,guard);call(guard,G,'repack','-d','-q')
 assert len(list((guard/'.git/objects/pack').glob('*.pack')))==2,'guard fixture: two old packs'
 failed=[]
 for case in GUARD_REFUSALS:
  try:guard_case(guard,case,ids,expected)
  except (AssertionError,subprocess.SubprocessError) as exc:
   print('FAIL retire-replacement-guard',case,str(exc)[:2000],flush=True);failed.append('retire-replacement-guard')
 if 'retire-replacement-guard' not in failed:print('PASS retire-replacement-guard',' '.join(GUARD_REFUSALS),flush=True)
 try:after_last(guard,ids,expected)
 except (AssertionError,subprocess.SubprocessError) as exc:
  print('FAIL retire-replacement-final',str(exc)[:2000],flush=True);failed.append('retire-replacement-final')
 try:reuse_source_changed(base,ids,expected)
 except (AssertionError,subprocess.SubprocessError) as exc:
  print('FAIL reuse-source-changed',str(exc)[:2000],flush=True);failed.append('reuse-source-changed')
 try:reuse_source_changed(guard,ids,expected,True)
 except (AssertionError,subprocess.SubprocessError) as exc:
  print('FAIL reuse-multi-source-changed',str(exc)[:2000],flush=True);failed.append('reuse-multi-source-changed')
 noop=root/'noop-base';shutil.copytree(base,noop);call(noop,G,'repack','-a','-d','-n','-q')
 try:reuse_noop_interrupted(noop,ids,expected)
 except (AssertionError,subprocess.SubprocessError) as exc:
  print('FAIL reuse-noop-interrupted',str(exc)[:2000],flush=True);failed.append('reuse-noop-interrupted')
 try:seam_unreachable(guard)
 except (AssertionError,subprocess.SubprocessError) as exc:
  print('FAIL seam-unreachable',str(exc)[:2000],flush=True);failed.append('seam-unreachable')
 try:retire_index_descriptors(guard,ids,expected)
 except (AssertionError,subprocess.SubprocessError) as exc:
  print('FAIL retire-index-descriptors',str(exc)[:2000],flush=True);failed.append('retire-index-descriptors')
 assert not failed,failed
finally:
 (R/'target'/('recovery-'+args.tier+'-'+args.run+'.json')).write_text(json.dumps(dict(rows=rows,refusals=refusals,states=states,contents=contents)))
