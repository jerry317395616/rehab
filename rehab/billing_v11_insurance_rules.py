"""V11 structured authoring and reproducible insurance comparisons."""
from rehab.insurance_rules import normalize_policy, normalize_catalog, evaluate
from rehab.patient_portal_rules import text, digest


def code(value):
    if not isinstance(value, dict):
        raise ValueError('编码映射内容无效。')
    fields = ('title', 'company', 'payor', 'jurisdiction', 'source_reference', 'source_version', 'valid_from', 'valid_to')
    result = {key: text(value.get(key), key, 2000 if key == 'source_reference' else 300) for key in fields}
    from rehab.insurance_rules import day
    if day(result['valid_from']) > day(result['valid_to']):
        raise ValueError('编码适用结束日不能早于开始日。')
    result['catalog'] = normalize_catalog(value.get('catalog'), True)
    return result


def policy(value, codes):
    if not isinstance(value, dict) or not codes:
        raise ValueError('规则须引用已独立复核的编码映射。')
    catalog = []
    for item in codes:
        if (item['company'], item['payor'], item['jurisdiction']) != (value.get('company'), value.get('payor'), value.get('jurisdiction')):
            raise ValueError('规则与编码映射的机构、地区和险种必须一致。')
        if not item['valid_from'] <= value.get('valid_from', '') <= value.get('valid_to', '') <= item['valid_to']:
            raise ValueError('规则适用日期须在所选编码映射有效期内。')
        catalog.extend(item['catalog'])
    return normalize_policy(dict(schema='rehab-insurance-policy-v2', title=value.get('title'), company=value.get('company'),
        payor=value.get('payor'), jurisdiction=value.get('jurisdiction'), source_reference=value.get('source_reference'),
        valid_from=value.get('valid_from'), valid_to=value.get('valid_to'), review_due_on=value.get('review_due_on'),
        catalog=catalog, rules=value.get('rules'), excluded_items=value.get('excluded_items', [])))


def comparison(candidate, baseline, facts):
    old = evaluate(baseline, facts)
    new = evaluate(candidate, facts)
    # Compare findings as well as the aggregate: a changed reason is material.
    outcomes = lambda result: {k: v for k, v in result.items() if k != 'policy_digest'}
    return dict(before=old, after=new, changed=digest(outcomes(old)) != digest(outcomes(new)),
                missing=any(row.get('status') == 'Unknown' for row in new.get('findings', [])),
                billing_authorized=False)


def trial_ready(trial, content_digest, approvals):
    if trial.get('rule_digest') != content_digest or not trial.get('rows'):
        raise ValueError('规则版本已变化或没有试算样本，请重新试算。')
    if any(row.get('missing') or row.get('after', {}).get('status') == 'Unknown' for row in trial['rows']):
        raise ValueError('试算仍有未知或缺失来源，请补齐实际依据后重新试算，不能按通过提交。')
    needed = {r['check'] for r in trial['rows'] if r['changed']}
    if needed - set(approvals):
        raise ValueError('试算差异尚未取得独立审核的处理方案，不能提交发布。')
    return True
