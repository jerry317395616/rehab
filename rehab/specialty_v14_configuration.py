"""Approved specialty configuration and explicit therapy classifications."""
import frappe
from frappe.utils import now_datetime

from rehab import specialty_v14_store as store
from rehab.assessment_api import _visible_link
from rehab.patient_v7_api import ident
from rehab.specialty_v14_inputs import choose, code, codes, confirm, note, number, obj

DOMAINS = {'02': {'PT', 'Hand', 'OT'}, '03': {'Speech', 'TonguePressure', 'Swallowing'}, '05': {'VR'}}
CGA_DOMAINS = {'frailty': '衰弱', 'fall': '跌倒', 'sarcopenia': '肌少症', 'nutrition': '营养', 'cognition': '认知', 'pain': '疼痛'}
DIMENSION_ROLES = {'frailty': 'Rehab Nurse', 'fall': 'Rehab Nurse', 'sarcopenia': 'Rehab Therapist',
                   'nutrition': 'Rehab Physician', 'cognition': 'Rehab Therapist', 'pain': 'Rehab Therapist'}


def normalize(menu, kind, values, company):
    data = obj(values)
    revision = code(data.get('version'), '配置版本')
    if kind == 'ClinicalConfiguration':
        therapy = ident(data.get('therapy_type'), '原项目')
        if not _visible_link('Therapy Type', therapy):
            store.denied()
        domain = choose(data.get('domain'), DOMAINS.get(menu, ()), '专科类型')
        template = ident(data.get('assessment_template'), '评估量表', optional=True)
        if template and (domain != 'TonguePressure' or not _visible_link('Patient Assessment Template', template)):
            store.denied()
        return dict(version=revision, therapy_type=therapy, assessment_template=template, domain=domain,
                    methods=codes(data.get('methods', []), '审核方法'),
                    instructions=note(data.get('instructions'), '专业记录说明'))
    if kind == 'DeviceConfiguration':
        from rehab.equipment_api import resource
        source = resource(ident(data.get('resource'), '原设备'))
        if source.company != company or menu not in {'02', '03', '05', '06'}:
            store.denied()
        modes = codes(data.get('modes', []), '已验证采集模式')
        units = codes(data.get('units', []), '采集单位')
        if not modes or not units:
            frappe.throw('请按已验证协议配置采集模式和单位。')
        return dict(version=revision, resource=source.name, model=note(data.get('model'), '设备型号', limit=80),
                    serial=note(data.get('serial'), '设备序号', limit=80),
                    modes=modes, units=units, control_modes=codes(data.get('control_modes', []), '独立控制范围'),
                    max_sample_rate=number(data.get('max_sample_rate'), '已验证采样率', 1, 100000, True),
                    max_clock_offset_ms=number(data.get('max_clock_offset_ms'), '审核时钟容差', 0),
                    approval=note(data.get('approval'), '协议与验收依据'))
    if kind == 'CGABundle' and menu == '04':
        dimensions = obj(data.get('dimensions'), CGA_DOMAINS, CGA_DOMAINS)
        mapped = {}
        for key, template in dimensions.items():
            template = ident(template, '量表版本')
            if not _visible_link('Patient Assessment Template', template):
                store.denied('组合包含不可读取的量表。')
            mapped[key] = template
        if type(data.get('partial_allowed')) is not bool:
            frappe.throw('请明确部分报告的签署规则。')
        return dict(version=revision, dimensions=mapped,
                    partial_allowed=data['partial_allowed'], conditions=note(data.get('conditions'), '适用条件'),
                    interval_days=number(data.get('interval_days'), '复评周期', 1, 3650, True),
                    approval=note(data.get('approval'), '审核依据'))
    if kind == 'VRScreeningRule' and menu == '05':
        items = codes(data.get('items'), '筛查项目')
        if not items:
            frappe.throw('请配置院内已审核筛查项目。')
        return dict(version=revision, items=items, approval=note(data.get('approval'), '审核依据'))
    if kind == 'VRScene' and menu == '05':
        from rehab.specialty_v14_device import capability
        device = capability(data.get('device'), company, menu)
        difficulties = codes(data.get('difficulties'), '审核难度')
        if not difficulties or not isinstance(data.get('steps'), list) or not 1 <= len(data['steps']) <= 12:
            frappe.throw('请配置审核通过的难度和患者指引。')
        raw_preview = data.get('preview_items', [])
        if not isinstance(raw_preview, list) or len(raw_preview) > 6:
            frappe.throw('患者情景预览最多包含六项已审核指引对象。')
        preview = []
        for item in raw_preview:
            obj(item, {'label', 'icon'}, {'label', 'icon'})
            preview.append(dict(label=note(item['label'], '情景物品', limit=30),
                                icon=choose(item['icon'], {'Cup', 'Towel', 'Key'}, '情景图示')))
        return dict(version=revision, device=device.name, difficulties=difficulties,
                    max_duration_seconds=number(data.get('max_duration_seconds'), '单次时长上限', 1, 86400, True),
                    steps=[note(step, '患者指引', limit=180) for step in data['steps']],
                    preview_items=preview, prompt=note(data.get('prompt'), '情景任务提示', required=False, limit=120),
                    conditions=note(data.get('conditions'), '场景适用条件'), approval=note(data.get('approval'), '审核依据'))
    frappe.throw('配置类别与专科不匹配。')


def save(data, request):
    store.config_manager()
    menu = choose(data.get('menu'), {'02', '03', '04', '05', '06'}, '菜单')
    kind = choose(data.get('kind'), store.CONFIG_KINDS, '配置类别')
    company = ident(data.get('company'), '机构')
    store.organization(company)
    current = store.read(data['name'], kind, True) if data.get('name') else None
    value = normalize(menu, kind, data.get('values'), company)
    title = note(data.get('title'), '配置名称', limit=120)
    if current:
        if current.company != company or current.menu_code != menu or current.owner_actor != frappe.session.user:
            store.denied()
        current.title = title
        return store.change(current, data.get('modified'), value, 'ConfigDraftSaved', statuses={'Draft'})
    prior = store.read(data['previous'], kind) if data.get('previous') else None
    if prior and (prior.company, prior.menu_code, prior.status) != (company, menu, 'Published'):
        store.denied()
    return store.create(kind, menu, title, value, company=company, previous_key=prior.name if prior else None,
                        binding=['config', kind, company, menu, title, value['version']])


def review(data, request):
    store.config_manager()
    doc = store.read(data.get('name'), lock=True)
    if doc.kind not in store.CONFIG_KINDS or doc.owner_actor == frappe.session.user:
        store.denied('配置须由另一名获授权人员审核。')
    confirm(data)
    content = normalize(doc.menu_code, doc.kind, store.value(doc), doc.company)
    content['review'] = dict(actor=frappe.session.user, time=str(now_datetime()), reason=note(data.get('reason')))
    if doc.previous_key:
        previous = store.read(doc.previous_key, doc.kind, True)
        if previous.status != 'Published':
            frappe.throw('原配置已被替换，请重新核对版本。')
        store.persist(previous, store.value(previous), 'ConfigSuperseded', 'Superseded')
    return store.change(doc, data.get('modified'), content, 'ConfigPublished', statuses={'Draft'}, status='Published')


def current(menu, company=None, kind='ClinicalConfiguration'):
    filters = dict(kind=kind, menu_code=menu, status='Published')
    if company:
        filters['company'] = company
    return store.rows(filters, detail=True)


ACTIONS = {'config_save': save, 'config_review': review}
