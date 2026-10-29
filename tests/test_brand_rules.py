import copy,json,unittest
from rehab.brand_rules import normalize,resolve,text_value,output_slots,SCHEMA,image_names

def design():
 return dict(schema=SCHEMA,title='隔离品牌设计',brand_name='合成测试品牌',rights_basis='Original',rights_note='Synthetic geometry only',no_patient_information=True,palette=[dict(id='primary1',name='主色',color='#087D8D')],pages=[dict(id='page0001',name='合成画板',width=640,height=480,dpi=144,background='#FFFFFF',layers=[dict(id='layer001',type='Text',name='标题',opacity=100,x=20,y=20,width=600,height=180,text='中文字面 <script>不可执行</script> %{x}',binding='Literal',font_size=32,bold=True,align='Left',line_height=120,color='@primary1')])])

class BrandRules(unittest.TestCase):
 def test_normalization_is_canonical_and_preserves_literal_text(self):
  a=normalize(design());self.assertEqual(normalize(json.dumps(a)),a);self.assertIn('<script>',a['pages'][0]['layers'][0]['text'])
 def test_unknown_fields_and_executable_svg_are_rejected(self):
  for key in ('svg','script','url','html','filter'):
   a=design();a[key]='javascript:alert(1)'
   with self.subTest(key=key),self.assertRaises(ValueError):normalize(a)
 def test_privacy_attestation_is_not_truthiness(self):
  for v in (False,1,'true',None):
   a=design();a['no_patient_information']=v
   with self.subTest(v=v),self.assertRaises(ValueError):normalize(a)
 def test_unsaved_private_preview_may_retain_unconfirmed_attestation(self):
  a=design();a['no_patient_information']=False;self.assertFalse(normalize(a,False)['no_patient_information'])
 def test_xml_invalid_and_control_text_is_rejected(self):
  for c in ('\x00','\r','\x7f','\ufffe','\ud800'):
   a=design();a['brand_name']=c
   with self.subTest(c=repr(c)),self.assertRaises(ValueError):normalize(a)
 def test_palette_references_require_an_existing_design_color(self):
  a=design();a['pages'][0]['layers'][0]['color']='@missing0'
  with self.assertRaises(ValueError):normalize(a)
 def test_all_explicit_palette_values_are_six_digit_hex(self):
  for c in ('red','#fff','url(https://invalid)','#00000000','@primary1'):
   a=design();a['palette'][0]['color']=c
   with self.subTest(c=c),self.assertRaises(ValueError):normalize(a)
 def test_same_id_cannot_alias_layers_or_artboards(self):
  a=design();a['pages'][0]['layers'][0]['id']=a['pages'][0]['id']
  with self.assertRaises(ValueError):normalize(a)
 def test_canvas_dimensions_are_real_bounded_integers(self):
  for v in (True,640.0,'640',None,4001):
   a=design();a['pages'][0]['width']=v
   with self.subTest(v=v),self.assertRaises(ValueError):normalize(a)
 def test_large_pixel_canvas_is_refused_before_rendering(self):
  a=design();a['pages'][0].update(width=4000,height=4000)
  with self.assertRaises(ValueError):normalize(a)
 def test_layer_cannot_extend_outside_print_canvas(self):
  a=design();a['pages'][0]['layers'][0]['x']=60
  with self.assertRaises(ValueError):normalize(a)
 def test_empty_or_transparent_formal_artboard_is_rejected(self):
  for empty in (True,False):
   a=design()
   if empty:a['pages'][0]['layers']=[]
   else:a['pages'][0]['layers'][0]['opacity']=0
   with self.subTest(empty=empty),self.assertRaises(ValueError):normalize(a)
 def test_new_unsaved_empty_artboard_can_be_previewed(self):
  a=design();a['pages'][0]['layers']=[];normalize(a,False)
 def test_artboards_and_layers_have_fixed_online_bounds(self):
  a=design();a['pages']*=5
  with self.assertRaises(ValueError):normalize(a)
  a=design();a['pages'][0]['layers']*=61
  with self.assertRaises(ValueError):normalize(a)
 def test_dynamic_brand_text_follows_current_brand_name(self):
  a=design();layer=a['pages'][0]['layers'][0];layer.update(text='',binding='BrandName');a=normalize(a);self.assertEqual(text_value(a['pages'][0]['layers'][0],a),a['brand_name'])
 def test_dynamic_hex_cannot_keep_a_stale_literal_value(self):
  a=design();layer=a['pages'][0]['layers'][0];layer.update(binding='PaletteHex:primary1')
  with self.assertRaises(ValueError):normalize(a)
  layer['text']='';a=normalize(a);a['palette'][0]['color']='#123456';self.assertEqual(text_value(a['pages'][0]['layers'][0],a),'#123456');self.assertEqual(resolve('@primary1',a['palette']),'#123456')
 def test_dynamic_name_and_missing_reference_are_explicit(self):
  a=design();layer=a['pages'][0]['layers'][0];layer.update(text='',binding='PaletteName:primary1');self.assertEqual(text_value(normalize(a)['pages'][0]['layers'][0],a),'主色');layer['binding']='PaletteName:missing0'
  with self.assertRaises(ValueError):normalize(a)
 def test_image_has_only_a_native_asset_identity(self):
  a=design();a['pages'][0]['layers']=[dict(id='image001',type='Image',name='原图',opacity=100,x=20,y=20,width=200,height=200,asset='native0001')];self.assertEqual(image_names(normalize(a)),['native0001']);a['pages'][0]['layers'][0]['url']='https://invalid/'
  with self.assertRaises(ValueError):normalize(a)
 def test_polygon_must_have_nonzero_area_inside_the_canvas(self):
  a=design();a['pages'][0]['layers']=[dict(id='polygon1',type='Polygon',name='原始图形',opacity=100,points=[dict(x=20,y=20),dict(x=100,y=20),dict(x=20,y=100)],fill='@primary1',stroke='#000000',stroke_width=0)];normalize(a);a['pages'][0]['layers'][0]['points'][2]=dict(x=200,y=20)
  with self.assertRaises(ValueError):normalize(a)
 def test_output_set_covers_every_artboard_and_one_complete_pdf(self):
  a=normalize(design());self.assertEqual(output_slots(a),[('page0001','PNG'),('page0001','SVG'),('','PDF')])

if __name__=='__main__':unittest.main()
