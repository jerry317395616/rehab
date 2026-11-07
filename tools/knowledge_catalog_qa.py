"""Persisted knowledge/media fixtures and the actual, retained native lifecycle."""
import argparse,copy,hashlib,json
from pathlib import Path
from uuid import uuid4
import frappe
from werkzeug.test import EnvironBuilder

parser=argparse.ArgumentParser();parser.add_argument('--site',choices=['rehab.myyr.top','test_rehab_adminv11_20261106'],required=True)
args=parser.parse_args();frappe.init(args.site);frappe.connect()
try:
    from rehab import knowledge_api as K
    from rehab.knowledge_media import storage_path
    company='【演示】康复业务中心';frappe.set_user('Administrator')
    manifest=json.loads(Path('/tmp/REHAB_MENU_DATA_20261107_V1-'+args.site+'.json').read_text())['objects']
    checks={};first_media=None
    for audience,prefix in (('Professional','library'),('Education','education')):
        query='【演示】全菜单业务样例'
        pages=[K.get_catalog(audience=audience,company=company,search=query,status='',include_discarded=False,page=i) for i in (1,2,3)]
        assert all(page['total']>=60 and len(page['articles'])==20 for page in pages)
        assert len({row['name'] for page in pages for row in page['articles']})==60
        for index in range(60):
            key=f'library-{index}-knowledge' if audience=='Professional' else f'education-{index}'
            result=K.get_article(manifest[key]['name'])
            assert result['article']['audience']==audience and result['article']['company']==company and result['article']['status']=='Draft'
            assert result['content']['public_access'] is False and '演示' in result['content']['title']
            linked={row['name']:row for row in result['media']}
            assert len(linked)==2 and {row['media_kind'] for row in linked.values()}=={'Image','Video'}
            for kind in ('image','video'):
                name=manifest[f'knowledge-media-{prefix}-{index}-{kind}']['name'];assert name in linked
                media=frappe.get_doc('Rehab Knowledge Media',name)
                assert media.status=='Ready' and media.contains_patient_information=='No' and media.family==result['article']['family']
                assert frappe.db.get_value('File',media.file,'is_private')==1
                assert frappe.db.get_value('File',media.file,'file_url').startswith('/api/method/rehab.knowledge_api.media?name=')
                data=storage_path(media.storage_key).read_bytes()
                assert len(data)==media.byte_size and hashlib.sha256(data).hexdigest()==media.sha256
                if kind=='video':assert media.mime_type=='video/mp4' and media.duration>0
                if first_media is None:first_media=media
            assert K.get_materials(result['article']['name'])['has_more'] is False
        found=K.get_catalog(audience=audience,company=company,search=f'{audience} 60',status='')
        assert any(row['name']==manifest[key]['name'] for row in found['articles'])
        checks[audience]=dict(persisted_articles=60,private_images=60,playable_h264_videos=60,paging=True,caption_fulltext=True)
    # Byte-range streaming uses the same protected route as the native player.
    builder=EnvironBuilder(method='GET',headers={'Range':'bytes=0-31'});previous=getattr(frappe.local,'request',None);request=builder.get_request();frappe.local.request=request
    try:
        response=K.media(first_media.name);assert response.status_code==206
        assert response.get_data()==storage_path(first_media.storage_key).read_bytes()[:32]
    finally:frappe.local.request=previous;request.close();builder.close()
    # Dedicated, clearly labelled QA rows remain in audit history; fixtures aren't superseded.
    source=K.get_article(manifest['education-0']['name']);value=copy.deepcopy(source['content'])
    value['title']='【演示】知识库实际操作核验 '+uuid4().hex[:10];value['blocks']=[dict(key='qa',kind='Paragraph',text='【演示】原创软件接口核验，不包含患者或临床治疗指导。')]
    request_id=uuid4().hex
    created=K.create_article(company,value,request_id);name=created['article']['name'];frappe.db.commit()
    assert K.create_article(company,value,request_id)['reused'] is True
    value['summary']='【演示】实际编辑、版本冲突及删除留痕核验。'
    edited=K.update_article(name,str(created['article']['modified']),value);frappe.db.commit()
    try:K.update_article(name,str(created['article']['modified']),value)
    except frappe.ValidationError:frappe.clear_messages();frappe.db.rollback()
    else:raise AssertionError('Stale draft update accepted')
    foreign=copy.deepcopy(value);foreign['blocks'].append(dict(key='foreign',kind='Media',media=first_media.name,caption='【演示】不得跨知识系列引用'))
    try:K.update_article(name,str(edited['article']['modified']),foreign)
    except frappe.ValidationError:frappe.clear_messages();frappe.db.rollback()
    else:raise AssertionError('Foreign-family media accepted')
    reviewer='rehab_demo_reviewer_20261025@example.invalid'
    pending=K.change_article(name,str(edited['article']['modified']),'submit','【演示】交由独立审核人核验软件内容',assigned_reviewer=reviewer);frappe.db.commit()
    try:K.change_article(name,str(pending['article']['modified']),'publish','【演示】禁止作者自行发布',rights_confirmed=True,clinical_confirmed=True)
    except frappe.PermissionError:frappe.clear_messages();frappe.db.rollback()
    else:raise AssertionError('Author self-review accepted')
    frappe.set_user(reviewer)
    returned=K.change_article(name,str(pending['article']['modified']),'return','【演示】退回修改，保持未发布');frappe.db.commit()
    frappe.set_user('Administrator')
    discarded=K.change_article(name,str(returned['article']['modified']),'discard','【演示】结束核验，删除草稿并保留完整操作历史');frappe.db.commit()
    assert discarded['article']['status']=='Discarded' and frappe.db.exists('Rehab Knowledge Article',name)
    assert not K.get_catalog(audience='Education',company=company,search=value['title'],status='',include_discarded=False)['articles']
    assert K.get_catalog(audience='Education',company=company,search=value['title'],status='Discarded')['articles']
    history=K.get_history(name);assert history['total']==5 and len(history['events'])==5
    assert len({row['name'] for row in history['events']})==5
    assert history['people'].get('Administrator')
    # Independently publish only internal, fictitious software QA content, then withdraw it.
    published_copy=K.create_article(company,value,uuid4().hex,copy_from=name);frappe.db.commit()
    copy_name=published_copy['article']['name']
    pending_copy=K.change_article(copy_name,str(published_copy['article']['modified']),'submit','【演示】独立核验原创软件说明的发布流程；不开放公众访问。',assigned_reviewer=reviewer);frappe.db.commit()
    frappe.set_user(reviewer)
    published=K.change_article(copy_name,str(pending_copy['article']['modified']),'publish','【演示】仅核验原创软件教学内容，不含临床处方或治疗事实。',rights_confirmed=True,clinical_confirmed=True);frappe.db.commit()
    assert published['article']['status']=='Published' and not published['can_edit']
    frappe.set_user('Guest')
    try:K.public_article_detail(copy_name)
    except frappe.PermissionError:frappe.clear_messages()
    else:raise AssertionError('Internal publication became public')
    frappe.set_user('Administrator')
    withdrawn=K.change_article(copy_name,str(published['article']['modified']),'withdraw','【演示】结束发布流程核验，撤回并保留全部版本。');frappe.db.commit()
    assert withdrawn['article']['status']=='Withdrawn' and K.get_history(copy_name)['total']==4
    # Current native scope controls both metadata and private bytes.
    frappe.set_user(manifest['teaching-actor-0']['name'])
    try:K.get_article(manifest['library-0-knowledge']['name'])
    except frappe.PermissionError:frappe.clear_messages()
    else:raise AssertionError('Another author draft became visible')
    frappe.set_user('Guest')
    for method,name in ((K.get_article,manifest['education-0']['name']),(K.media,first_media.name)):
        try:method(name)
        except (frappe.PermissionError,frappe.AuthenticationError):frappe.clear_messages()
        else:raise AssertionError('Guest read internal draft or media')
    print(json.dumps(dict(passed=True,samples=checks,range_stream=True,lifecycle_retained=True,history_total=history['total'],
        stale_update_blocked=True,cross_family_media_blocked=True,self_review_blocked=True,independent_publish_and_withdraw=True,
        internal_publication_not_public=True,foreign_author_blocked=True,guest_metadata_and_bytes_blocked=True),ensure_ascii=False))
finally:
    frappe.db.rollback();frappe.destroy()
