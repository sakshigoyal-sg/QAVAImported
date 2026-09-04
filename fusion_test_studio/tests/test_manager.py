import tempfile,unittest
from fusion_test_studio.manager import TestManager

class ManagerTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.m=TestManager(self.tmp.name+'/studio.db')
 def tearDown(self):self.tmp.cleanup()
 def test_end_to_end_plan_selection_and_report(self):
  a=self.m.create_case('p1','Create order',['SCM','critical']);b=self.m.create_case('p1','Ship order',['SCM'])
  suite=self.m.create_suite('p1','O2C',[a['id'],b['id']],{b['id']:'Fulfilment'});plan=self.m.create_plan('p1','26D','26D','test', [suite])
  run=self.m.run('p1',plan,lambda c:{'status':'PASSED'},[a['id']]);self.assertEqual(run['status'],'PASSED')
  report=self.m.publish('p1',plan,[run['id']],'reviewer');self.assertTrue(report['manifest']['immutable'])
  self.assertEqual(len(self.m.suites('p1')),1);self.assertEqual(len(self.m.plans('p1')),1)
  self.assertEqual(len(self.m.runs('p1')),1);self.assertEqual(len(self.m.reports('p1')),1)
 def test_project_isolation(self):
  case=self.m.create_case('p1','Secret case')
  with self.assertRaises(KeyError):self.m.case('p2',case['id'])
 def test_portal_database_forbidden(self):
  with self.assertRaises(ValueError):TestManager('/tmp/portal.db')
 def test_invalid_cross_project_suite(self):
  case=self.m.create_case('p2','Other')
  with self.assertRaises(KeyError):self.m.create_suite('p1','bad',[case['id']])
 def test_report_is_database_immutable(self):
  c=self.m.create_case('p1','Case');s=self.m.create_suite('p1','S',[c['id']]);p=self.m.create_plan('p1','P','26D','test',[s]);r=self.m.run('p1',p,lambda c:{'status':'PASSED'});report=self.m.publish('p1',p,[r['id']],'owner')
  with self.assertRaises(Exception):
   with self.m.db() as db:db.execute('UPDATE reports SET content=? WHERE id=?',('{}',report['manifest']['id']))
 def test_report_requires_runs_from_the_selected_plan(self):
  c=self.m.create_case('p1','Case');s=self.m.create_suite('p1','S',[c['id']]);p1=self.m.create_plan('p1','P1','26D','test',[s]);p2=self.m.create_plan('p1','P2','26D','test',[s]);r=self.m.run('p1',p1,lambda case:{'status':'PASSED'})
  with self.assertRaisesRegex(ValueError,'at least one'):
   self.m.publish('p1',p1,[],'owner')
  with self.assertRaisesRegex(ValueError,'missing or foreign run'):
   self.m.publish('p1',p2,[r['id']],'owner')
 def test_recorded_draft_can_be_edited_with_revision_protection(self):
  case=self.m.create_case('p1','Recorded',['source:recording'],{'name':'flow','steps':[]})
  saved=self.m.update_case('p1',case['id'],'Recorded order',['source:recording'],{'name':'changed','steps':[]},1)
  self.assertEqual(saved['revision'],2);self.assertEqual(saved['flow']['name'],'changed')
  with self.assertRaisesRegex(ValueError,'changed elsewhere'):
   self.m.update_case('p1',case['id'],'Stale',[],{'steps':[]},1)
 def test_single_case_execution_is_persisted(self):
  case=self.m.create_case('p1','Recorded',['status:draft'],{'name':'flow','steps':[{'step_id':'step_001','review_required':False}]})
  case=self.m.approve_case('p1',case['id'],1)
  self.assertEqual(case['status'],'READY');self.assertIn('status:ready',case['tags']);self.assertNotIn('status:draft',case['tags'])
  run=self.m.run_case('p1',case['id'],lambda _case:{'status':'PASSED','mode':'MANAGED_BROWSER','steps':[{'status':'PASSED'}]})
  self.assertEqual(run['status'],'PASSED');self.assertEqual(run['mode'],'MANAGED_BROWSER')
  with self.m.db() as db:
   stored=db.execute('SELECT * FROM runs WHERE id=?',(run['id'],)).fetchone()
  self.assertIsNotNone(stored);self.assertEqual(stored['plan_id'],'ADHOC:'+case['id'])
 def test_draft_cannot_execute_before_review_and_approval(self):
  case=self.m.create_case('p1','Recorded',[],{'steps':[{'step_id':'step_001','review_required':True}]})
  with self.assertRaisesRegex(ValueError,'READY'):
   self.m.run_case('p1',case['id'],lambda _case:{'status':'PASSED'})
  with self.assertRaisesRegex(ValueError,'review is still required'):
   self.m.approve_case('p1',case['id'],1)

if __name__=='__main__':unittest.main()
