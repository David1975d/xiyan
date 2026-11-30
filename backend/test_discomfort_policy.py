import copy
import unittest
from negative import state, projection, retrospective, effective_analysis, select
from test_negative import analysis

class DiscomfortPolicyTests(unittest.TestCase):
    def row(self,text='我乳糖不耐受，喝了拉肚子'):
        r={'review_id':'body','main_text':text,'followup_text':'','analysis_schema':'negative-v1','execution':'completed'}
        r['analysis']=analysis(r,checked=True,topic='饮用后腹泻')
        r['analysis']['issues'][0].update(attitude='negative',uncertainty='具体原因未知')
        r['analysis']['checks'][0].update(kind='information',missing='饮用量、个人体质及不适原因未知',action='补充饮用量与症状，确认原因')
        return r
    def test_simple_report_ready_without_mutating_original(self):
        r=self.row();before=copy.deepcopy(r)
        self.assertEqual(state(r),'ready')
        self.assertEqual(projection(r)['check_items'],[])
        self.assertEqual(retrospective({'records':[r],'version':1})['categories'][0]['pending_check'],0)
        self.assertIn('关切',effective_analysis(r)['actions'][0]['title'])
        self.assertIn('尚不能确认',effective_analysis(r)['reply_recommendation'])
        self.assertEqual(r,before)
    def test_specific_anomaly_or_promise_stays_pending(self):
        for text in ['饮用后严重腹泻，去了医院','声称无乳糖，喝后拉肚子','同批多人饮用后拉肚子']:
            self.assertEqual(state(self.row(text)),'pending_check')
    def test_expression_business_and_human_outcomes_preserved(self):
        r=self.row();r['analysis']['checks'][0]['kind']='expression'
        self.assertEqual(state(r),'pending_check')
        r=self.row();r['analysis']['checks'][0]['missing']='宣传承诺与实际不符'
        self.assertEqual(state(r),'pending_check')
        r=self.row();r['check_outcomes']={'c1':{'result':'unresolved'}}
        self.assertEqual(state(r),'pending_check')
    def test_routine_gift_details_move_to_followup(self):
        r=self.row();i=copy.deepcopy(r['analysis']['issues'][0]);i.update(issue_id='i2',topic='赠品未收到')
        r['analysis']['issues'].append(i)
        c=copy.deepcopy(r['analysis']['checks'][0]);c.update(check_id='c2',issue_id='i2',missing='赠品发货未知')
        r['analysis']['checks'].append(c)
        self.assertEqual(state(r),'ready')
        self.assertEqual(projection(r)['check_items'],[])
        self.assertTrue(any(c['check_id']=='c2' for c in effective_analysis(r)['followup_checks']))

    def test_pending_kind_filter_and_multiple_reasons(self):
        r=self.row('严重腹泻');r['analysis']['checks'][0]['kind']='information'
        c=copy.deepcopy(r['analysis']['checks'][0]);c.update(check_id='c2',kind='fact')
        r['analysis']['checks'].append(c)
        self.assertEqual(projection(r)['check_kinds'],['information','fact'])
        self.assertEqual(select([r],check_kind='information'),[r])
        self.assertEqual(select([r],check_kind='expression'),[])
        self.assertEqual(projection(self.row())['check_kinds'],[])

    def test_confirmation_without_evidence_input(self):
        from negative import update_outcomes
        r=self.row('严重腹泻')
        r['check_outcomes']=update_outcomes(r,[{'check_id':'c1','result':'confirmed','conclusion':'已确认相关情况'}],'test',1)
        self.assertEqual(state(r),'checked')
        self.assertEqual(r['check_outcomes']['c1']['evidence'],'')
        r['check_outcomes']['c1']['evidence']='历史依据'
        r['check_outcomes']=update_outcomes(r,[{'check_id':'c1','result':'confirmed','conclusion':'更新结论'}],'test',2)
        self.assertEqual(r['check_outcomes']['c1']['evidence'],'历史依据')

    def test_interpretation_review_separate_from_business_investigation(self):
        from negative import update_outcomes
        r=self.row('严重腹泻')
        projected=projection(r)['check_items'][0]
        self.assertEqual(projected['review_scope'],'model_interpretation')
        self.assertIn('模型',projected['review_question'])
        self.assertEqual(projected['followup_action'],r['analysis']['checks'][0]['action'])
        r['check_outcomes']=update_outcomes(r,[{'check_id':'c1','result':'confirmed','conclusion':'模型正确保留原因未知的边界','review_scope':'model_interpretation'}],'test',1)
        self.assertEqual(r['check_outcomes']['c1']['review_scope'],'model_interpretation')
        self.assertEqual(state(r),'checked')

    def test_feedback_keeps_wrong_and_uncertain_and_excludes_stale(self):
        from negative import update_outcomes, review_feedback
        r=self.row('严重腹泻')
        c=copy.deepcopy(r['analysis']['checks'][0]);c.update(check_id='c2')
        r['analysis']['checks'].append(c)
        r['check_outcomes']=update_outcomes(r,[{'check_id':'c1','result':'contradicted','conclusion':'应修正理解','review_scope':'model_interpretation'},
            {'check_id':'c2','result':'unresolved','conclusion':'仍有多义，交后续澄清','review_scope':'model_interpretation'}],'test',1)
        self.assertEqual(state(r),'checked')
        f=review_feedback([r]);self.assertEqual(f['review_counts']['incorrect'],1)
        self.assertEqual(f['item_counts']['unresolved'],1)
        r['analysis']['summary']='修正后的新版本'
        f=review_feedback([r]);self.assertEqual(f['completed_reviews'],0)
        self.assertEqual(f['stale_items'],2)

    def test_contextual_routine_details_not_blocking_but_real_ambiguity_is(self):
        r=self.row('旧包装，盖子有灰')
        r['analysis']['issues'][0].update(topic='包装状态不佳',evidence='旧包装，盖子有灰')
        c=r['analysis']['checks'][0];c.update(kind='expression',evidence='旧包装',missing='旧包装可能是旧版，也可能是显旧')
        self.assertEqual(state(r),'ready')
        self.assertIn('初步理解',effective_analysis(r)['issues'][0]['summary'])
        r=self.row('嗯送了半个月然后包装坏了')
        r['analysis']['issues'][0].update(topic='包装损坏',evidence=r['main_text'])
        r['analysis']['checks'][0].update(kind='expression',missing='句意不清，是配送半个月还是使用半个月')
        self.assertEqual(state(r),'pending_check')
        r=self.row('摇了几下没有摇匀')
        r['analysis']['issues'][0].update(topic='冲调颗粒',evidence=r['main_text'])
        r['analysis']['checks'][0].update(kind='information',missing='缺少水温、粉量与摇匀工具信息')
        self.assertEqual(state(r),'ready')

    def test_triage_distinguishes_subjective_impressions_and_factual_claims(self):
        cases = (
            ('快递好慢，包装真丑，味道差，太贵了，这么点！', 'ready'),
            ('我喝了两次没感觉，喝着像过期果汁一样酸', 'ready'),
            ('太便宜不代表是假货', 'ready'),
            ('宣传很好喝，但我不喜欢', 'ready'),
            ('这款我用着一点效果都没有', 'ready'),
            ('掺了水冲开，味道还是太甜', 'ready'),
            ('此用户未填写评价内容', 'ready'),
            ('东西是假的，不敢用', 'pending_check'),
            ('实际称重低于包装标示', 'pending_check'),
            ('标着净含量500克，实测不到400克', 'pending_check'),
            ('成分和包装上写的不符', 'pending_check'),
            ('这种蛋白粉根本无效', 'pending_check'),
            ('有点怪怪的，而且有点成块', 'pending_check'),
            ('粉不干，调水后有小颗粒', 'pending_check'),
        )
        for text, expected in cases:
            with self.subTest(text=text):
                r = self.row(text)
                r['analysis'] = analysis(r)
                before = copy.deepcopy(r)
                self.assertEqual(state(r), expected)
                self.assertEqual(r, before)
                if expected == 'pending_check':
                    item = projection(r)['check_items'][0]
                    self.assertEqual(item['kind'], 'fact')
                    self.assertIn(item['evidence'], text)

    def test_actual_ambiguity_stays_pending_but_placeholder_does_not(self):
        r = self.row('这个不对，那个也不行')
        r['analysis']['issues'][0]['attitude'] = 'unclear'
        r['analysis']['checks'][0].update(kind='expression', missing='所指对象和具体问题无法判断')
        self.assertEqual(projection(r)['check_kinds'], ['expression'])
        clear = self.row('这款味道真差！')
        clear['analysis'] = analysis(clear, checked=True, topic='口味差')
        clear['analysis']['checks'][0].update(kind='information', missing='没写具体为什么不喜欢')
        self.assertEqual(state(clear), 'ready')
        r['main_text'] = '此用户未填写评价内容'
        r['analysis']['checks'][0]['evidence'] = r['main_text']
        r['analysis']['issues'][0]['evidence'] = r['main_text']
        self.assertEqual(state(r), 'ready')

    def test_original_full_reply_restored_and_human_save_preserved(self):
        from negative import reply
        r=self.row()
        r['main_text']='口味偏甜'
        original='原分析的完整回复，包含具体问题及后续沟通内容。'
        r['analysis']['reply_recommendation']=original
        self.assertEqual(reply(r)['text'],original)
        self.assertEqual(reply(r)['source'],'模型推荐')
        r['reply_text']='用户已编辑的回复'
        self.assertEqual(reply(r)['text'],'用户已编辑的回复')
        self.assertEqual(reply(r)['recommendation'],original)

    def test_diarrhea_reply_suggests_pausing_without_diagnosis(self):
        from negative import reply
        r=self.row('喝完拉肚子')
        from negative import DIARRHEA_REPLY_TEMPLATE
        self.assertEqual(reply(r)['text'], DIARRHEA_REPLY_TEMPLATE.replace('同时，也非常感谢您对产品外观和口感的认可。', ''))
        self.assertNotIn('批次',reply(r)['text'])
        self.assertNotIn('质量没有问题',reply(r)['text'])
        r['reply_text']='人工回复'
        self.assertEqual(reply(r)['text'],'人工回复')
