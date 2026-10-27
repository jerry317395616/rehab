"""Project a current TCM label without treating missing visibility as absence."""


def classification(company, visible, complete, categories):
    if not complete:
        return {'state': 'unknown', 'reason': '当前权限不足，无法完整核对中医配置。'}
    if not visible:
        return {'state': 'none', 'reason': '当前没有已审核的中医项目配置。'}
    published = [row for row in visible if row.get('status') == 'Published']
    if len(published) != 1:
        return {'state': 'review', 'reason': '中医专项表单没有唯一有效版本，请联系医院核对。'}
    template = published[0]
    category = categories.get(template.get('category'))
    if not category:
        return {'state': 'unknown', 'reason': '当前权限不足或分类来源缺失，无法核对中医配置。'}
    if category.get('company') != company or not category.get('enabled') or not category.get('category_name'):
        return {'state': 'review', 'reason': '中医分类已停用或机构配置不一致，请联系医院核对。'}
    return {'state': 'published', 'category_name': str(category.get('category_name')),
            'template_title': str(template.get('template_title') or ''),
            'revision': template.get('revision'),
            'reason': '当前中医分类及已发布表单；实际执行仍须核对医嘱和各项条件。'}
