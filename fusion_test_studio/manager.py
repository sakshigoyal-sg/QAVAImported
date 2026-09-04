"""Standalone test management: cases, suites, plans, runs, and reports."""
import hashlib, json, sqlite3, uuid
from pathlib import Path

SCHEMA="""PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS cases(id TEXT PRIMARY KEY,project TEXT,title TEXT,tags TEXT,flow TEXT,status TEXT DEFAULT 'DRAFT',revision INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS suites(id TEXT PRIMARY KEY,project TEXT,name TEXT);
CREATE TABLE IF NOT EXISTS suite_cases(suite_id TEXT REFERENCES suites(id),case_id TEXT REFERENCES cases(id),group_name TEXT,seq INTEGER,PRIMARY KEY(suite_id,case_id));
CREATE TABLE IF NOT EXISTS plans(id TEXT PRIMARY KEY,project TEXT,name TEXT,release TEXT,environment TEXT,status TEXT DEFAULT 'DRAFT');
CREATE TABLE IF NOT EXISTS plan_suites(plan_id TEXT REFERENCES plans(id),suite_id TEXT REFERENCES suites(id),seq INTEGER,PRIMARY KEY(plan_id,suite_id));
CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY,project TEXT,plan_id TEXT,status TEXT,selection TEXT,results TEXT);
CREATE TABLE IF NOT EXISTS reports(id TEXT PRIMARY KEY,project TEXT,plan_id TEXT,manifest TEXT,content TEXT,content_hash TEXT);
CREATE TRIGGER IF NOT EXISTS reports_no_update BEFORE UPDATE ON reports BEGIN SELECT RAISE(ABORT,'reports are immutable'); END;
CREATE TRIGGER IF NOT EXISTS reports_no_delete BEFORE DELETE ON reports BEGIN SELECT RAISE(ABORT,'reports are immutable'); END;"""

def _id(prefix): return prefix+'-'+uuid.uuid4().hex[:12]
def _json(v): return json.dumps(v,sort_keys=True,separators=(',',':'))

class TestManager:
 def __init__(self,path):
  self.path=str(Path(path).resolve())
  if self.path.endswith('portal.db'): raise ValueError('portal database is forbidden')
  with self.db() as c:
   c.executescript(SCHEMA)
   if 'revision' not in {r[1] for r in c.execute('PRAGMA table_info(cases)')}:
    c.execute('ALTER TABLE cases ADD COLUMN revision INTEGER NOT NULL DEFAULT 1')
 def db(self):
  c=sqlite3.connect(self.path);c.row_factory=sqlite3.Row;c.execute('PRAGMA foreign_keys=ON');return c
 def create_case(self,project,title,tags=None,flow=None):
  cid=_id('TC')
  with self.db() as c:c.execute('INSERT INTO cases VALUES(?,?,?,?,?,?,?)',(cid,project,title,_json(sorted(set(tags or []))),_json(flow) if flow else None,'DRAFT',1))
  return self.case(project,cid)
 def insert_case(self,conn,cid,project,title,tags=None,flow=None):
  """Insert a case in a caller-owned transaction for atomic integrations."""
  conn.execute('INSERT INTO cases VALUES(?,?,?,?,?,?,?)',(cid,project,title,_json(sorted(set(tags or []))),_json(flow) if flow else None,'DRAFT',1))
 def case(self,project,cid):
  with self.db() as c:r=c.execute('SELECT * FROM cases WHERE project=? AND id=?',(project,cid)).fetchone()
  if not r:raise KeyError('case not found')
  d=dict(r);d['tags']=json.loads(d.pop('tags'));d['flow']=json.loads(d['flow']) if d['flow'] else None;return d
 def update_case(self,project,cid,title,tags,flow,expected_revision):
  current=self.case(project,cid)
  if current['status']!='DRAFT':raise ValueError('only draft test cases can be edited')
  with self.db() as c:
   changed=c.execute('UPDATE cases SET title=?,tags=?,flow=?,revision=revision+1 WHERE project=? AND id=? AND revision=?',
    (title,_json(sorted(set(tags or []))),_json(flow),project,cid,expected_revision)).rowcount
  if not changed:raise ValueError('draft changed elsewhere; reload before saving')
  return self.case(project,cid)
 def approve_case(self,project,cid,expected_revision):
  current=self.case(project,cid)
  if current['status']=='READY':return current
  if current['status']!='DRAFT':raise ValueError('only draft test cases can be approved')
  flow=current.get('flow') or {}
  steps=flow.get('steps') if isinstance(flow,dict) else None
  if not isinstance(steps,list) or not steps:raise ValueError('test case has no executable steps')
  pending=[str(step.get('step_id') or 'step') for step in steps if not isinstance(step,dict) or step.get('review_required') is not False]
  if pending:raise ValueError('review is still required for: '+', '.join(pending[:10]))
  tags=[tag for tag in current['tags'] if tag!='status:draft']
  if 'status:ready' not in tags:tags.append('status:ready')
  with self.db() as c:
   changed=c.execute("UPDATE cases SET status='READY',tags=?,revision=revision+1 WHERE project=? AND id=? AND status='DRAFT' AND revision=?",
    (_json(sorted(set(tags))),project,cid,expected_revision)).rowcount
  if not changed:raise ValueError('draft changed elsewhere; reload before approving')
  return self.case(project,cid)
 def search(self,project,query='',tags=None):
  with self.db() as c:rows=c.execute('SELECT * FROM cases WHERE project=? AND lower(title) LIKE ?',(project,'%'+query.lower()+'%')).fetchall()
  wanted=set(tags or []);return [self.case(project,r['id']) for r in rows if wanted.issubset(set(json.loads(r['tags'])))]
 def suites(self,project):
  with self.db() as c:
   rows=c.execute('SELECT * FROM suites WHERE project=? ORDER BY name',(project,)).fetchall();result=[]
   for row in rows:
    members=c.execute('SELECT case_id,group_name,seq FROM suite_cases WHERE suite_id=? ORDER BY seq',(row['id'],)).fetchall()
    result.append({**dict(row),'case_ids':[m['case_id'] for m in members],'groups':{m['case_id']:m['group_name'] for m in members}})
  return result
 def plans(self,project):
  with self.db() as c:
   rows=c.execute('SELECT * FROM plans WHERE project=? ORDER BY name',(project,)).fetchall();result=[]
   for row in rows:
    suites=c.execute('SELECT suite_id FROM plan_suites WHERE plan_id=? ORDER BY seq',(row['id'],)).fetchall()
    result.append({**dict(row),'suite_ids':[item['suite_id'] for item in suites]})
  return result
 def runs(self,project):
  with self.db() as c:rows=c.execute('SELECT * FROM runs WHERE project=? ORDER BY rowid DESC',(project,)).fetchall()
  return [{**dict(row),'selection':json.loads(row['selection']),'results':json.loads(row['results'])} for row in rows]
 def reports(self,project):
  with self.db() as c:rows=c.execute('SELECT * FROM reports WHERE project=? ORDER BY rowid DESC',(project,)).fetchall()
  return [{**dict(row),'manifest':json.loads(row['manifest']),'content':json.loads(row['content'])} for row in rows]
 def create_suite(self,project,name,case_ids,groups=None):
  sid=_id('SUITE')
  for cid in case_ids:self.case(project,cid)
  with self.db() as c:
   c.execute('INSERT INTO suites VALUES(?,?,?)',(sid,project,name))
   for n,cid in enumerate(case_ids,1):c.execute('INSERT INTO suite_cases VALUES(?,?,?,?)',(sid,cid,(groups or {}).get(cid,'Default'),n))
  return sid
 def create_plan(self,project,name,release,environment,suite_ids):
  pid=_id('PLAN')
  with self.db() as c:
   found={r[0] for r in c.execute('SELECT id FROM suites WHERE project=?',(project,))}
   if not suite_ids or not set(suite_ids).issubset(found):raise ValueError('foreign or missing suite')
   c.execute('INSERT INTO plans(id,project,name,release,environment) VALUES(?,?,?,?,?)',(pid,project,name,release,environment))
   for n,sid in enumerate(suite_ids,1):c.execute('INSERT INTO plan_suites VALUES(?,?,?)',(pid,sid,n))
  return pid
 def plan_cases(self,project,pid):
  with self.db() as c:rows=c.execute('SELECT DISTINCT sc.case_id FROM plan_suites ps JOIN suites s ON s.id=ps.suite_id JOIN suite_cases sc ON sc.suite_id=s.id WHERE ps.plan_id=? AND s.project=?',(pid,project)).fetchall()
  return sorted(r[0] for r in rows)
 def run(self,project,pid,executor,selected=None):
  available=set(self.plan_cases(project,pid));chosen=set(selected or available)
  if not chosen or not chosen.issubset(available):raise ValueError('invalid selection')
  rid=_id('RUN');results=[]
  for cid in sorted(chosen):
   try:result=executor(self.case(project,cid))
   except Exception as e:result={'status':'ERROR','message':type(e).__name__}
   results.append({'case_id':cid,**result})
  status='PASSED' if all(r.get('status')=='PASSED' for r in results) else 'FAILED'
  with self.db() as c:c.execute('INSERT INTO runs VALUES(?,?,?,?,?,?)',(rid,project,pid,status,_json(sorted(chosen)),_json(results)))
  return {'id':rid,'status':status,'results':results}
 def run_case(self,project,cid,executor):
  case=self.case(project,cid);rid=_id('RUN')
  if case['status']!='READY':raise ValueError('test case must be approved and READY before execution')
  try:result=executor(case)
  except Exception as e:result={'status':'ERROR','message':type(e).__name__}
  status=result.get('status','ERROR')
  with self.db() as c:c.execute('INSERT INTO runs VALUES(?,?,?,?,?,?)',(rid,project,'ADHOC:'+cid,status,_json([cid]),_json([{'case_id':cid,**result}])))
  return {'id':rid,'status':status,'mode':result.get('mode','UNKNOWN'),'results':[{'case_id':cid,**result}]}
 def publish(self,project,pid,run_ids,approved_by):
  if not run_ids:raise ValueError('at least one completed run is required')
  with self.db() as c:
   plan=c.execute('SELECT id FROM plans WHERE project=? AND id=?',(project,pid)).fetchone()
   if not plan:raise ValueError('missing or foreign plan')
   rows=c.execute('SELECT * FROM runs WHERE project=? AND plan_id=? AND id IN (%s)'%','.join('?'*len(run_ids)),[project,pid]+run_ids).fetchall()
  if len(rows)!=len(run_ids):raise ValueError('missing or foreign run')
  content={'plan_id':pid,'runs':[dict(r) for r in rows]};digest=hashlib.sha256(_json(content).encode()).hexdigest();rid=_id('REPORT')
  manifest={'id':rid,'project':project,'plan_id':pid,'run_ids':run_ids,'approved_by':approved_by,'content_hash':digest,'immutable':True}
  with self.db() as c:c.execute('INSERT INTO reports VALUES(?,?,?,?,?,?)',(rid,project,pid,_json(manifest),_json(content),digest))
  return {'manifest':manifest,'content':content}
