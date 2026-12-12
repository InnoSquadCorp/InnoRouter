import copy
from datetime import datetime,timezone
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest import mock
import urllib.error
spec=importlib.util.spec_from_file_location('cleanup_executor',Path(__file__).resolve().parents[1]/'merged_pr_cleanup.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
ROOT=Path(__file__).resolve().parents[2]
NOW=datetime(2026,1,2,1,0,tzinfo=timezone.utc)
LISTING='repos/Org/Repo/pulls?state=closed&base=main&sort=updated&direction=desc&per_page=100&page='
def workflow():
 # Ruby's YAML 1.1 loader reads a workflow's `on` key as true.
 return json.loads(subprocess.check_output(['ruby','-ryaml','-rjson','-e','puts YAML.safe_load(File.read(ARGV[0])).to_json',
  str(ROOT/'.github/workflows/merged-pr-cleanup.yml')],text=True))
class FakeAPI:
 def __init__(self,repo,prs,runs):self.repo=repo;self.prs=prs;self.pr=prs[42];self.runs=runs;self.calls=[];self.pages=None;self.listing=None;self.mutate=None;self.posts=0;self.failure=None
 def request(self,method,path):
  self.calls.append((method,path))
  if self.mutate:self.mutate(self,method,path)
  if method=='POST':
   self.posts+=1
   if self.failure:raise self.failure
   return {}
  if '/pulls?' in path:
   rows=self.listing if self.listing is not None else sorted(self.prs.values(),key=lambda pr:pr['updated_at'],reverse=True)
   if not isinstance(rows,list):return copy.deepcopy(rows)
   page=int(path.rsplit('page=',1)[1]);return copy.deepcopy(rows[(page-1)*100:page*100])
  if '/pulls/' in path:return copy.deepcopy(self.prs[int(path.rsplit('/',1)[1])])
  if '?' in path:
   page=int(path.rsplit('page=',1)[1]);rows=self.pages[page-1] if self.pages else self.runs
   return {'total_count':sum(map(len,self.pages)) if self.pages else len(self.runs),'workflow_runs':copy.deepcopy(rows)}
  if '/actions/runs/' in path:return copy.deepcopy(next(r for r in self.runs if str(r['id'])==path.rsplit('/',1)[1]))
  return copy.deepcopy(self.repo)
class CleanupExecutorTests(unittest.TestCase):
 def setUp(self):
  self.repo={'full_name':'Org/Repo','id':1,'default_branch':'main'};self.sha='a'*40;source='b'*40
  self.pr=self.merged(42,'feature/scoped-ci')
  self.context={'event_name':'push','repository':'Org/Repo','ref':'refs/heads/main','workflow_ref':'Org/Repo/.github/workflows/merged-pr-cleanup.yml@refs/heads/main','source_sha':source,'checkout_sha':source,'enable_writes':'enabled'}
  self.config={'schema':1,'repository':'Org/Repo','status':'reviewed-cleanup-policy-v1','merged_pr_pull_request_workflow_allowlist':['.github/workflows/ci.yml']}
  run={'id':100,'run_attempt':1,'created_at':'2026-01-01T12:00:00Z','run_started_at':'2026-01-01T12:01:00Z','repository':self.repo,'event':'pull_request','status':'queued','conclusion':None,'head_sha':self.sha,'path':'.github/workflows/ci.yml','pull_requests':[copy.deepcopy(self.pr)]}
  self.api=FakeAPI(self.repo,{42:self.pr},[run])
 def merged(self,number,branch,merged_at='2026-01-02T00:00:00Z',updated_at='2026-01-02T00:00:03Z'):
  return {'number':number,'state':'closed','merged':True,'created_at':'2026-01-01T00:00:00Z','merged_at':merged_at,'updated_at':updated_at,
          'head':{'sha':self.sha,'ref':branch},'base':{'ref':'main','repo':{'id':1}}}
 def unmerged(self,number,updated_at):
  return {**self.merged(number,'closed-'+str(number),updated_at=updated_at),'merged':False,'merged_at':None}
 def execute(self,apply=False):return m.execute(self.context,self.config,self.api,apply,NOW)
 def rejected(self,result):return [item['pr'] for item in result['rejected']]
 def test_default_dry_run_only_reads(self):
  result=self.execute();self.assertTrue(result['dry_run']);self.assertEqual(self.api.posts,0);self.assertEqual(len(result['candidates']),1)
  self.assertEqual((result['prs'],result['merged_since'],result['rejected']),([42],'2026-01-01T01:00:00+00:00',[]))
  self.assertEqual({method for method,path in self.api.calls},{'GET'})
 def test_apply_requires_optin_and_fresh_rechecks(self):
  self.context['enable_writes']='';
  with self.assertRaises(ValueError):self.execute(True)
  self.assertEqual(self.api.calls,[]);self.context['enable_writes']='enabled';result=self.execute(True)
  self.assertEqual(result['cancellation_requested'],[100]);self.assertEqual(self.api.calls[-3:],[('GET','repos/Org/Repo/pulls/42'),('GET','repos/Org/Repo/actions/runs/100'),('POST','repos/Org/Repo/actions/runs/100/cancel')])
 def test_untrusted_ref_checkout_workflow_never_calls_api(self):
  for key in ['ref','checkout_sha','workflow_ref','event_name','repository','source_sha']:
   original=self.context[key];self.context[key]='untrusted'
   with self.assertRaises(ValueError):self.execute(True)
   self.context[key]=original;self.assertEqual(self.api.calls,[])
  for key,value in [('ref','refs/heads/feature'),('workflow_ref','Org/Repo/.github/workflows/merged-pr-cleanup.yml@refs/heads/feature'),
                    ('workflow_ref','Org/Repo/.github/workflows/ci.yml@refs/heads/main')]:
   original=self.context[key];self.context[key]=value
   with self.assertRaises(ValueError):self.execute()
   self.context[key]=original;self.assertEqual(self.api.calls,[])
 def test_only_trusted_default_branch_events_run_and_pr_events_never_do(self):
  # pull_request_target is no longer a trigger: GitHub blocks it on public
  # repositories by default. A PR-context event never reaches the API.
  for event in ['pull_request_target','pull_request','workflow_run','merge_group',None]:
   self.context['event_name']=event
   with self.assertRaisesRegex(ValueError,'trusted push, schedule or dispatch event required'):self.execute()
  self.assertEqual(self.api.calls,[])
  for event in ['push','schedule','workflow_dispatch']:
   self.context['event_name']=event;self.assertEqual(self.execute()['prs'],[42])
 def test_push_and_different_pr_preserved(self):
  run=copy.deepcopy(self.api.runs[0]);run.update(id=101,event='push');self.api.runs.append(run)
  run=copy.deepcopy(self.api.runs[0]);run.update(id=102,pull_requests=[{'number':99}]);self.api.runs.append(run)
  self.assertEqual(self.execute(True)['cancellation_requested'],[100])
 def test_completed_or_new_attempt_at_recheck_is_not_cancelled(self):
  for mutation in [lambda r:r.update(status='completed',conclusion='success'),lambda r:r.update(run_attempt=2)]:
   self.setUp()
   def race(api,method,path):
    if path.endswith('/actions/runs/100'):mutation(api.runs[0])
   self.api.mutate=race;result=self.execute(True);self.assertEqual(self.api.posts,0);self.assertEqual(result['already_finished_or_changed'],[100])
 def test_pr_reopened_or_changed_before_write_rejects(self):
  count=[0]
  def race(api,method,path):
   if '/pulls/' in path:
    count[0]+=1
    if count[0]>1:api.pr['head']['sha']='c'*40
  self.api.mutate=race
  result=self.execute(True)
  self.assertEqual(result['rejected'],[{'pr':42,'reason':'PR head raced before cancellation'}]);self.assertEqual(self.api.posts,0)
 def test_closed_unmerged_and_foreign_repo_reject(self):
  # The listing reports a merge; the authoritative PR read decides.
  self.api.pr['merged']=False
  self.assertEqual(self.rejected(self.execute(True)),[42]);self.assertEqual(self.api.posts,0)
  for field,value in [('full_name','Org/Other'),('id','1'),('default_branch','develop')]:
   self.setUp();self.api.repo[field]=value
   with self.assertRaisesRegex(ValueError,'repository authority changed'):self.execute(True)
   self.assertEqual(self.api.calls,[('GET','repos/Org/Repo')])
 def test_merged_pr_must_target_main(self):
  self.api.pr['base']['ref']='develop'
  self.assertEqual(self.rejected(self.execute(True)),[42]);self.assertEqual(self.api.posts,0)
  self.assertFalse(any('/runs?' in path for method,path in self.api.calls))
 def test_listing_reads_only_prs_merged_into_main_within_the_window(self):
  self.api.prs.update({40:self.merged(40,'merged-earlier',merged_at='2025-12-31T00:00:00Z',updated_at='2026-01-02T00:30:00Z'),
                       41:self.unmerged(41,'2026-01-02T00:20:00Z'),
                       39:self.merged(39,'stale',merged_at='2025-12-30T00:00:00Z',updated_at='2026-01-01T00:59:59Z')})
  result=self.execute()
  self.assertEqual(result['prs'],[42])
  self.assertEqual([path for method,path in self.api.calls if '/pulls' in path],[LISTING+'1','repos/Org/Repo/pulls/42'])
 def test_listing_pages_to_the_window_start_and_fails_closed_past_its_limit(self):
  # A full page closed inside the window without a merge forces a second page.
  filler=[self.unmerged(1000+i,'2026-01-02T00:30:00Z') for i in range(100)]
  self.api.listing=filler+[copy.deepcopy(self.api.pr)]
  self.assertEqual(self.execute()['prs'],[42])
  self.assertEqual([path for method,path in self.api.calls if '/pulls?' in path],[LISTING+'1',LISTING+'2'])
  # updated_at never precedes merged_at, so the first PR updated before the
  # window ends the listing; no later row or page is read.
  self.api.calls.clear()
  stale=self.merged(39,'stale',merged_at='2025-12-30T00:00:00Z',updated_at='2026-01-01T00:59:59Z')
  self.api.listing=[copy.deepcopy(self.api.pr),stale]+[self.merged(2000+i,'after-stale') for i in range(150)]
  self.assertEqual(self.execute()['prs'],[42])
  self.assertEqual([path for method,path in self.api.calls if '/pulls?' in path],[LISTING+'1'])
  self.api.calls.clear();self.api.listing=[self.unmerged(3000+i,'2026-01-02T00:30:00Z') for i in range(1000)]
  with self.assertRaisesRegex(ValueError,'page limit'):self.execute(True)
  self.assertEqual([path for method,path in self.api.calls if '/pulls' in path],[LISTING+str(page) for page in range(1,11)])
  for listing in [{'message':'Not Found'},[None],[{**self.api.pr,'updated_at':None}],[{**self.api.pr,'number':'42'}],[{**self.api.pr,'merged_at':'yesterday'}]]:
   self.api.listing=listing
   with self.assertRaises(ValueError):self.execute(True)
  self.assertEqual(self.api.posts,0)
 def test_one_rejected_pr_does_not_block_another_merge(self):
  other=self.merged(41,'feature/other');other['head']['ref']='';self.api.prs[41]=other
  result=self.execute(True)
  self.assertEqual(result['prs'],[41,42]);self.assertEqual(self.rejected(result),[41]);self.assertEqual(result['cancellation_requested'],[100])
 def test_inventory_is_scoped_to_allowlisted_workflow_and_pr_branch(self):
  self.execute(True)
  queries=[path for method,path in self.api.calls if '/runs?' in path]
  self.assertEqual(len(queries),1)
  self.assertIn('/actions/workflows/ci.yml/runs?',queries[0])
  self.assertIn('branch=feature%2Fscoped-ci&',queries[0])
  self.assertNotIn('head_sha=',queries[0])
 def test_unrelated_repository_run_volume_cannot_block_scoped_cleanup(self):
  original=self.api.request
  def busy(method,path):
   if '/actions/runs?' in path:return {'total_count':1001,'workflow_runs':[]}
   return original(method,path)
  self.api.request=busy
  self.assertEqual(self.execute(True)['cancellation_requested'],[100])
 def test_missing_authoritative_branch_rejects_before_cancel(self):
  del self.api.pr['head']['ref']
  self.assertEqual(self.rejected(self.execute(True)),[42]);self.assertEqual(self.api.posts,0)
 def test_pagination_is_collected_before_any_write(self):
  second=copy.deepcopy(self.api.runs[0]);second['id']=101;self.api.runs.append(second);self.api.pages=[[self.api.runs[0]],[second]]
  self.assertEqual(self.execute(True)['cancellation_requested'],[100,101]);self.assertTrue(any('/runs?' in path and path.endswith('&page=2') for method,path in self.api.calls))
 def test_previous_head_same_pr_is_cancelled_but_post_merge_rerun_survives(self):
  previous=copy.deepcopy(self.api.runs[0]);previous.update(id=101,head_sha='d'*40);previous['pull_requests'][0]['head']['sha']='d'*40;self.api.runs.append(previous)
  restarted=copy.deepcopy(previous);restarted.update(id=102,run_attempt=2,run_started_at='2026-01-02T01:00:00Z');self.api.runs.append(restarted)
  self.assertEqual(self.execute(True)['cancellation_requested'],[100,101])
 def test_missing_merge_or_run_time_cannot_authorize_cancellation(self):
  del self.api.runs[0]['created_at'];self.assertEqual(self.execute(True)['cancellation_requested'],[])
  # The listing reports a merge time that the authoritative PR lacks.
  self.api.listing=[copy.deepcopy(self.api.pr)];del self.api.pr['merged_at']
  self.assertEqual(self.rejected(self.execute(True)),[42]);self.assertEqual(self.api.posts,0)
 def test_permission_denial_no_retry(self):
  self.api.failure=urllib.error.HTTPError('https://api.github.com',403,'Forbidden',{},None)
  with self.assertRaises(urllib.error.HTTPError):self.execute(True)
  self.assertEqual(self.api.posts,1)
 def test_unexpected_redirects_are_never_followed(self):
  with self.assertRaises(ValueError):m.NoRedirect().redirect_request(None,None,302,'redirect',{},'https://evil.example')
 def test_truncated_or_capped_inventory_cannot_partially_cancel(self):
  original=self.api.request
  def incomplete(method,path):
   value=original(method,path)
   if '/runs?' in path:value['total_count']=1001
   return value
  self.api.request=incomplete
  self.assertEqual(self.rejected(self.execute(True)),[42]);self.assertEqual(self.api.posts,0)
 def test_foreign_post_path_forbidden(self):
  api=m.API('Org/Repo','test-token')
  with self.assertRaises(ValueError):api.request('POST','repos/Org/Other/actions/runs/1/cancel')
  with self.assertRaises(ValueError):api.request('POST','repos/Org/Repo/actions/runs/1/rerun')
 def test_main_passes_runner_context_and_fails_after_a_rejected_pr(self):
  environment={'GITHUB_EVENT_NAME':'schedule','GITHUB_REPOSITORY':'InnoSquadCorp/InnoRouter','GITHUB_REF':'refs/heads/main',
               'GITHUB_WORKFLOW_REF':'InnoSquadCorp/InnoRouter/.github/workflows/merged-pr-cleanup.yml@refs/heads/main',
               'CLEANUP_SOURCE_SHA':'b'*40,'CLEANUP_ENABLE_WRITES':'enabled','GH_TOKEN':'test-token'}
  report={'rejected':[]}
  with mock.patch.dict(m.os.environ,environment),mock.patch.object(m.subprocess,'check_output',return_value='b'*40+'\n'),\
       mock.patch.object(m,'execute',return_value=report) as execute,mock.patch.object(sys,'argv',['merged_pr_cleanup.py','--apply']),\
       mock.patch('builtins.print') as printed:
   m.main()
   context,config,api,apply=execute.call_args[0]
   self.assertEqual(context,{'event_name':'schedule','repository':'InnoSquadCorp/InnoRouter','ref':'refs/heads/main',
                             'workflow_ref':environment['GITHUB_WORKFLOW_REF'],'source_sha':'b'*40,'checkout_sha':'b'*40,'enable_writes':'enabled'})
   self.assertEqual((config['repository'],api.repository,apply),('InnoSquadCorp/InnoRouter','InnoSquadCorp/InnoRouter',True))
   report['rejected']=[{'pr':42,'reason':'PR head raced before cancellation'}]
   with self.assertRaisesRegex(SystemExit,'rejected PR 42'):m.main()
   self.assertEqual(json.loads(printed.call_args[0][0]),report)
 def test_workflow_runs_only_trusted_main_events_without_an_event_payload(self):
  definition=workflow();text=(ROOT/'.github/workflows/merged-pr-cleanup.yml').read_text()
  # Push covers a human merge; the hourly schedule covers a token-suppressed bot merge.
  self.assertEqual(definition['true'],{'push':{'branches':['main']},'schedule':[{'cron':'47 * * * *'}],'workflow_dispatch':None})
  self.assertEqual(definition['permissions'],{'contents':'read'})
  self.assertEqual(definition['concurrency'],{'group':'merged-pr-cleanup-${{ github.ref }}','cancel-in-progress':False})
  for forbidden in ('github.event','GITHUB_EVENT_PATH','--event','contents: write'):self.assertNotIn(forbidden,text)
  from test_ci_event_routing import condition,evaluate
  trusted={'github.repository':'InnoSquadCorp/InnoRouter','github.ref':'refs/heads/main',
           'github.workflow_ref':'InnoSquadCorp/InnoRouter/.github/workflows/merged-pr-cleanup.yml@refs/heads/main'}
  for setting,selected in [('','cleanup'),('enabled','cleanup'),('disabled','inspect'),('unexpected','inspect')]:
   for job in ('inspect','cleanup'):
    self.assertEqual(evaluate(condition(text,job),{**trusted,'vars.INNO_MERGED_PR_CLEANUP':setting}),job==selected,(setting,job))
  for key,value in [('github.repository','fork/InnoRouter'),('github.ref','refs/heads/feature'),
                    ('github.workflow_ref','InnoSquadCorp/InnoRouter/.github/workflows/merged-pr-cleanup.yml@refs/heads/feature')]:
   for job in ('inspect','cleanup'):
    self.assertFalse(evaluate(condition(text,job),{**trusted,key:value,'vars.INNO_MERGED_PR_CLEANUP':''}),(key,job))
  # Only the cleanup job can write, and only its run passes --apply.
  for job,actions,writes in [('inspect','read',''),('cleanup','write',"${{ (vars.INNO_MERGED_PR_CLEANUP == '' || vars.INNO_MERGED_PR_CLEANUP == 'enabled') && 'enabled' || 'disabled' }}")]:
   self.assertEqual(definition['jobs'][job]['permissions'],{'contents':'read','actions':actions,'pull-requests':'read'})
   checkout,step=definition['jobs'][job]['steps']
   self.assertEqual(checkout['with'],{'ref':'${{ github.workflow_sha }}','persist-credentials':False,'sparse-checkout-cone-mode':False,
                                      'sparse-checkout':'/scripts/merged_pr_cleanup.py\n/scripts/merged_pr_cleanup_plan.py\n/scripts/ci-cleanup-workflows.json\n'})
   self.assertEqual(step['env'],{'GH_TOKEN':'${{ github.token }}','CLEANUP_SOURCE_SHA':'${{ github.workflow_sha }}','CLEANUP_ENABLE_WRITES':writes})
   self.assertTrue(step['run'].endswith('python3 -B scripts/merged_pr_cleanup.py "${args[@]}"\n'))
if __name__=='__main__':unittest.main()
