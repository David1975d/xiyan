"""Versioned complaint understanding and deterministic retrospective projection.

Uses the existing task JSON, audit log and model transport; no new database or worker.
Evidence validation establishes provenance, not truth or semantic correctness.
"""
import copy
import csv
import hashlib
import io
import json
import re

SCHEMA = 'negative-v1'
STATES = {'ready': '可直接处理', 'pending_check': '待复核', 'checked': '已复核'}
KINDS = ('expression', 'information', 'fact')
RESULTS = ('open', 'confirmed', 'contradicted', 'unresolved')
MAX_MODEL_CHECKS = 12
MAX_REVIEW_CHECKS = MAX_MODEL_CHECKS + 12  # At most one extra policy check per issue.


def fail(message):
    from domain import Problem
    raise Problem(422, 'invalid_negative_analysis', message)


def text(value, name, limit=500, empty=False):
    if not isinstance(value, str) or len(value) > limit or (not empty and not value.strip()):
        fail(f'{name}须为有效文字，最多{limit}字。')
    return value.strip()


def exact_keys(value, allowed, required):
    if not isinstance(value, dict) or set(value) - set(allowed) or set(required) - set(value):
        fail('分析字段缺失或包含未定义字段。')


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,80}', value):
        fail('问题或核查编号须为80字符以内的字母、数字、下划线或短横线。')
    return value


def quoted(item, review):
    stage = item.get('stage')
    evidence = item.get('evidence')
    original = review.get('main_text' if stage == 'main' else 'followup_text', '')
    if stage not in ('main', 'followup') or not isinstance(evidence, str) or not evidence.strip() or evidence not in original:
        fail('每个问题和核查项须逐字引用对应初评或追评中的连续原文。')
    return stage, evidence


def validate_analysis(value, review):
    """Strict model/human structure. Human check outcomes are never model-controlled."""
    fields = ('review_id', 'summary', 'handling_hint', 'issues', 'checks', 'actions', 'reply_recommendation')
    exact_keys(value, fields, fields)
    if value['review_id'] != review['review_id']:
        fail('评价编号不匹配。')
    out = {'review_id': value['review_id'],
           'summary': text(value['summary'], '问题概括', 250),
           'handling_hint': text(value['handling_hint'], '处理提示', 250)}
    if not isinstance(value['issues'], list) or not 1 <= len(value['issues']) <= 12:
        fail('整条分析须包含1至12个有依据的问题或反馈项。')
    issues, ids = [], set()
    for raw in value['issues']:
        fields = ('issue_id', 'object', 'summary', 'topic', 'attitude', 'evidence', 'stage',
                  'user_claim', 'request', 'progress', 'uncertainty')
        exact_keys(raw, fields, fields)
        item = {'issue_id': identifier(raw['issue_id'])}
        if item['issue_id'] in ids:
            fail('问题编号重复。')
        ids.add(item['issue_id'])
        for key in ('object', 'summary', 'topic', 'user_claim', 'request', 'progress', 'uncertainty'):
            item[key] = text(raw[key], key, 60 if key in ('object', 'topic') else 500,
                             empty=key in ('user_claim', 'request', 'progress', 'uncertainty'))
        if raw['attitude'] not in ('negative', 'positive', 'descriptive', 'unclear'):
            fail('问题态度无效。')
        item['attitude'] = raw['attitude']
        item['stage'], item['evidence'] = quoted(raw, review)
        issues.append(item)
    if not isinstance(value['checks'], list) or len(value['checks']) > MAX_MODEL_CHECKS:
        fail('核查项最多12项。')
    checks, check_ids = [], set()
    for raw in value['checks']:
        fields = ('check_id', 'issue_id', 'kind', 'evidence', 'stage', 'missing', 'action', 'impact')
        exact_keys(raw, fields, fields)
        cid = identifier(raw['check_id'])
        if cid in check_ids or raw['issue_id'] not in ids or raw['kind'] not in KINDS:
            fail('核查编号重复、关联问题不存在或核查原因无效。')
        check_ids.add(cid)
        item = {'check_id': cid, 'issue_id': raw['issue_id'], 'kind': raw['kind']}
        item['stage'], item['evidence'] = quoted(raw, review)
        for key in ('missing', 'action', 'impact'):
            item[key] = text(raw[key], key)
        checks.append(item)
    # Do not let unstructured uncertainty silently become a ready result.
    linked = {c['issue_id'] for c in checks}
    if any((i['uncertainty'] or i['attitude'] == 'unclear') and i['issue_id'] not in linked for i in issues):
        fail('影响理解的不确定性须关联具体核查项。')
    actions = value['actions']
    if not isinstance(actions, list) or not 1 <= len(actions) <= 12:
        fail('须提供1至12个处理动作。')
    clean_actions = []
    for action in actions:
        exact_keys(action, ('issue_id', 'title', 'detail'), ('issue_id', 'title', 'detail'))
        if action['issue_id'] not in ids:
            fail('处理动作须关联已有问题。')
        clean_actions.append({'issue_id': action['issue_id'], 'title': text(action['title'], '动作标题', 100),
                              'detail': text(action['detail'], '动作说明', 800)})
    out.update(issues=issues, checks=checks, actions=clean_actions,
               reply_recommendation=text(value['reply_recommendation'], '回复推荐', 2000))
    return out


def is_negative(record):
    return record.get('analysis_schema') == SCHEMA


def analysis_basis(record):
    return hashlib.sha256(json.dumps(record.get('analysis'), ensure_ascii=False,
                                     sort_keys=True).encode()).hexdigest()


def check_closed(check, outcomes, basis):
    outcome = outcomes.get(check['check_id'], {})
    return (outcome.get('analysis_basis') == basis and
            outcome.get('result') != 'open' and bool(outcome.get('conclusion')) and
            (outcome.get('result') in ('confirmed', 'contradicted') or
             (outcome.get('result') == 'unresolved' and
              (outcome.get('review_scope') == 'model_interpretation' or
               (outcome.get('boundary_accepted') is True and bool(outcome.get('handling_boundary')))))))


CHECK_POLICY = 'complaint-triage-v3'

PLACEHOLDER = re.compile(r'(?:此|该)?用户未填写(?:评价|评论)(?:内容)?[。！!\s]*')
CLEAR_EXPERIENCE = re.compile(
    r'不好喝|太甜|太苦|太酸|难以下咽|太贵|真贵|不便宜|性价比(?:低|不高)'
    r'|(?:物流|快递|配送).{0,8}(?:慢|快|差)|(?:口味|味道|口感).{0,8}(?:不好|太.{1,4}|一般|不喜欢|差)'
    r'|(?:外包装|包裹|包装).{0,10}(?:丑|破|差|一般|很旧|不严|不满意)'
    r'|(?:感觉|觉得|看起来).{0,5}(?:分量|份量|量).{0,6}少'
    r'|(?:分量|份量).{0,8}(?:太少|偏少)|这么(?:点|少)'
)
MEANING_GAP = re.compile(r'指代|句意|时长表述|所指对象|多种解释|(?:无法|不能|不确定).{0,8}(?:含义|诉求|对象|态度)')



def optional_discomfort_checks(record):
    """Only clear, ordinary self-reports; retain expression and concrete anomaly checks."""
    a=record.get('analysis') or {}
    original=record.get('main_text','')+' '+record.get('followup_text','')
    # Concrete escalation clues or an explicit product promise retain business checks.
    if re.search(r'严重|剧烈|持续|加重|就医|医院|住院|便血|出血|发霉|异物|变质|封口|破损|同批|多人|无乳糖|零乳糖|不含乳糖|承诺|保证', original):
        return set()
    issues={i['issue_id']:i for i in a.get('issues',[])}
    optional=set()
    for c in a.get('checks',[]):
        issue=issues[c['issue_id']]
        evidence=issue['evidence']+' '+issue['topic']
        if c['kind']=='expression' or issue['attitude']=='unclear':continue
        if c['check_id'] in record.get('check_outcomes',{}):continue
        if not re.search(r'乳糖不耐受|腹泻|拉肚子|饮用.{0,5}不适|喝.{0,5}不适',evidence):continue
        # Suppress only routine intake/individual constitution/causality questions.
        concern=c['missing']+' '+c['action']
        if re.search(r'赠品|日期|临期|发货|退款|赔偿|宣传|承诺|检测|批次异常',concern):continue
        if re.search(r'乳糖|体质|不耐受|原因|因果|关联|饮用|冲调|用量|不适|症状|腹泻',concern):optional.add(c['check_id'])
    return optional


def routine_followup_checks(record):
    """Demote routine service-detail gaps; preserve material meaning alternatives."""
    a=record.get('analysis') or {};issues={i['issue_id']:i for i in a.get('issues',[])}
    original=record.get('main_text','')+' '+record.get('followup_text','')
    optional=set()
    for c in a.get('checks',[]):
        if c['check_id'] in record.get('check_outcomes',{}):continue
        issue=issues[c['issue_id']];missing=c['missing']
        if (record.get('workflow') == UPDATED_WORKFLOW and c['kind'] == 'information'
                and re.search(r'结(?:成)?块', c['evidence']) and re.search(r'开封|原包装', missing)
                and re.search(r'分装|便携', missing)):
            continue
        if (record.get('workflow') == UPDATED_WORKFLOW and c['kind'] == 'information'
                and re.search(r'若[^；。]+[；。]\s*若', c['impact'])
                and re.search(r'首次|哪[一款个批]|是否|时点|何时|开始|出现在哪', missing)):
            # Keep a concrete missing fact when its two answers lead to different handling.
            continue
        # A request for generic details does not block an otherwise clear personal reaction.
        if (c['kind'] == 'information' and CLEAR_EXPERIENCE.search(c['evidence'])
                and not MEANING_GAP.search(missing)):
            optional.add(c['check_id'])
            continue
        # Preserve actual ambiguity, cross-object reasoning and known high-risk comparisons.
        if issue['attitude']=='unclear':continue
        if re.search(r'跑了?[一二三四五六七八九十0-9]+趟卫生间', c['evidence']) and not re.search(
                r'严重|剧烈|持续加重|就医|住院|便血|出血', original):
            optional.add(c['check_id'])
            continue
        if re.search(r'热水|开水|100度',original) and re.search(r'真假|真的|假货|凝结',original):continue
        if re.search(r'融水|提神|草莓|上卫生间|跑.{0,4}趟',c['evidence']):continue
        if re.search(r'指代|句意|时长表述|所指对象|多种解释',missing):continue
        if re.search(r'腹泻|拉肚子|不适|胃炎|膝盖',issue['topic']):
            if c['kind']=='expression':continue
            if re.search(r'腹泻.{0,3}尿频|不清楚.{0,8}指|指代|哪[个种]',missing):continue
            if re.search(r'严重|剧烈|持续加重|就医|住院|便血|出血|无乳糖|零乳糖|不含乳糖|同批|多人',original):continue
            if re.search(r'发生时间|用量|原因|因果|饮用时间|持续情况|个人体质',missing):
                optional.add(c['check_id'])
            continue
        if c['kind']=='expression':
            if '旧包装' in c['evidence'] or ('一般' in c['evidence'] and '具体' in missing):
                optional.add(c['check_id'])
            elif re.search(r'少了?40',c['evidence']) and re.search(r'300.?40|优惠|活动',original):
                optional.add(c['check_id'])
            continue
        if re.search(r'实际指代|无法确定.{0,12}(含义|表达)|无法区分.{0,12}(对象|态度)',missing):continue
        if re.search(r'订单|发货|出库|拣货|物流|签收|赠品|活动|优惠|包装|版本|生产日期|保质期|到期|批次|净含量|规格|来源|真伪|用量|水量|水温|粉量|工具|冲调|保存|结块|颗粒|怪味|具体表现|具体效果|作用|使用时长',missing):
            optional.add(c['check_id'])
    return optional


UPDATED_WORKFLOW = 'complaint-triage-v5'
AUTHENTICITY_CLAIM = re.compile(
    r'(?<!像)(?<!不像)(?<!不是)(?<!并非)(?<!代表)假货|(?:是|疑似|怀疑|买到)(?:了)?假的|假的[吧吗]|^假的[。！!？?]*$'
)
HEALTH_ESCALATION = re.compile(r'胃炎|肠炎|中毒|便血|住院|就医|去了医院')
ROUTINE_LACTOSE = re.compile(r'乳糖不耐受|腹泻|拉肚子')


def updated_review_checks(record, issues, checks, optional):
    for stage, field in (('main', 'main_text'), ('followup', 'followup_text')):
        original = record.get(field) or ''
        for pattern, key, reason, action in (
            (AUTHENTICITY_CLAIM, 'authenticity', '评价质疑商品真伪。', '客服核对所购规格及可用的溯源资料。'),
            (HEALTH_ESCALATION, 'health', '评价提到需要进一步跟进的健康情况。', '转客服跟进用户描述和现有售后记录。'),
        ):
            sentences = re.split(r'[，,。！？；\n]+', original)
            evidence = next((part.strip() for part in sentences
                             if pattern.search(part) and not re.search(r'不像|不是(?:假货|假的)|不代表|并非(?:假货|假的)|像假货|没有(?:胃炎|肠炎|便血|就医|住院)', part)), '')
            if not evidence or not issues:
                continue
            issue = next((i for i in issues if i['stage'] == stage and pattern.search(i['evidence'])), issues[0])
            existing = next((c for c in checks if c['stage'] == stage and c['kind'] == 'fact'
                             and pattern.search(c['evidence'])), None)
            if existing:
                optional.discard(existing['check_id'])
                continue
            identifier = f'workflow_{key}_{stage}'
            if any(c['check_id'] == identifier for c in checks):
                continue
            checks.append(dict(check_id=identifier, issue_id=issue['issue_id'], kind='fact',
                               stage=stage, evidence=evidence, missing=reason, action=action,
                               impact='决定回复可以确认的范围和后续跟进方式。', source='triage_policy'))


def effective_analysis(record):
    a=copy.deepcopy(record.get('analysis') or {})
    discomfort=optional_discomfort_checks(record)
    outcomes = record.get('check_outcomes', {})
    optional = discomfort | routine_followup_checks(record)
    original = ' '.join(record.get(key) or '' for key in ('main_text', 'followup_text')).strip()
    checks = a.get('checks', [])
    if record.get('workflow') == UPDATED_WORKFLOW:
        for check in checks:
            concern = check['missing'] + check['action']
            if (check['check_id'] not in outcomes and check['kind'] != 'expression'
                    and ROUTINE_LACTOSE.search(check['evidence']) and '乳糖' in concern
                    and not re.search(r'无乳糖|零乳糖|不含乳糖|标称|承诺|宣传|异常|同批|多人|胃炎|就医|便血', original)
                    and not re.search(r'赠品|发货|退款|赔偿|宣传|承诺', concern)):
                optional.add(check['check_id'])
        updated_review_checks(record, a.get('issues', []), checks, optional)
        for stage, field in (('main', 'main_text'), ('followup', 'followup_text')):
            clause = next((part.strip() for part in re.split(r'[，,。！？；\n]+', record.get(field) or '')
                           if re.search(r'临期|(?:快|将|即将|马上)(?:要)?过期', part)
                           and not re.search(r'像|比喻|不是|不算|没到临期|临期酸味', part)), '')
            dates = re.findall(r'(?:[0-9]{1,2}|[一二三四五六七八九十两]+)月(?:[0-9]{1,2}[日号])?', original)
            remaining = re.search(r'(?:还剩|剩余|距到期|还有)[^，。]{0,10}(?:天|周|个月)', original)
            if not clause or len(dates) >= 2 or remaining or not a.get('issues'):
                continue
            issue = next((i for i in a['issues'] if i['stage'] == stage
                          and re.search(r'临期|过期|日期|保质期', i['topic']+' '+i['evidence'])), a['issues'][0])
            prior = next((c for c in checks if c['issue_id'] == issue['issue_id'] and c['kind'] == 'information'), None)
            if prior:
                optional.discard(prior['check_id'])
                continue
            identifier = f'workflow_expiry_{stage}'
            if any(c['check_id'] == identifier for c in checks):
                continue
            checks.append(dict(check_id=identifier, issue_id=issue['issue_id'], kind='information',
                               stage=stage, evidence=clause, missing='评价未给出足以计算购买时剩余保质期的日期。',
                               action='优先查看订单日期及商品标示的到期日。仅补充无法从后台取得的日期。',
                               impact='确认购买时剩余保质期后，才能按适用口径判断是否临期。', source='triage_policy'))
    placeholder = PLACEHOLDER.fullmatch(original)
    if placeholder:
        optional.update(c['check_id'] for c in checks if c['check_id'] not in outcomes)
    a['followup_checks'] = [] if placeholder else [c for c in checks if c['check_id'] in optional]
    a['checks'] = [c for c in checks if c['check_id'] not in optional]
    if not optional:return a
    removed = {c['issue_id'] for c in checks if c['check_id'] in discomfort and c['check_id'] in optional}
    remaining={c['issue_id'] for c in a['checks']}
    for issue in a.get('issues',[]):
        if '旧包装' in issue['evidence'] and issue['attitude']!='unclear':
            issue['summary']='初步理解为包装显旧；未据此认定包装版本或形成原因。'
    for action in a.get('actions',[]):
        if action['issue_id'] in removed and action['issue_id'] not in remaining:
            action.update(title='关切不适并收集必要信息',detail='关切用户自述的不适；可请其补充饮用量、发生时间与后续情况，以便跟进。不要求证明个人体质，也不据此认定产品质量或病因；补充信息不作为当前回复的前置条件。')
    if not a['checks'] and all(i['issue_id'] in removed for i in a.get('issues',[])):
        a['reply_recommendation']='很抱歉您饮用后感到不适，我们很关心您的情况。方便的话，请通过店铺客服补充饮用量、不适发生时间及后续情况，以便进一步跟进。仅凭这条评价尚不能确认具体原因，我们会根据您补充的情况提供相应帮助。'
    return a


def state(record):
    if record.get('execution') != 'completed' or not record.get('analysis'):
        return 'incomplete'
    checks = effective_analysis(record)['checks']
    if not checks:
        return 'ready'
    outcomes, basis = record.get('check_outcomes', {}), analysis_basis(record)
    return 'checked' if all(check_closed(c, outcomes, basis) for c in checks) else 'pending_check'


def review_item(check, analysis):
    issue=next(i for i in analysis['issues'] if i['issue_id']==check['issue_id'])
    prompts={
        'expression':('语义含混','模型是否准确识别了原文的指代、语气和真实含义？'),
        'information':('信息缺乏','模型指出的信息缺口是否真实存在，且与理解评论有关？'),
        'fact':('事实存疑','原文提出了什么事实质疑？已有材料是否足以支持结论？')}
    label,question=prompts[check['kind']]
    return {**check,'review_scope':'model_interpretation',
        'review_title':issue['topic']+' · '+label,
        'review_question':question,
        'model_judgment':check['missing'],
        'followup_action':check['action']}


def projection(record):
    analysis = effective_analysis(record)
    outcomes, basis = record.get('check_outcomes', {}), analysis_basis(record)
    code = state(record)
    return {'analysis_schema': SCHEMA, 'processing_state': code,
            'processing_label': STATES.get(code, '未完成分析'), 'check_policy': record.get('workflow', CHECK_POLICY),
            'check_kinds': list(dict.fromkeys(c['kind'] for c in analysis.get('checks', []) if not check_closed(c, outcomes, basis))),
            'summary': analysis.get('summary', ''), 'handling_hint': analysis.get('handling_hint', ''),
            'problem_tags': list(dict.fromkeys(i['topic'] for i in analysis.get('issues', []))),
            'check_items': [{**review_item(c, analysis), 'closed': check_closed(c, outcomes, basis),
                             'outcome': outcomes.get(c['check_id'])} for c in analysis.get('checks', [])]}


def update_outcomes(record, updates, actor, timestamp):
    if not isinstance(updates, list) or len(updates) > MAX_REVIEW_CHECKS:
        fail(f'核查结果最多{MAX_REVIEW_CHECKS}项。')
    known = {c['check_id'] for c in record['analysis']['checks'] + effective_analysis(record)['checks']}
    outcomes = copy.deepcopy(record.get('check_outcomes', {}))
    seen = set()
    for update in updates:
        allowed = ('check_id', 'result', 'conclusion', 'evidence', 'boundary_accepted', 'handling_boundary', 'review_scope')
        exact_keys(update, allowed, ('check_id', 'result', 'conclusion'))
        scope = update.get('review_scope')
        if scope not in (None, 'model_interpretation'): fail('复核范围无效。')
        cid = update['check_id']
        if cid not in known or cid in seen or update['result'] not in RESULTS:
            fail('核查编号或结果无效。')
        seen.add(cid)
        result = update['result']
        conclusion = text(update['conclusion'], '核查结论', 1500, empty=result == 'open')
        evidence = text(update.get('evidence', outcomes.get(cid, {}).get('evidence', '')), '核查依据', 1500, empty=True)
        accepted = update.get('boundary_accepted', False)
        if not isinstance(accepted, bool):
            fail('边界确认须为布尔值。')
        boundary = text(update.get('handling_boundary', ''), '谨慎处理边界', 1000, empty=True)
        if accepted and (result != 'unresolved' or not boundary):
            fail('无法确定但继续处理时，须明确谨慎处理边界。')
        outcomes[cid] = {'result': result, 'conclusion': conclusion, 'evidence': evidence,
                         'boundary_accepted': accepted, 'handling_boundary': boundary,
                         'analysis_basis': analysis_basis(record), 'actor': actor, 'updated_at': timestamp,
                         **({'review_scope':scope} if scope else {})}
    return outcomes


# Merchant-supplied draft wording.
DIARRHEA_REPLY_TEMPLATE = '您好，感谢您的反馈，也很抱歉此次饮用给您带来了不适。本款蛋白粉符合相关食品安全标准，但由于个体体质及消化吸收能力存在差异，饮用后出现的不适可能与乳糖不耐受等因素有关。若您短期内反复出现腹泻症状，建议先暂停饮用；如症状较为严重或持续未见缓解，请及时就医。同时，也非常感谢您对产品外观和口感的认可。我们十分重视您的饮用体验，感谢您的理解与支持。'


def diarrhea_reply_template(record):
    original = ' '.join(record.get(key) or '' for key in ('main_text', 'followup_text'))
    issues = (record.get('analysis') or {}).get('issues', [])
    pattern = r'腹泻|拉肚子|拉稀'
    if record.get('workflow') == UPDATED_WORKFLOW and (
        HEALTH_ESCALATION.search(original)
        or AUTHENTICITY_CLAIM.search(original)
        or any(i.get('attitude') in ('negative', 'unclear')
               and not re.search(pattern, i.get('topic', '')) for i in issues)
    ):
        return None
    if any(re.search(pattern, issue.get('topic', '')) and
           (re.search(pattern, original) or '乳糖不耐受' in original)
           for issue in issues if issue.get('attitude') in ('negative', 'unclear')):
        praised_topics = ' '.join(i.get('topic', '') for i in issues if i.get('attitude') == 'positive')
        praised = []
        if '外观' in praised_topics:
            praised.append('外观')
        if re.search(r'口感|口味', praised_topics):
            praised.append('口感')
        thanks = f'同时，也非常感谢您对产品{"和".join(praised)}的认可。' if praised else ''
        return DIARRHEA_REPLY_TEMPLATE.replace('同时，也非常感谢您对产品外观和口感的认可。', thanks)
    return None


def reply(record):
    from replies import reply_basis
    code = state(record)
    analysis = effective_analysis(record)
    recommendation = (record.get('analysis') or {}).get('reply_recommendation', '')
    if code != 'incomplete':
        recommendation = diarrhea_reply_template(record) or recommendation
    saved = record.get('reply_text', '')
    stale = bool(saved and record.get('reply_basis') != reply_basis(record))
    ready = code in ('ready', 'checked')
    confirmed = bool(ready and saved and not stale and record.get('reply_confirmed'))
    return {'text': saved or recommendation, 'recommendation': recommendation,
            'actions': analysis.get('actions', []), 'source': '人工编辑' if saved else '模型推荐',
            'status': '待分析' if code == 'incomplete' else '草稿需更新' if stale else
                      '待核查后回复' if not ready else '已确认回复' if confirmed else
                      '已保存' if saved else '回复草稿就绪',
            'stale': stale, 'confirmed': confirmed, 'can_copy': ready and not stale,
            'available': confirmed or bool(code == 'ready' and not stale and (saved or recommendation).strip()),
            'can_copy_recommendation': code != 'incomplete',
            'can_adopt_praise': False,
            'options': [{'label': '推荐回复', 'text': recommendation}] if recommendation else []}


def topic_key(label):
    # Intentionally narrow normalization. No fuzzy merging of different objects/causes.
    return re.sub(r'\s+', '', label).casefold()


def retrospective(task, records=None, *, prioritize=True):
    records = task['records'] if records is None else records
    topics = {}
    valid = [r for r in records if is_negative(r) and state(r) != 'incomplete']
    for record in valid:
        a = effective_analysis(record)
        outcomes, basis = record.get('check_outcomes', {}), analysis_basis(record)
        for issue in a['issues']:
            key = topic_key(issue['topic'])
            topic = topics.setdefault(key, {'topic_id': hashlib.sha256(key.encode()).hexdigest()[:20],
                'topic': issue['topic'], 'review_ids': set(), 'negative_review_ids': set(),
                'pending_review_ids': set(), 'checked_review_ids': set(), 'evidence': [],
                'actions': [], 'reported_claims': []})
            rid = record['review_id']
            topic['review_ids'].add(rid)
            if issue['attitude'] == 'negative':
                topic['negative_review_ids'].add(rid)
            checks = [c for c in a['checks'] if c['issue_id'] == issue['issue_id']]
            if any(not check_closed(c, outcomes, basis) for c in checks):
                topic['pending_review_ids'].add(rid)
            elif checks:
                topic['checked_review_ids'].add(rid)
            topic['evidence'].append({'review_id': rid, 'issue_id': issue['issue_id'],
                'object': issue['object'], 'summary': issue['summary'], 'stage': issue['stage'],
                'evidence': issue['evidence'], 'attitude': issue['attitude'], 'progress': issue['progress'],
                'checks': [{**c, 'outcome': outcomes.get(c['check_id']),
                            'closed': check_closed(c, outcomes, basis)} for c in checks]})
            if issue['user_claim']:
                topic['reported_claims'].append({'review_id': rid, 'text': issue['user_claim'],
                                                  'source': 'user_report_not_verified'})
            for action in a['actions']:
                if action['issue_id'] == issue['issue_id']:
                    topic['actions'].append({'review_id': rid, **action})
    result = []
    for topic in topics.values():
        for field in ('review_ids', 'negative_review_ids', 'pending_review_ids', 'checked_review_ids'):
            topic[field] = sorted(topic[field])
        topic['mentioned'] = len(topic['review_ids'])
        topic['negative'] = len(topic['negative_review_ids'])
        topic['pending_check'] = len(topic['pending_review_ids'])
        topic['checked'] = len(topic['checked_review_ids'])
        topic['conclusion'] = (f'本批有{topic["mentioned"]}条评论提及“{topic["topic"]}”，'
                               f'其中{topic["negative"]}条含负面反馈，'
                               f'{topic["pending_check"]}条仍有相关待核查事项。')
        topic['action_record'] = task.get('retrospective_actions', {}).get(topic['topic_id'])
        if topic['action_record']:
            topic['action_record'] = {**topic['action_record'],
                                       'stale': topic['action_record'].get('basis') != report_basis(task)}
        result.append(topic)
    result.sort(key=lambda t: (-t['mentioned'], t['topic']))
    from retrospective_groups import aggregate
    categories = aggregate(result, prioritize=prioritize)
    positions = {r['review_id']: i+1 for i,r in enumerate(task['records'])}
    for category in categories:
        members = set(category['review_ids'])
        category['reviews'] = [
            {'review_id': r['review_id'], 'sequence': positions[r['review_id']],
             'summary': projection(r)['summary'], 'problem_tags': projection(r)['problem_tags']}
            for r in records if r['review_id'] in members]
        category['reviews'].sort(key=lambda r:r['sequence'])

    return {'analysis_schema': SCHEMA, 'task_version': task['version'], 'generation': 'evidence_aggregation',
            'source': 'model_analysis_and_human_checks', 'model_calls': 0,
            'total_reviews': len(records), 'analyzed_reviews': len(valid),
            'incomplete_reviews': sum(is_negative(r) and state(r) == 'incomplete' for r in records),
            'legacy_reviews': sum(not is_negative(r) for r in records), 'topics': result,
            'category_standard': 'complaint-retrospective-v1', 'categories': categories,
            'core_problem_reviews': len({rid for c in categories for rid in c['review_ids']}),
            'limitations': ['仅反映本批样本，不代表全店投诉率或产品质量结论。',
                           '主题可交叉，不同主题计数不能相加为评论总数。',
                           '用户推断与核查记录分别呈现；已核查不等于指控成立。',
                           '细分主题按提及量排序；大类优先展示需核查的品质与安全疑虑，不等于已核实严重程度。']}


def report_basis(task):
    values = [(r['review_id'], r.get('execution'), r.get('analysis'), r.get('check_outcomes'))
              for r in task['records']]
    return hashlib.sha256(json.dumps(values, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def select(records, query='', processing_state=None, topic=None, check_kind=None):
    category_ids = None
    if topic and topic.startswith('category:'):
        key = topic.split(':', 1)[1]
        report = retrospective({'records': records, 'version': 0}, prioritize=False)
        category_ids = {rid for c in report['categories'] if c['category_id'] == key for rid in c['review_ids']}
    def matches(record):
        p = projection(record) if is_negative(record) else {}
        if check_kind and check_kind not in p.get('check_kinds', []):
            return False
        if processing_state and p.get('processing_state') != processing_state:
            return False
        if category_ids is not None and record.get('review_id') not in category_ids:
            return False
        if topic and category_ids is None and not any(topic_key(t) == topic_key(topic) for t in p.get('problem_tags', [])):
            return False
        searchable = ' '.join((record.get('main_text', ''), record.get('followup_text', ''),
                               json.dumps(record.get('analysis', {}), ensure_ascii=False),
                               json.dumps(record.get('check_outcomes', {}), ensure_ascii=False)))
        return not query or query.casefold() in searchable.casefold()
    return [r for r in records if matches(r)]


def review_feedback(records):
    """User feedback, not independent accuracy; interpretation-scoped outcomes only."""
    item_counts={'confirmed':0,'contradicted':0,'unresolved':0}
    review_counts={'correct':0,'incorrect':0,'uncertain':0}
    entries=[];partial=0;stale=0;historical=0
    for record in records:
        if not is_negative(record):continue
        basis=analysis_basis(record);a=effective_analysis(record)
        issues={i['issue_id']:i for i in a.get('issues',[])}
        checks={c['check_id']:c for c in a.get('checks',[])}
        current=[]
        for cid,outcome in record.get('check_outcomes',{}).items():
            if outcome.get('review_scope')!='model_interpretation':
                historical+=1;continue
            if cid not in checks or outcome.get('analysis_basis')!=basis:
                stale+=1;continue
            if not check_closed(checks[cid],{cid:outcome},basis):continue
            c=checks[cid];issue=issues[c['issue_id']];result=outcome['result']
            item_counts[result]+=1;current.append(result)
            entries.append({'review_id':record['review_id'],'check_id':cid,'issue_id':c['issue_id'],
                'topic':issue['topic'],'original_evidence':issue['evidence'],
                'judgment':c['missing'],'judgment_source':c.get('source', 'analysis'),
                'result':result,'conclusion':outcome['conclusion'],
                'review_scope':'model_interpretation','analysis_basis':basis,
                'updated_at':outcome.get('updated_at'),'reply_confirmed':reply(record)['confirmed'],
                'reply_text':record.get('reply_text','')})
        if current:
            if state(record)!='checked':partial+=1
            elif 'contradicted' in current:review_counts['incorrect']+=1
            elif 'unresolved' in current:review_counts['uncertain']+=1
            else:review_counts['correct']+=1
    return {'source':'user_interpretation_feedback','item_counts':item_counts,
        'review_counts':review_counts,'completed_reviews':sum(review_counts.values()),
        'partially_reviewed_reviews':partial,'stale_items':stale,'historical_unscoped_items':historical,
        'entries':entries,
        'limitations':['已复核表示人工已提交判断，不等于判断准确。',
                       '整条优先标记有误，其次暂难判断，全部准确才计准确；部分提交不计整条完成。',
                       '这是用户反馈，未独立标注的评论不作准确或错误推定，不等同独立评测准确率。']}


def statistics(records):
    states = {name: sum(state(r) == name for r in records if is_negative(r))
              for name in ('ready', 'pending_check', 'checked', 'incomplete')}
    report = retrospective({'records': records, 'version': 0}, prioritize=False)
    return {'analysis_schema': SCHEMA, 'processing_states': states,
            'review_feedback': {k:v for k,v in review_feedback(records).items() if k!='entries'},
            'issue_items': sum(len((r.get('analysis') or {}).get('issues', [])) for r in records if is_negative(r)),
            'topics': report['topics'], 'categories': report['categories']}


def export_csv(task):
    output = io.StringIO(newline='')
    writer = csv.writer(output)
    writer.writerow(['评价编号', '初评原文', '追评', '来源', '分析版本', '执行状态', '处理状态',
                     '问题概括', '处理提示', '问题编号', '对象', '细分问题', '态度', '问题摘要',
                     '原文依据', '阶段', '用户推断', '明确诉求', '处理进展', '未确定部分',
                     '核查事项与结果', '处理建议', '回复推荐', '最终回复', '回复状态'])
    for record in task['records']:
        a = effective_analysis(record)
        p = projection(record)
        plan = reply(record)
        for issue in a.get('issues') or [{}]:
            checks = [c for c in p['check_items'] if c['issue_id'] == issue.get('issue_id')]
            row = [record['review_id'], record['main_text'], record.get('followup_text', ''),
                   record.get('source_ref', ''), record.get('analysis_schema', ''), record['execution'],
                   p['processing_label'], a.get('summary', ''), a.get('handling_hint', '')]
            row += [issue.get(k, '') for k in ('issue_id', 'object', 'topic', 'attitude', 'summary',
                                             'evidence', 'stage', 'user_claim', 'request', 'progress', 'uncertainty')]
            row += [json.dumps(checks, ensure_ascii=False), json.dumps(a.get('actions', []), ensure_ascii=False),
                    a.get('reply_recommendation', ''), record.get('reply_text', ''), plan['status']]
            writer.writerow(["'" + str(v) if re.match(r'^\s*[=+\-@\t\r]', str(v)) else v for v in row])
    return '\ufeff' + output.getvalue()


def report_markdown(task, report):
    # Quotes remain data: indent user text so it cannot inject headings/links.
    def quote(value):
        return '\n'.join('> ' + line for line in value.splitlines())
    lines = ['# 本批差评复盘', '', f'批次：{task["task_id"]}；版本：{task["version"]}。',
             f'有效分析{report["analyzed_reviews"]}条／共{report["total_reviews"]}条。', '',
             '本报告由已有问题与人工核查聚合，无额外模型调用。', '']
    for index, category in enumerate(report['categories']):
        lines.extend(['## ' + category['title'], '', quote(category['summary']), ''])
        if index == 0:
            lines.extend(['优先核对验证材料。' if category['priority'] == 'check_first' else '本批重点。', ''])
        if category.get('comparison'):
            lines.extend([category['comparison']['summary'], ''])
        lines.append('### 核心问题')
        for core in category['core_problems']:
            lines.append('- ' + core['problem'] + '：' + str(core['mentioned']) + '条评论')
        lines.extend(['', '### 行动建议'])
        for action in category['action_suggestions']:
            lines.extend([quote(action['title'] + '：' + action['detail']), ''])
        if category['manual_actions']:
            lines.append('### 已记录行动')
            for action in category['manual_actions']:
                lines.extend([quote(json.dumps(action, ensure_ascii=False)), ''])
        lines.extend(['### 关联评论', quote('、'.join(category['review_ids'])), ''])
        for item in category['evidence'][:3]:
            lines.extend([quote('评论 ' + item['review_id']), quote(item['summary']), quote(item['evidence']), ''])
    lines.extend(['## 证据边界', *['- ' + note for note in report['limitations']]])
    return '\n'.join(lines) + '\n'


def usage_report(task, events):
    attempts = [e for e in events if e['kind'] in ('model_call_completed', 'model_call_failed')]
    return {'task_id': task['task_id'], 'task_version': task['version'],
            'started_calls': sum(e['kind'] == 'model_call_started' for e in events),
            'completed_calls': sum(e['kind'] == 'model_call_completed' for e in attempts),
            'failed_calls': sum(e['kind'] == 'model_call_failed' for e in attempts),
            'attempts': [{'event_id': e['id'], **e['payload']} for e in attempts],
            'settings': task['settings'], 'billing_uncertain': task.get('billing_uncertain', False),
            'cost': None, 'cost_status': 'unknown_no_provider_bill',
            'note': '记录服务商返回用量；无费率与账单时不估造实付。历史事件可能缺少成功调用用量。'}
