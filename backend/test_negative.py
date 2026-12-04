"""Isolated API/SQLite/transport acceptance; no provider calls or private data."""
import copy
import csv
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from app import create_app
from domain import Problem, public_review
from negative import SCHEMA, validate_analysis, state, retrospective
from service import PilotRunner, ModelFailure, pilot
from replies import reply_basis


def analysis(review, checked=False, topic='口感不满'):
    evidence = review['main_text']
    issue = {'issue_id': 'i1', 'object': '正装', 'summary': '用户不喜欢口感', 'topic': topic,
             'attitude': 'negative', 'evidence': evidence, 'stage': 'main', 'user_claim': '',
             'request': '', 'progress': '', 'uncertainty': '实际指代未知' if checked else ''}
    checks = [{'check_id': 'c1', 'issue_id': 'i1', 'kind': 'expression', 'evidence': evidence,
               'stage': 'main', 'missing': '需区分正装或赠品', 'action': '向用户确认所指商品',
               'impact': '决定核查和回复对象'}] if checked else []
    return {'review_id': review['review_id'], 'summary': '用户对口感不满',
            'handling_hint': '先确认所指商品' if checked else '原因清楚，可直接承接反馈',
            'issues': [issue], 'checks': checks,
            'actions': [{'issue_id': 'i1', 'title': '承接反馈', 'detail': '回应具体感受，不判断质量成因'}],
            'reply_recommendation': '您好，已记录您反馈的口感问题，请通过客服沟通具体需求。'}


class Runner:
    def __init__(self):
        self.calls, self.failed, self.invalid = [], set(), set()

    def prepare(self):
        return {'analysis_schema': SCHEMA, 'model': 'stub-only', 'prompt_sha256': 'negative-fixed'}

    def analyze(self, review, task):
        self.calls.append(review['review_id'])
        if review['review_id'] in self.failed:
            raise ModelFailure('provider_error', '模拟失败', usage={'total_tokens': 4})
        a = analysis(review, checked=review['review_id'].startswith('WAIT'))
        if review['review_id'] in self.invalid:
            a['issues'][0]['evidence'] = '不存在的引文'
        return {'analysis': a, 'usage': {'total_tokens': 20},
                'raw_model_content': json.dumps(a, ensure_ascii=False), 'latency_seconds': .1,
                'returned_model': 'stub-only'}


class NegativeBackendTests(unittest.TestCase):
    def test_draft_import_never_queues_model_and_start_is_explicit_versioned(self):
        preview=self.client.post('/api/imports/preview',json={'csv_text':'main_text\n太甜'}).json()
        response=self.client.post('/api/negative/tasks',json={'import_id':preview['import_id'],
            'request_id':'draft_test','name':'首批','product_scope':'虚构商品','dataset_kind':'synthetic_development',
            'start_analysis':False})
        self.assertEqual(response.status_code,202,response.text)
        task=response.json();base='/api/tasks/'+task['task_id']
        self.assertEqual(task['status'],'draft')
        self.assertFalse(self.service.run_next());self.assertEqual(self.runner.calls,[])
        self.assertIsNone(self.client.get('/api/tasks/current').json()['task'])
        self.assertEqual(self.client.get('/api/tasks/current?analysis_schema=negative-v1').json()['task']['task_id'],task['task_id'])
        self.assertEqual(len(self.client.get('/api/tasks?analysis_schema=negative-v1').json()['tasks']),1)
        self.assertEqual(self.client.post(base+'/resume',json={'version':task['version']}).status_code,409)
        self.assertEqual(self.client.post(base+'/start',json={'version':999}).status_code,409)
        started=self.client.post(base+'/start',json={'version':task['version']})
        self.assertEqual(started.status_code,202,started.text)
        self.assertEqual(self.runner.calls,[])
        self.service.run_next();self.assertEqual(self.runner.calls,['R-0001'])
        self.assertEqual(self.client.post(base+'/start',json={'version':self.client.get(base).json()['version']}).status_code,409)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.runner = Runner()
        self.app = create_app(Path(self.tmp.name), self.runner, start_worker=False)
        self.client = TestClient(self.app)
        self.client.__enter__()
        self.client.headers['X-CSRF-Token'] = self.client.get('/api/session').json()['csrf_token']
        self.service = self.app.state.service

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.tmp.cleanup()

    def create(self, rows='R1,太甜\nWAIT1,这个不行\nR2,太酸'):
        preview = self.client.post('/api/imports/preview', json={'csv_text': 'review_id,main_text\n' + rows})
        self.assertEqual(preview.status_code, 201, preview.text)
        self.assertEqual(self.runner.calls, [])
        response = self.client.post('/api/negative/tasks', json={'import_id': preview.json()['import_id'],
            'request_id': 'negative_test', 'name': '差评测试', 'product_scope': '虚构蛋白粉',
            'dataset_kind': 'synthetic_development'})
        self.assertEqual(response.status_code, 202, response.text)
        self.base = '/api/tasks/' + response.json()['task_id']
        self.service.run_next()
        return response.json()

    def task(self):
        return self.client.get(self.base).json()

    def records(self):
        return self.client.get(self.base + '/reviews').json()['records']

    def process(self, rid='WAIT1', **changes):
        return self.client.patch(self.base + '/reviews/' + rid + '/processing', json={
            'version': self.task()['version'], 'change_reason': '测试核查', **changes})

    def outcome(self, result='confirmed', **extra):
        return {'check_id': 'c1', 'result': result, 'conclusion': '已确认所指为正装',
                'evidence': '合成测试中客服澄清记录', **extra}

    def test_current_review_form_without_evidence_and_with_scope_saves(self):
        self.create()
        original=copy.deepcopy(self.records()[1]['model_analysis'])
        response=self.process(check_updates=[{'check_id':'c1','result':'confirmed',
            'conclusion':'对原文含义的理解准确','review_scope':'model_interpretation'}],
            reply_text='您好，已记录您的反馈。',reply_confirmed=False)
        self.assertEqual(response.status_code,200,response.text)
        row=self.client.get(self.base+'/reviews/WAIT1').json()['record']
        self.assertEqual(row['processing_state'],'checked')
        self.assertEqual(row['check_outcomes']['c1']['review_scope'],'model_interpretation')
        self.assertEqual(row['check_outcomes']['c1']['evidence'],'')
        self.assertEqual(row['model_analysis'],original)
        self.assertEqual(self.process(reply_text='您好，已记录您的反馈。',reply_confirmed=True).status_code,200)
        invalid=self.process(check_updates=[{'check_id':'c1','result':'confirmed',
            'conclusion':'测试','review_scope':'unknown'}])
        self.assertEqual(invalid.status_code,422)

    def test_all_interpretation_choices_complete_review_and_collect_feedback(self):
        self.create()
        for result,expected in [('confirmed','correct'),('contradicted','incorrect'),('unresolved','uncertain')]:
            response=self.process(check_updates=[{'check_id':'c1','result':result,
                'conclusion':'人工对照原文后的说明','review_scope':'model_interpretation'}],
                reply_text='感谢反馈，我们将进一步沟通。',reply_confirmed=False)
            self.assertEqual(response.status_code,200,response.text)
            self.assertEqual(self.records()[1]['processing_state'],'checked')
            self.assertEqual(self.process(reply_text='感谢反馈，我们将进一步沟通。',reply_confirmed=True).status_code,200)
            feedback=self.client.get(self.base+'/review-feedback').json()
            self.assertEqual(feedback['completed_reviews'],1)
            self.assertEqual(feedback['review_counts'][expected],1)
            self.assertEqual(feedback['item_counts'][result],1)
            self.assertEqual(feedback['entries'][0]['result'],result)
            self.assertTrue(feedback['entries'][0]['reply_confirmed'])
            self.assertEqual(self.task()['statistics']['negative_analysis']['review_feedback']['review_counts'],feedback['review_counts'])
        outsider=TestClient(self.app)
        try:
            outsider.get('/api/session')
            self.assertEqual(outsider.get(self.base+'/review-feedback').status_code,404)
        finally:outsider.close()

    def test_bulk_generation_saves_ready_replies_only_and_can_retry(self):
        self.create()
        calls = []
        def generate(records):
            ids = [r['review_id'] for r in records]
            calls.append(ids)
            return {rid: '感谢反馈，我们会认真参考。' for rid in ids}, {'total_tokens': 10}
        self.runner.generate_replies = generate
        endpoint = self.base + '/replies/generate-ready'
        result = self.client.post(endpoint, json={'version':self.task()['version']})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()['generated_count'], 2)
        self.assertEqual(calls, [['R1','R2']])
        self.assertFalse(self.records()[1]['reply']['confirmed'])
        self.assertTrue(self.records()[0]['reply']['confirmed'])
        self.assertEqual(self.process('R1', reply_text='人工修改', reply_confirmed=True).status_code, 200)
        result = self.client.post(endpoint, json={'version':self.task()['version']})
        self.assertEqual(result.json()['generated_count'], 0)
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.records()[0]['reply']['text'], '人工修改')
        result = self.client.post(endpoint + '?offset=0', json={'version': self.task()['version']})
        self.assertEqual(result.json()['generated_count'], 2)
        self.assertEqual(calls[-1], ['R1', 'R2'])
        self.assertNotEqual(self.records()[0]['reply']['text'], '人工修改')
        result = self.client.post(endpoint + '?offset=2', json={'version': self.task()['version']})
        self.assertEqual(result.json()['generated_count'], 0)
        self.assertEqual(len(calls), 2)

    def test_versioned_pipeline_immutable_original_and_legacy_fields(self):
        self.create()
        self.assertEqual(self.task()['analysis_schema'], SCHEMA)
        rows = self.records()
        self.assertEqual([r['processing_state'] for r in rows], ['ready', 'pending_check', 'ready'])
        self.assertEqual(rows[0]['feedback'], [])
        self.assertEqual(rows[0]['model_analysis'], rows[0]['analysis'])
        self.assertEqual(rows[0]['reply']['source'], '模型推荐')
        self.assertTrue(rows[0]['reply']['available'])
        self.assertFalse(rows[0]['reply']['confirmed'])
        self.assertFalse(rows[1]['reply']['available'])
        self.assertEqual(self.task()['statistics']['negative_analysis']['processing_states'],
                         {'ready': 2, 'pending_check': 1, 'checked': 0, 'incomplete': 0})
        self.assertEqual(self.runner.calls, ['R1', 'WAIT1', 'R2'])

    def test_only_problem_with_open_check_counts_as_pending_in_its_topic(self):
        self.create()
        a = copy.deepcopy(self.records()[1]['analysis'])
        second = copy.deepcopy(a['issues'][0])
        second.update(issue_id='i2', topic='物流速度', attitude='positive', uncertainty='')
        a['issues'].append(second)
        self.assertEqual(self.process(analysis=a).status_code, 200)
        topics = self.client.get(self.base + '/retrospective').json()['topics']
        t = {t['topic']: t for t in topics}
        self.assertEqual(t['物流速度']['pending_check'], 0)
        self.assertEqual(t['物流速度']['negative'], 0)
        self.assertEqual(t['口感不满']['pending_check'], 1)
        self.assertEqual(t['口感不满']['mentioned'], 3)

    def test_schema_rejects_invented_quotes_refs_extra_fields_and_missing_checks(self):
        review = {'review_id': 'R', 'main_text': '太甜', 'followup_text': ''}
        for kind in ['quote', 'ref', 'extra', 'missing', 'unknown_issue', 'duplicate']:
            a = analysis(review)
            if kind == 'quote': a['issues'][0]['evidence'] = '假的引用'
            if kind == 'ref': a['actions'][0]['issue_id'] = 'not-found'
            if kind == 'extra': a['reviewed'] = True
            if kind == 'missing': a['issues'][0]['uncertainty'] = '有歧义但不核查'
            if kind == 'unknown_issue': a['issues'][0]['attitude'] = 'unclear'
            if kind == 'duplicate': a['issues'].append(copy.deepcopy(a['issues'][0]))
            with self.subTest(kind=kind), self.assertRaises(Problem):
                validate_analysis(a, review)

    def test_unresolved_or_draft_only_does_not_complete_checks(self):
        self.create()
        original = copy.deepcopy(self.records()[1]['model_analysis'])
        self.assertEqual(self.process(reply_text='先记录情况').status_code, 200)
        self.assertEqual(self.records()[1]['processing_state'], 'pending_check')
        self.assertEqual(self.process(check_updates=[self.outcome('unresolved')]).status_code, 200)
        self.assertEqual(self.records()[1]['processing_state'], 'pending_check')
        self.assertEqual(self.process(reply_confirmed=True).status_code, 422)
        self.assertEqual(self.records()[1]['model_analysis'], original)
        self.assertEqual(self.process(check_updates=[self.outcome('unresolved', evidence='')]).status_code, 200)
        self.assertEqual(self.records()[1]['processing_state'], 'pending_check')
        self.assertEqual(self.process(check_updates=[self.outcome('unresolved', boundary_accepted=True)]).status_code, 422)
        outcome = self.outcome('unresolved', boundary_accepted=True, handling_boundary='不确定对象，回复只询问澄清，不认定质量')
        self.assertEqual(self.process(check_updates=[outcome]).status_code, 200)
        self.assertEqual(self.records()[1]['processing_state'], 'checked')

    def test_resolution_confirm_reply_reopen_and_original_kept(self):
        self.create()
        a = copy.deepcopy(self.records()[1]['model_analysis'])
        result = self.process(check_updates=[self.outcome()], reply_text='您好，请按已确认的商品继续沟通。', reply_confirmed=True)
        self.assertEqual(result.status_code, 200, result.text)
        row = self.records()[1]
        self.assertTrue(row['reviewed']); self.assertTrue(row['reply']['confirmed'])
        self.assertEqual(row['analysis'], a)
        self.assertEqual(self.process(check_updates=[self.outcome('open', conclusion='', evidence='')]).status_code, 200)
        row = self.records()[1]
        self.assertEqual(row['processing_state'], 'pending_check')
        self.assertTrue(row['reply']['stale']); self.assertFalse(row['reply']['confirmed'])
        self.assertFalse(row['reply']['can_copy'])

    def test_each_check_must_close_and_checks_cannot_be_invented_or_duplicated(self):
        self.create()
        a = copy.deepcopy(self.records()[1]['analysis'])
        c2 = {**a['checks'][0], 'check_id': 'c2', 'kind': 'fact', 'missing': '商品资料待核对'}
        a['checks'].append(c2)
        self.assertEqual(self.process(analysis=a).status_code, 200)
        self.process(check_updates=[self.outcome()])
        self.assertEqual(self.records()[1]['processing_state'], 'pending_check')
        self.assertEqual(self.process(check_updates=[self.outcome(), self.outcome()]).status_code, 422)
        response = self.process(check_updates=[self.outcome(check_id='c2', result='contradicted')])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.records()[1]['processing_state'], 'checked')
        self.assertEqual(self.records()[1]['check_items'][1]['outcome']['result'], 'contradicted')

    def test_bulk_reply_reuses_existing_operation_but_cannot_adopt_pending_checks(self):
        self.create()
        response = self.client.post(self.base + '/replies/adopt-organized', json={
            'version': self.task()['version'], 'review_ids': ['R1', 'WAIT1']})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['adoption']['saved'], 1)
        self.assertEqual(response.json()['adoption']['pending'], 1)
        rows = self.records()
        self.assertTrue(rows[0]['reply']['confirmed'])
        self.assertFalse(rows[1]['reply']['confirmed'])
        self.assertFalse(rows[1].get('reply_text'))

    def test_analysis_correction_invalidates_checks_and_draft_without_overwriting_model(self):
        self.create()
        self.process(check_updates=[self.outcome()], reply_text='已核查回复', reply_confirmed=True)
        original = self.records()[1]['model_analysis']
        modified = copy.deepcopy(original); modified['summary'] = '人工修正对象说明'
        self.assertEqual(self.process(analysis=modified).status_code, 200)
        row = self.records()[1]
        self.assertEqual(row['check_outcomes'], {})
        self.assertEqual(row['model_analysis'], original)
        self.assertTrue(row['reply']['stale'])
        self.assertEqual(row['reply_text'], '已核查回复')
        # Restamping a reply is explicit; saving analysis alone cannot refresh it.
        self.assertEqual(self.process(reply_confirmed=True).status_code, 422)

    def test_search_topic_pagination_counts_use_base_not_status_filter(self):
        self.create()
        page = self.client.get(self.base + '/reviews?q=太&processing_state=ready&limit=1').json()
        self.assertEqual(page['total'], 2); self.assertEqual(page['batch_total'], 3)
        self.assertEqual(page['state_counts']['ready'], 2)
        self.assertEqual(len(page['records']), 1)
        page = self.client.get(self.base + '/reviews?topic=口感不满&processing_state=pending_check').json()
        self.assertEqual(page['total'], 1); self.assertEqual(page['state_counts']['ready'], 2)
        self.process(check_updates=[self.outcome()])
        self.assertEqual(self.client.get(self.base + '/reviews?q=客服澄清').json()['total'], 1)

    def test_summary_list_omits_original_until_authorized_detail_read(self):
        self.create()
        page = self.client.get(self.base + '/reviews?view=summary').json()
        record = page['records'][0]
        for field in ('main_text', 'raw_model_content', 'analysis', 'model_analysis', 'check_items'):
            self.assertNotIn(field, record)
        self.assertEqual(record['summary'], '用户对口感不满')
        detail = self.client.get(self.base + '/reviews/R1')
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()['record']['main_text'], '太甜')
        self.assertEqual(self.client.get(self.base + '/reviews/not-found').status_code, 404)
        with TestClient(self.app) as other:
            other.get('/api/session')
            self.assertEqual(other.get(self.base + '/reviews/R1').status_code, 404)

    def test_failed_analysis_excluded_but_later_rows_continue_resume_only_failed(self):
        self.runner.failed.add('R1'); self.create()
        self.assertEqual(self.runner.calls, ['R1', 'WAIT1', 'R2'])
        self.assertEqual(self.task()['status'], 'partial_failed')
        self.assertEqual(self.records()[0]['processing_state'], 'incomplete')
        report = self.client.get(self.base + '/retrospective').json()
        self.assertEqual(report['analyzed_reviews'], 2); self.assertEqual(report['incomplete_reviews'], 1)
        self.runner.failed.clear()
        self.assertEqual(self.client.post(self.base + '/resume', json={'version': self.task()['version']}).status_code, 202)
        self.service.run_next()
        self.assertEqual(self.runner.calls, ['R1', 'WAIT1', 'R2', 'R1'])
        self.assertEqual(self.task()['status'], 'completed')

    def test_invalid_injected_output_never_enters_normal_results(self):
        self.runner.invalid.add('R1'); self.create()
        self.assertEqual(self.records()[0]['error']['code'], 'invalid_model_output')
        self.assertEqual(self.task()['statistics']['completed_reviews'], 2)

    def test_old_edit_cannot_bypass_checks_and_owner_csrf_version_enforced(self):
        self.create()
        route = self.base + '/reviews/WAIT1/processing'
        body = {'version': self.task()['version'], 'change_reason': '核查', 'check_updates': [self.outcome()]}
        self.assertEqual(self.client.patch(self.base + '/reviews/WAIT1', json={
            'version': self.task()['version'], 'feedback': [], 'reviewed': True,
            'review_resolution': '绕过', 'change_reason': '绕过'}).status_code, 409)
        with TestClient(self.app) as other:
            self.assertEqual(other.patch(route, json=body).status_code, 401)
            other.headers['X-CSRF-Token'] = other.get('/api/session').json()['csrf_token']
            self.assertEqual(other.patch(route, json=body).status_code, 404)
            for path in ('/retrospective', '/usage'):
                self.assertEqual(other.get(self.base + path).status_code, 404)
        self.assertEqual(self.client.patch(route, json=body, headers={'X-CSRF-Token': 'wrong'}).status_code, 403)
        self.assertEqual(self.client.patch(route, json={**body, 'version': 1}).status_code, 409)
        self.assertEqual(self.client.patch(route, json={**body, 'check_updates': [self.outcome(check_id='bad')]}).status_code, 422)

    def test_exports_usage_actions_and_persistence_do_not_invoke_model(self):
        self.create('R1,=1+1\nWAIT1,这个不行')
        calls = self.runner.calls[:]
        exported = self.client.get(self.base + '/export?format=json').json()
        self.assertIn('retrospective', exported)
        csv_rows = list(csv.reader(io.StringIO(self.client.get(self.base + '/export').text.lstrip('\ufeff'))))
        self.assertEqual(csv_rows[1][1], "'=1+1")
        self.assertIn('细分问题', csv_rows[0]); self.assertIn('核查事项与结果', csv_rows[0])
        report = self.client.get(self.base + '/retrospective').json()
        topic = report['topics'][0]
        route = self.base + '/retrospective/actions/' + topic['topic_id']
        response = self.client.patch(route, json={'version': self.task()['version'],
            'owner_name': '测试客服', 'action': '整理具体反馈并交接', 'status': 'planned'})
        self.assertEqual(response.status_code, 200, response.text)
        current = self.client.get(self.base + '/retrospective').json()['topics'][0]['action_record']
        self.assertFalse(current['stale'])
        self.assertIn('证据边界', self.client.get(self.base + '/retrospective?format=markdown').text)
        self.process(check_updates=[self.outcome()])
        self.assertTrue(self.client.get(self.base + '/retrospective').json()['topics'][0]['action_record']['stale'])
        usage = self.client.get(self.base + '/usage').json()
        self.assertEqual(usage['completed_calls'], 2); self.assertIsNone(usage['cost'])
        self.assertTrue(all(x['usage']['total_tokens'] == 20 for x in usage['attempts']))
        self.assertEqual(self.runner.calls, calls)
        with TestClient(create_app(Path(self.tmp.name), self.runner, start_worker=False)) as again:
            again.cookies.update(self.client.cookies)
            self.assertEqual(again.get(self.base + '/reviews').json()['records'][1]['processing_state'], 'checked')

    def test_filtered_export_is_explicit_full_range_and_does_not_export_other_review_audits(self):
        self.create()
        self.process(check_updates=[self.outcome()])
        self.assertEqual(self.client.get(self.base + '/export?q=太甜').status_code, 422)
        response = self.client.get(self.base + '/export?scope=filtered&q=太甜&format=json')
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual([r['review_id'] for r in data['records']], ['R1'])
        self.assertEqual(data['export_scope']['batch_total'], 3)
        self.assertEqual(data['export_scope']['exported_reviews'], 1)
        self.assertTrue(all(e['payload'].get('review_id') == 'R1' for e in data['audit']))
        self.assertEqual(data['retrospective']['analyzed_reviews'], 1)
        self.assertEqual(response.headers['x-exported-reviews'], '1')
        self.assertEqual(self.client.get(self.base + '/export?format=json').json()['export_scope']['exported_reviews'], 3)
        empty = self.client.get(self.base + '/export?scope=filtered&q=没有命中&format=json').json()
        self.assertEqual(empty['records'], [])

    def test_legacy_mode_retrospective_not_fabricated_and_archiving_reuses_store(self):
        self.create()
        # A legacy sample stays legacy, never queues a paid migration.
        legacy = self.client.post('/api/examples/douyin-38').json()
        self.assertNotIn('analysis_schema', legacy)
        self.assertEqual(self.client.get('/api/tasks/' + legacy['task_id'] + '/retrospective').status_code, 409)
        before = self.client.get(self.base + '/export?format=json').json()['records']
        deleted = self.client.request('DELETE', self.base, json={'version': self.task()['version']})
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(self.client.get(self.base + '/retrospective').status_code, 410)
        self.assertEqual(self.client.post(self.base + '/restore', json={'version': deleted.json()['version']}).status_code, 200)
        self.assertEqual(self.client.get(self.base + '/export?format=json').json()['records'], before)


class NegativeAdapterTests(unittest.TestCase):
    def test_negative_output_budget_is_explicit_does_not_mutate_legacy_configuration(self):
        runner = PilotRunner()
        config = {'max_tokens': 1200}
        runner.load = lambda: (config, 'legacy', {'model': 'stub', 'max_tokens': 1200})
        new_config, _, settings = runner.load_for(SCHEMA)
        self.assertEqual(new_config['max_tokens'], 2800)
        self.assertEqual(settings['max_tokens'], 2800)
        self.assertEqual(config['max_tokens'], 1200)
        self.assertEqual(runner.prepare_for('legacy-v1')['max_tokens'], 1200)
        config['negative_max_tokens'] = 1500
        self.assertEqual(runner.prepare()['max_tokens'], 1500)
        config['negative_max_tokens'] = True
        with self.assertRaises(Problem): runner.prepare()

    def test_old_create_contract_remains_legacy_new_entry_is_explicit(self):
        with tempfile.TemporaryDirectory() as directory:
            runner = PilotRunner()
            runner.load = lambda: ({}, 'old prompt', {'model': 'stub-only'})
            app = create_app(Path(directory), runner, start_worker=False)
            with TestClient(app) as client:
                client.headers['X-CSRF-Token'] = client.get('/api/session').json()['csrf_token']
                imp = client.post('/api/imports/preview', json={'csv_text': 'main_text\n太甜'}).json()['import_id']
                body = {'import_id': imp, 'request_id': 'legacy_contract', 'name': '测试',
                        'product_scope': '虚构', 'dataset_kind': 'synthetic_development'}
                legacy = client.post('/api/tasks', json=body)
                self.assertEqual(legacy.status_code, 202)
                self.assertNotIn('analysis_schema', legacy.json())
                self.assertNotIn('analysis_schema', legacy.json()['settings'])
                # Same request id with a different analysis mode is not idempotent input.
                response = client.post('/api/negative/tasks', json=body)
                self.assertEqual(response.status_code, 409)

    def test_both_transports_use_new_prompt_and_schema_validation_without_network(self):
        review = {'review_id': 'R', 'main_text': '太甜', 'followup_text': ''}
        for protocol in ('responses', 'chat_completions'):
            runner = PilotRunner()
            config = {'api_key': 'fake-unit-only', 'api_format': protocol, 'model': 'stub-only',
                      'max_tokens': 4096, 'json_mode': True, 'stream': False}
            runner.load = lambda: (config, 'legacy prompt', {'model': 'stub-only'})
            settings = runner.prepare()
            self.assertEqual(settings['analysis_schema'], SCHEMA)
            raw = json.dumps(analysis(review), ensure_ascii=False)
            response = ({'status': 'completed', 'output': [{'type': 'message', 'content': [
                         {'type': 'output_text', 'text': raw}]}]} if protocol == 'responses' else
                        {'choices': [{'finish_reason': 'stop', 'message': {'content': raw}}]})
            with patch.object(pilot, 'invoke', return_value=response) as invoke:
                result = runner.analyze(review, {'settings': settings, 'analysis_schema': SCHEMA, 'product_scope': '测试'})
                payload = invoke.call_args.args[1]
                prompt = payload['instructions'] if protocol == 'responses' else payload['messages'][0]['content']
                self.assertIn('不限定四维', prompt)
                self.assertEqual(settings['reply_style'], 'direct-v1')
                self.assertTrue(prompt.endswith(runner.direct_reply_prompt()))
                self.assertEqual(result['analysis']['summary'], '用户对口感不满')
            with patch.object(pilot, 'invoke') as invoke:
                with self.assertRaises(ModelFailure):
                    runner.analyze(review, {'settings': {**settings, 'prompt_sha256': 'changed'}, 'product_scope': '测试'})
                invoke.assert_not_called()


    def test_direct_reply_style_applies_to_reply_only_with_or_without_triage_workflow(self):
        runner = PilotRunner()
        config = {'api_key': 'fake-unit-only', 'api_format': 'chat_completions', 'model': 'stub-only',
                  'max_tokens': 2800, 'json_mode': True, 'stream': False}
        runner.load = lambda: (config, 'legacy prompt', {'model': 'stub-only'})
        output = '很抱歉这次酸奶味偏酸。我们会把您的反馈纳入口味改进参考。'
        response = {'choices': [{'finish_reason': 'stop', 'message': {
            'content': json.dumps({'R': output}, ensure_ascii=False)}}]}
        for workflow in ('', 'complaint-triage-v5'):
            review = {'review_id': 'R', 'main_text': '酸奶味太酸', 'workflow': workflow}
            with self.subTest(workflow=workflow), patch.object(pilot, 'invoke', return_value=response) as invoke:
                replies, _ = runner.generate_replies([review])
                prompt = invoke.call_args.args[1]['messages'][0]['content']
                self.assertTrue(prompt.endswith(runner.direct_reply_prompt()))
                self.assertEqual(replies, {'R': output})

    def test_existing_negative_task_retains_its_frozen_prompt(self):
        runner = PilotRunner()
        runner.load = lambda: ({'max_tokens': 1200}, 'legacy prompt', {'model': 'stub-only'})
        for updated in (False, True):
            with self.subTest(updated=updated):
                _, old_prompt, old_settings = runner.load_for(SCHEMA, updated=updated, direct_reply=False)
                task = {'analysis_schema': SCHEMA, 'settings': old_settings}
                self.assertEqual(runner.prepare_existing(task), old_settings)
                self.assertEqual(runner.load_for_task(task)[1], old_prompt)
                self.assertNotIn('reply_style', old_settings)
                self.assertNotEqual(runner.prepare()['prompt_sha256'], old_settings['prompt_sha256'])


if __name__ == '__main__':
    unittest.main()
