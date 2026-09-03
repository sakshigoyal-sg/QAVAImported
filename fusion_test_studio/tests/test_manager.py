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

if __name__=='__main__':unittest.main()
