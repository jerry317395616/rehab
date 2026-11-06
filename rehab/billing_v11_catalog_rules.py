"""Exact, unit-aware catalogue rules. No database or clinical defaults."""
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, ROUND_HALF_EVEN, ROUND_DOWN, localcontext


def decimal(value, label, positive=True):
    try:
        if isinstance(value, bool): raise ValueError()
        number = Decimal(str(value))
        if not number.is_finite() or number < 0 or positive and number == 0 or number > Decimal('1000000000'):
            raise ValueError()
        if number.as_tuple().exponent < -6: raise ValueError()
        return number
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(label + '须为有效的非负数，最多六位小数。') from None


def text(value, label, maximum=160, optional=False):
    if not isinstance(value, str) or len(value.strip()) > maximum or not value.strip() and not optional:
        raise ValueError('请填写有效的' + label + '。')
    return value.strip()


def time(value):
    try:
        result = datetime.fromisoformat(str(value))
        if result.tzinfo: raise ValueError()
        return result
    except (ValueError, TypeError):
        raise ValueError('请使用医院时区的有效日期时间。') from None


def catalogue_row(row):
    if not isinstance(row, dict): raise ValueError('目录行格式无效。')
    result = {key: text(row.get(key), label, 160) for key, label in (
        ('code', 'HIS收费编码'), ('label', '收费名称'), ('uom', '计费单位'),
        ('currency', '币种'), ('native_item', '原生收费项目'), ('source_version', '来源版本'))}
    result['rate'] = str(decimal(row.get('rate'), '权威单价', False))
    precision=row.get('amount_precision')
    if isinstance(precision,bool) or not isinstance(precision,int) or not 0<=precision<=6:
        raise ValueError('HIS目录须明确金额精度（0至6位），不能猜测货币舍入。')
    rounding=row.get('rounding')
    if rounding not in ('HALF_UP','HALF_EVEN','DOWN'):
        raise ValueError('HIS目录须明确已核对的金额舍入规则。')
    result.update(amount_precision=precision,rounding=rounding)
    result['effective_from'] = str(time(row.get('effective_from')))
    result['effective_to'] = str(time(row['effective_to'])) if row.get('effective_to') else ''
    if result['effective_to'] and time(result['effective_to']) <= time(result['effective_from']):
        raise ValueError('目录生效结束须晚于开始。')
    if row.get('disabled', False) not in (False, True, 0, 1): raise ValueError('目录停用标识无效。')
    result['disabled'] = bool(row.get('disabled', False))
    return result


def classify_import(rows, existing):
    if not isinstance(rows, list) or not rows or len(rows) > 1000: raise ValueError('每批目录须包含1至1000行。')
    codes = {}
    for row in rows:
        if isinstance(row, dict) and isinstance(row.get('code'), str):
            code=row['code'].strip()
            codes[code] = codes.get(code, 0) + 1
    result = []
    for index, raw in enumerate(rows):
        try:
            row = catalogue_row(raw)
            if codes[row['code']] != 1: raise ValueError('同批存在重复HIS收费编码，须由来源系统核查。')
            old = existing.get((row['code'], row['source_version']))
            if old and old != row: raise ValueError('相同来源编码及版本的内容变化，禁止覆盖历史。')
            result.append(dict(index=index + 1, row=row, status='Duplicate' if old else 'Ready',
                change='停用' if row['disabled'] else '更新' if any(code == row['code'] for code, _ in existing) else '新增', reason=''))
        except ValueError as error:
            code=raw.get('code','') if isinstance(raw,dict) else ''
            result.append(dict(index=index + 1, code=code[:160] if isinstance(code,str) else '', status='Failed', reason=str(error)))
    return result


def quantity(mapping, catalog, amount, unit):
    if unit != mapping['source_unit']: raise ValueError('实际量单位与映射来源单位不一致，不能静默换算。')
    number = decimal(amount, '实际完成量')
    per = decimal(mapping['units_per_charge'], '每计费单位对应实际量')
    with localcontext() as context:
        context.prec=64
        billed = number / per
        if billed.as_tuple().exponent < -6:
            raise ValueError('换算量无法按六位小数精确表达，须核对正式计价规则。')
        price = decimal(catalog['rate'], '目录单价', False)
        rounding={'HALF_UP':ROUND_HALF_UP,'HALF_EVEN':ROUND_HALF_EVEN,'DOWN':ROUND_DOWN}[catalog['rounding']]
        return dict(actual_quantity=str(number), actual_unit=unit, quantity=str(billed), unit=catalog['uom'],
                    price=str(price), amount=str((billed * price).quantize(Decimal(1).scaleb(-catalog['amount_precision']),rounding=rounding)),
                    currency=catalog['currency'],amount_precision=catalog['amount_precision'],rounding=catalog['rounding'])


def overlaps(a, b):
    if a.get('department') and b.get('department') and a['department'] != b['department']: return False
    return time(a['valid_from']) < (time(b['valid_to']) if b.get('valid_to') else datetime.max) and time(b['valid_from']) < (time(a['valid_to']) if a.get('valid_to') else datetime.max)


def effective(value, at):
    at = time(at)
    return time(value['valid_from']) <= at and (not value.get('valid_to') or at < time(value['valid_to']))
