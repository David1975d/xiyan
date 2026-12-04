"""Business-level retrospective categories over existing evidence, not new analysis."""
GROUPS = {
    'experience': ('口味与使用体验',
        '按反馈涉及的口味、规格和使用条件整理差异，核对产品说明后提供针对性处理。',
        '将重复出现的体验问题交给产品与运营，明确要调整的说明、使用指引或后续验证。'),
    'quality': ('品质与安全疑虑',
        '核对相关批次、包装日期和可用材料；不适及真伪质疑交由相应人员核查，不直接认定成因。',
        '汇总核查结果和仍缺的材料，明确对客说明与适用售后路径，避免用统一致谢回复带过。'),
    'promise': ('价格与商品承诺',
        '核对下单时商品页、活动约定和订单，明确价格、规格或赠品承诺与实收是否一致。',
        '将反复发生的预期落差落实到告知位置与履约检查，核实后按适用规则提出处理方案。'),
    'service': ('配送与售后服务',
        '对照订单、签收和沟通记录定位配送或售后环节，明确仓配或客服的跟进事项。',
        '记录当前处理进展与下一步负责人；已完成的补发、退款等不重复列为未解决问题。'),
    'other': ('综合反馈与信息缺口',
        '先区分笼统评价、缺失内容和具体诉求；确有信息缺口时，再补齐对象或上下文。',
        '将可明确的反馈归入已有问题，信息不足的保留边界；不能仅因标签未匹配就要求人工核查。'),
}


def classify(topic, item):
    """Topic-first rules keep taste metaphors separate from actual expiry allegations.

    Only the current issue is consulted, never other issues or the full review.
    Unknown labels stay in the fifth group instead of being forced into a claim.
    """
    def match(value):
        def has(*words): return any(w in value for w in words)
        if has('腹泻','拉肚子','身体不适','饮用不适','饮后不适','饮用后不适','喝后不适',
               '过敏','膝盖','肚子疼','胃痛','胃疼','头晕','恶心','胃炎','肠胃','上卫生间'):
            return 'quality', '身体不适自述'
        if has('保质期','临期','过期','有效期','变质','发霉','异物','库存时间'):
            return 'quality', '保质期与品质异常疑虑'
        if has('真伪','真假','假货','成分','质量','品质','品控','安全','蛋白含量','有灰','封口'):
            return 'quality', '品质与真实性质疑'
        if has('赠品','礼品','试用装','体验装','杯子','配件'):
            return 'promise', '赠品与配件事项'
        if has('价格','优惠','价保','贵','性价比','划算','促销','活动差价'):
            return 'promise', '价格与优惠落差'
        if has('规格','净含量','缺斤','分量','宣传','承诺','告知','标示','标识'):
            return 'promise', '规格与商品告知'
        if has('客服','售后','退款','退货','换货','投诉','沟通'):
            return 'service', '客服与售后处理'
        if has('包装','运输','物流','快递','配送','发货','破损','错发','漏发','补发','签收'):
            return 'service', '配送与到货情况'
        if has('冲调','冲泡','溶解','结块','颗粒','气泡','泡沫','摇不','融化'):
            return 'experience', '冲调表现'
        if has('口味','口感','味道','风味','甜','酸','腥','难喝','好喝','香味'):
            return 'experience', '口味与口感'
        if has('效果','增肌','增重','体验','使用感受'):
            return 'experience', '使用体验与效果预期'
        return None
    return match(topic) or match(item['summary']) or match(item['object']) or ('other', '综合评价与信息缺口')



def action_suggestions(cores, evidence):
    """Evidence-selected operational proposals; never assert unverified causes."""
    plans = {
        '真伪、验码与密封核验': ('整理与质疑逐项对应的核验材料', '按评论线索分别核对：缺码或扫码失败查官方验证入口及该规格的编码规则；包装差异查品牌方的版本资料和货源凭证；疑似开封核对封口标准、到货照片与订单。运营把可共享的证据和受理入口交给客服，异常件单独登记。', '逐条记录对应材料、尚缺信息和处理结果。'),
        '口味与口感': ('把口味差异落实到具体SKU', '将负面口感按口味和规格整理，区分偏甜、偏酸、异味与单纯不合口味。下一步在商品页补充可验证的风味描述和甜度预期；若同一口味反复出现相似反馈，再安排同批次留样对照，不能仅凭比喻认定变质。', '跟踪同口味相似投诉是否重复出现，以及风味说明调整后是否仍存在预期落差。'),
        '冲调表现': ('把冲调问题转成可复现的使用测试', '对气泡、颗粒、结块分别记录水温、粉水比例、摇匀方式与静置时间；依照该产品说明复现，再判断是指引缺失还是需要进一步排查。商品页和包装应优先补齐用户实际卡住的操作步骤，不能用热水是否凝结直接判断真假。', '保留复现条件与结果，比较补充指引后相同问题的反馈变化。'),
        '使用体验与效果预期': ('收紧效果承诺，说明适用条件', '将“没有效果”和一般体验不佳分开；对效果反馈补齐使用时长、用量与预期目标，核对页面是否给出过强暗示。下一步修改无法被现有资料支持的效果描述，明确观察条件，避免向单个用户保证增肌或增重结果。', '检查效果相关投诉的具体落差及页面承诺是否一致，而非只统计差评减少。'),
        '身体不适自述': ('建立不适反馈的专项跟进记录', '将饮用后不适作为需要认真处理的用户自述，分别记录具体产品、批次、饮用量、发生时间及后续情况；为客服提供统一的信息收集项和适用售后转接路径。下一步关注是否集中于同一SKU或批次，并交由相应人员判断；不能直接归因为产品质量、乳糖不耐受或其他食物。', '跟踪资料补齐与跟进完成情况；出现同批次重复反馈时及时升级排查，尚未确认的成因持续保留边界。'),
        '品质与真实性质疑': ('用可核验材料回应品质信任问题', '将感官差异、包装状态和用户自行鉴定得出的结论分开，逐项核对来源、批次及已有检测或溯源材料。下一步为商品页与客服整理可核验的证明入口及异常受理流程；体验装与正装比较须核对是否同款、同配方和同条件，不能直接接受或否定用户的鉴定。', '检查每项质疑是否获得对应材料及后续处理，避免只发送笼统的正品保证。'),
        '保质期与品质异常疑虑': ('让日期与异常状态在购买前后都可核对', '分别核对生产日期、剩余保质期、下单时告知和储存包装情况；“临期”“像过期”与确认过期不能混为一谈。下一步检查临期信息是否在选择规格和下单前清晰展示，并对确有受潮、异物等异常线索建立批次与仓储排查记录。', '追踪日期告知争议是否重复、相关批次排查及适用售后是否闭环。'),
        '赠品与配件事项': ('把赠品承诺纳入订单履约', '区分承诺未兑现、配件缺失、赠品品质疑虑与单纯不符合预期；对照下单时活动规则和实际发货清单处理。下一步将赠品名称、数量、资格条件及是否分开发货明确展示，并加入拣货复核；赠品虽非正装，也会影响用户对整单价值与商家可信度的判断。', '跟踪赠品漏发和承诺争议的重复情况、补发完成情况；不推断用户是因为贪便宜才给差评。'),
        '价格与优惠落差': ('降低优惠与规格比较中的预期落差', '区分价格主观偏高、优惠无法使用和活动承诺未兑现，按下单时间、规格及适用条件核对。下一步在活动入口说明门槛、叠加和有效期，提供相同规格下的可比价格信息；只有核实适用规则后才提出价保或其他处理方案。', '关注同一优惠规则是否持续引发争议，以及客服是否能一次解释清楚差价来源。'),
        '规格与商品告知': ('把关键购买条件提前说明', '对照评论中的疑问检查规格、配方、使用说明和购买页描述是否一致；先解决用户实际误解的字段。下一步将影响选择的条件放在规格选择附近，避免仅在长详情页末尾展示；需要补充的承诺须以现有商品资料为依据。', '用后续咨询与同类投诉检查信息是否更容易找到和理解。'),
        '客服与售后处理': ('把售后从答复推进到结果', '按评论涉及的争议整理联系记录、已承诺事项和当前进展，区分未回应、解释不清与承诺未执行。下一步为每个未解决事项明确跟进人和下一次反馈节点；已完成的退款或补发保留结果，避免反复要求用户重述问题。', '跟踪未解决事项的关闭、重复联系和承诺兑现情况，不能用已回复代替已解决。'),
        '配送与到货情况': ('定位仓配交接中的具体断点', '将未收到、漏件、破损、送达位置不符分别对照出库清单、物流与签收记录处理。下一步按已核实的断点调整拣货核对、包装保护或配送说明，并将补发等事项落实到跟进人；不能仅凭单条评论认定仓库或快递责任。', '跟踪相同断点是否复发、补发是否实际收到，已解决记录不再计为未处理。'),
        '综合评价与信息缺口': ('只为必要的判断补充信息', '笼统不满可保留为整体体验信号；正文缺失或对象不明时，先判断补充信息是否会改变处理方案，再提出具体问题。下一步把能明确的诉求归入已有问题；对无法落实到产品事实的意见，不强行生成根因、质量结论或整改承诺。', '观察补充信息后有多少反馈形成可执行事项，避免只增加人工核查数量。'),
    }
    result=[]
    for core in cores:
        name=core['problem']; title, change, measure=plans[name]
        examples=[]
        for item in evidence:
            if item['core_problem'] == name and item['fine_topic'] not in examples:
                examples.append(item['fine_topic'])
        observed='、'.join(examples[:3]) or name
        result.append({'title':title,
            'detail':f'本批{core["mentioned"]}条评论涉及{name}，具体包括{observed}。'+change+'后续验证：'+measure,
            'review_ids':core['review_ids']})
    return result


def aggregate(topics, *, prioritize=True):
    buckets = {}
    for topic in topics:
        for item in topic['evidence']:
            # Local praise remains in detailed evidence, never becomes a core complaint.
            if item['attitude'] == 'positive':
                continue
            if (item['attitude'] == 'descriptive' and not item['checks'] and
                    any(word in topic['topic'] for word in ('尚未试用','尚未开封','评价真实性说明'))):
                continue
            key, core = classify(topic['topic'], item)
            if prioritize and core != '身体不适自述' and any(word in topic['topic'] for word in (
                    '真伪', '真假', '假货', '假粉', '防伪码', '无法扫描', '扫码失败',
                    '封膜', '密封', '封口', '疑似拆封', '疑似开封')):
                key, core = 'quality', '真伪、验码与密封核验'
            bucket = buckets.setdefault(key, {'category_id': key, 'title': GROUPS[key][0],
                'review_ids': set(), 'negative_ids': set(), 'pending_ids': set(), 'checked_ids': set(),
                'core': {}, 'evidence': [], 'fine_topics': set(), 'manual_actions': {}})
            rid = item['review_id']
            bucket['review_ids'].add(rid)
            bucket['fine_topics'].add(topic['topic'])
            if topic.get('action_record'):
                bucket['manual_actions'][topic['topic_id']] = {'topic': topic['topic'], **topic['action_record']}
            bucket['core'].setdefault(core, set()).add(rid)
            if item['attitude'] == 'negative': bucket['negative_ids'].add(rid)
            checks = item['checks']
            if any(not c['closed'] for c in checks): bucket['pending_ids'].add(rid)
            elif checks: bucket['checked_ids'].add(rid)
            bucket['evidence'].append({**item, 'fine_topic': topic['topic'], 'core_problem': core})
    result = []
    verification = '真伪、验码与密封核验'
    highest_core_count = max((len(ids) for key, bucket in buckets.items() if key != 'other'
                              for ids in bucket['core'].values()), default=0)
    for key, bucket in buckets.items():
        cores = sorted([{'problem': name, 'mentioned': len(ids), 'review_ids': sorted(ids)}
                        for name, ids in bucket['core'].items()], key=lambda c: (-c['mentioned'], c['problem']))
        verification_count = len(bucket['core'].get(verification, ()))
        needs_priority = verification_count >= 3 and 2 * verification_count >= highest_core_count
        if not prioritize:
            needs_priority = key == 'quality' and bool(bucket['negative_ids'] or bucket['pending_ids'])
        if prioritize and needs_priority:
            cores.sort(key=lambda c: c['problem'] != verification)
        names = '、'.join(c['problem'] for c in cores[:3])
        result.append({'category_id': key, 'title': bucket['title'], 'mentioned': len(bucket['review_ids']),
            'negative': len(bucket['negative_ids']), 'pending_check': len(bucket['pending_ids']),
            'checked': len(bucket['checked_ids'] - bucket['pending_ids']),
            'review_ids': sorted(bucket['review_ids']), 'core_problems': cores,
            'summary': f'本批{len(bucket["review_ids"])}条评论涉及{names}，其中{len(bucket["pending_ids"])}条仍有相关待核查事项。',
            'priority': 'check_first' if needs_priority else 'review',
            'action_suggestions': action_suggestions(cores, bucket['evidence']),
            'fine_topics': sorted(bucket['fine_topics']), 'evidence': bucket['evidence'],
            'manual_actions': list(bucket['manual_actions'].values())})
    result.sort(key=lambda c: ((prioritize and c['category_id'] == 'other'), c['priority'] != 'check_first',
                               -c['negative'], -c['mentioned'], c['category_id']))
    return result


def rank_against_peers(report, peers):
    # Pooled comparison counts each analyzed review once per category or core problem.
    total = sum(peer['analyzed_reviews'] for peer in peers)
    if len(peers) < 2 or not total or not report['analyzed_reviews']:
        return
    report['comparison_batches'] = len(peers)
    current_total = report['analyzed_reviews']
    peer_counts = {}
    for peer in peers:
        for category in peer['categories']:
            category_id = category['category_id']
            key = (category_id, None)
            peer_counts[key] = peer_counts.get(key, 0) + category['negative']
            for core in category['core_problems']:
                key = (category_id, core['problem'])
                peer_counts[key] = peer_counts.get(key, 0) + core['mentioned']

    def difference(count, baseline):
        return count / current_total - baseline / total

    for category in report['categories']:
        category_id = category['category_id']
        if category_id == 'other':
            continue
        signals = [(category['negative'], None),
                   *((core['mentioned'], core['problem']) for core in category['core_problems'])]
        count, problem = max(signals, key=lambda s: difference(
            s[0], peer_counts.get((category_id, s[1]), 0)) if s[0] >= 3 else -1)
        baseline = peer_counts.get((category_id, problem), 0)
        excess = difference(count, baseline)
        if count >= 3 and 20 * (count * total - baseline * current_total) >= current_total * total:
            label = problem or category['title']
            category['comparison'] = {
                'excess': excess,
                'summary': (f'{label}在本批有{count}条，占{count/current_total:.0%}；'
                            f'其余{len(peers)}批合计占{baseline/total:.0%}。'),
            }

    report['categories'].sort(key=lambda c: (
        c['category_id'] == 'other', -c.get('comparison', {}).get('excess', 0),
        -c['negative'], -c['mentioned'], c['category_id']))
