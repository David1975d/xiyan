import copy
import unittest
from negative import retrospective, report_markdown, SCHEMA, select, statistics
from retrospective_groups import aggregate
from test_negative import analysis


def record(rid, topic, attitude='negative', original='虚构体验反馈'):
    r={'review_id':rid,'main_text':original,'followup_text':'','analysis_schema':SCHEMA,
       'execution':'completed','check_outcomes':{}}
    r['analysis']=analysis(r,topic=topic)
    r['analysis']['issues'][0]['summary']=topic
    r['analysis']['issues'][0]['attitude']=attitude
    return r


class RetrospectiveGroupTests(unittest.TestCase):
    def test_many_labels_become_no_more_than_five_groups_without_dropping_evidence(self):
        topics=['口味太甜','甜度过高','香味浓','气泡多','冲调结块','腹泻','保质期短','真假质疑',
                '价格贵','赠品未兑现','规格不符','客服态度差','包装破损','配送慢','不明确的意见']
        task={'records':[record(str(i),t) for i,t in enumerate(topics)],'version':1,'task_id':'test'}
        report=retrospective(task)
        self.assertEqual(len(report['topics']),15)
        self.assertEqual(len(report['categories']),5)
        covered={rid for c in report['categories'] for rid in c['review_ids']}
        self.assertEqual(len(covered),15)
        self.assertTrue(all(c['action_suggestions'] for c in report['categories']))
        self.assertEqual(report['categories'][0]['category_id'],'quality')
        markdown=report_markdown(task,report)
        self.assertIn('行动建议',markdown)
        self.assertEqual(markdown.count('\n## '),6)  # five categories plus evidence boundary

    def test_actions_follow_actual_problems_and_keep_evidence_links(self):
        gift=retrospective({'records':[record('gift','赠品未兑现')],'version':1})['categories'][0]
        price=retrospective({'records':[record('price','优惠无法使用')],'version':1})['categories'][0]
        self.assertNotEqual(gift['action_suggestions'],price['action_suggestions'])
        action=gift['action_suggestions'][0]
        self.assertIn('赠品未兑现',action['detail'])
        self.assertIn('拣货复核',action['detail'])
        self.assertEqual(action['review_ids'],['gift'])
        self.assertNotIn('先核实',action['title'])
        self.assertIn('后续验证',action['detail'])

    def test_overview_categories_filter_exact_report_members_and_combine_search(self):
        rows=[record('taste','口味不满',original='香草太甜'),record('gift','赠品未兑现'),record('safety','身体不适')]
        stats=statistics(rows)
        self.assertEqual(len(stats['categories']),3)
        for category in stats['categories']:
            selected=select(rows,topic='category:'+category['category_id'])
            self.assertEqual({r['review_id'] for r in selected},set(category['review_ids']))
        self.assertEqual([r['review_id'] for r in select(rows,'香草',topic='category:experience')],['taste'])
        self.assertEqual(select(rows,topic='category:unknown'),[])
        self.assertEqual([r['review_id'] for r in select(rows,topic='赠品未兑现')],['gift'])

    def test_report_review_entries_follow_batch_order_and_deduplicate(self):
        r=record('z-first','口味不满')
        second=copy.deepcopy(r['analysis']['issues'][0]);second.update(issue_id='i2',topic='甜度过高')
        r['analysis']['issues'].append(second)
        report=retrospective({'records':[r,record('a-second','口味不满')],'version':1})
        entries=report['categories'][0]['reviews']
        self.assertEqual([(e['review_id'],e['sequence']) for e in entries],[('z-first',1),('a-second',2)])
        self.assertEqual(entries[0]['problem_tags'],['口味不满','甜度过高'])

    def test_one_review_multiple_issues_count_once_within_each_category(self):
        r=record('one','口味太甜')
        second=copy.deepcopy(r['analysis']['issues'][0]);second.update(issue_id='i2',topic='甜度偏高')
        third=copy.deepcopy(second);third.update(issue_id='i3',topic='气泡多')
        r['analysis']['issues'] += [second,third]
        report=retrospective({'records':[r],'version':1})
        category=report['categories'][0]
        self.assertEqual(category['mentioned'],1)
        self.assertEqual(len(category['evidence']),3)
        counts={c['problem']:c['mentioned'] for c in category['core_problems']}
        self.assertEqual(counts,{'口味与口感':1,'冲调表现':1})

    def test_singleton_quality_is_retained_and_local_praise_is_not_a_complaint(self):
        rows=[record(str(i),'口味太甜') for i in range(10)]
        rows += [record('safety','身体不适'), record('praise','快递速度','positive')]
        report=retrospective({'records':rows,'version':1})
        self.assertEqual([c['category_id'] for c in report['categories']],['quality','experience'])
        self.assertEqual(report['categories'][0]['mentioned'],1)
        self.assertEqual(report['categories'][0]['priority'],'check_first')
        self.assertTrue(any(t['topic']=='快递速度' for t in report['topics']))

    def test_taste_metaphor_does_not_become_expiry_fact_and_gift_promise_is_separate(self):
        rows=[record('taste','酸奶味难喝',original='像过期果汁一样酸'),
              record('gift','赠品承诺未兑现'),record('expiry','保质期短')]
        report=retrospective({'records':rows,'version':1})
        by_id={c['category_id']:c for c in report['categories']}
        self.assertEqual(by_id['experience']['review_ids'],['taste'])
        self.assertEqual(by_id['quality']['review_ids'],['expiry'])
        self.assertEqual(by_id['promise']['review_ids'],['gift'])

    def test_category_pending_wins_and_manual_actions_survive_grouping(self):
        item={'review_id':'r','issue_id':'i1','object':'正装','summary':'口味偏甜','stage':'main',
              'evidence':'太甜','attitude':'negative','progress':'','checks':[{'closed':True}]}
        topic={'topic_id':'topic','topic':'口味太甜','evidence':[item,{**item,'issue_id':'i2','checks':[{'closed':False}]}],
               'action_record':{'owner_name':'合成测试','action':'核对说明','status':'planned','stale':False}}
        grouped=aggregate([topic])[0]
        self.assertEqual((grouped['mentioned'],grouped['pending_check'],grouped['checked']),(1,1,0))
        self.assertEqual(grouped['manual_actions'][0]['action'],'核对说明')

    def test_price_wordplay_and_untried_context_are_not_safety_complaints(self):
        rows=[record('price','价格太贵买得心疼'),record('unused','尚未试用','descriptive')]
        report=retrospective({'records':rows,'version':1})
        self.assertEqual([c['category_id'] for c in report['categories']],['promise'])
        self.assertEqual(report['categories'][0]['review_ids'],['price'])


if __name__=='__main__':unittest.main()
