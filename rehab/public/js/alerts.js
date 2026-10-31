/* Permission-aware operational notices. All clinical source links recheck access. */
(() => {
  if (window.RehabAlerts) return;
  const C = window.rehab_clinical;
  const {el, button, linkField, table, pairs, notice, errorMessage, panel} = C;
  const field = (name, type, value, options) => {
    const f=C.field(name,{type,value,...(options?{options:options.map(([value,label])=>({value,label}))}:{})});
    if(type==='checkbox'){
      Object.assign(f.wrap.style,{flexDirection:'row',alignItems:'center',gap:'8px'});
      f.input.classList.remove('form-control');Object.assign(f.input.style,{width:'18px',height:'18px',flex:'0 0 18px'});f.wrap.prepend(f.input);
    }
    return f;
  };
  const when=value=>value?String(value).replace('T',' ').split('.')[0]:'—';
  const call = (name, args = {}) => C.api(`rehab.alert_api.${name}`, args);
  const labels = {Draft:'草稿', Enabled:'已启用', Disabled:'已停用', Open:'待确认', Acknowledged:'已确认待处理', Resolved:'已处理',
    'Source Cleared':'来源条件已消退', Normal:'普通', Urgent:'紧急', Self:'本人', Assignee:'任务执行人或医嘱确认人', Selected:'指定人员',
    detect:'建立预警', acknowledge:'确认收到', resolve:'登记处理结果', clear:'条件不再匹配', Assigned:'待执行', 'In Progress':'评估中',
    Scheduled:'已排程', Accepted:'已接单', Pending:'待执行', Admitted:'已入院', Submitted:'已归档'};
  const label = value => labels[value] || value || '—';

  class RehabAlerts {
    constructor(wrapper) {
      this.page = frappe.ui.make_app_page({parent:wrapper, title:'预警中心', single_column:true});
      this.root = el('div', 'rehab-clinical rc-alerts'); this.page.main.append(this.root); this.seq = 0; this.busy = false; this.pageNumber = 1;
      this.refresh = () => { if (frappe.get_route()[0] === 'rehab-alerts' && !this.editor) this.show(); };
      frappe.realtime.on('rehab_alert_inbox_changed', this.refresh);
    }
    go(...parts) {
      this.editor = null;
      const next=['rehab-alerts',...parts];
      if(JSON.stringify(frappe.get_route())===JSON.stringify(next)) this.show();
      else frappe.set_route(...next);
    }
    async perform(fn) {
      if (this.busy) return;
      this.busy = true; this.message.replaceChildren();
      try { await fn(); } catch (error) { this.message.replaceChildren(notice(errorMessage(error), true)); }
      finally { this.busy = false; if(this.refreshAfterBusy){this.refreshAfterBusy=false;this.show();} }
    }
    async show() {
      if (this.busy) { this.refreshAfterBusy=true; return; }
      this.editor = null; const seq = ++this.seq;
      this.root.replaceChildren(); this.message = el('div'); const bar = el('div', 'rc-actions');
      bar.append(button('我的预警', () => { this.pageNumber=1; this.go(); }), button('预警规则', () => this.go('rules')), button('外部通知设置', () => this.go('delivery')), button('刷新', () => this.show()));
      this.body = el('div'); this.root.append(bar, this.message, this.body); this.body.append(notice('正在读取预警信息…'));
      try {
        this.options = await call('get_options'); if(seq !== this.seq) return;
        const [, view, name] = frappe.get_route();
        if (view === 'rule' && name) { const data=await call('get_rule',{name}); if(seq===this.seq) this.ruleView(data); }
        else if (view === 'alert' && name) { const data=await call('get_alert',{name}); if(seq===this.seq) this.alertView(data); }
        else if(view === 'rules') { const data=await call('get_rules'); if(seq===this.seq) this.ruleList(data); }
        else if(view === 'delivery') { const [options,bindings]=await Promise.all([C.api('rehab.alert_delivery_api.get_options'),C.api('rehab.alert_delivery_api.get_bindings')]); if(seq===this.seq) this.deliveryView(options,bindings); }
        else { const data=await call('get_inbox',{status:this.status || null,page:this.pageNumber}); if(seq===this.seq) this.inbox(data); }
      } catch(error) { if(seq===this.seq) this.body.replaceChildren(notice(errorMessage(error),true)); }
    }
    scene(kind) { return this.options.scenes.find(s=>s.kind===kind)?.label || kind; }
    deliveryView(options,data) {
      this.body.replaceChildren();
      const box=panel('外部通知设置','账号先经医院核对，再由本人同意并完成渠道验证。更换应用、公众号凭证或模板配置后须重新验证。');
      box.body.append(notice(options.status));
      const states={'Pending Consent':'待本人同意',Active:'本人已同意',Revoked:'已撤回',Queued:'等待发送验证码',Sending:'正在尝试发送',Accepted:'平台已受理验证码',Failed:'验证发送或校验未通过',Unknown:'发送结果不明',Verified:'本人已验证',Expired:'验证码已过期','Configuration Changed':'配置已变化，须重新验证'};
      const list=el('div','rc-stack');box.body.append(list);this.body.append(box.root);
      const renderBindings=async(company='')=>{
        const result=await C.api('rehab.alert_delivery_api.get_bindings',company?{company}:{});
        if(!list.isConnected)return;
        list.replaceChildren();
        for(const b of result.bindings){
          const row=el('article','rc-stack');
          row.append(el('strong','',`${b.company||'机构权限不可用'} · ${C.userName(b.recipient)} · ${b.channel==='WeCom'?'企业微信':'微信公众号'}`),
            el('p','',`状态：${states[b.status]||b.status}`));
          if(b.consent){
            row.append(el('p','',b.consent.text));
            const yes=field('本人已阅读并同意该渠道提示','checkbox');
            row.append(yes.wrap,button('本人确认',()=>this.perform(async()=>{
              if(!yes.input.checked)throw Error('请先阅读并勾选同意。');
              await C.api('rehab.alert_delivery_api.confirm',{name:b.name,expected_modified:b.modified,policy_digest:b.consent_digest,confirmed:true});await renderBindings(company);
            })));
          }
          if(b.status==='Active'&&b.channel==='WeCom'){
            row.append(el('p','',b.account_verified?`本人渠道验证时间：${when(b.verified_at)}`:
              (b.channel_ready?`渠道验证：${states[b.verification_status]||'尚未验证'}`:'企业微信未启用或配置不可用，当前不发送。')));
            if(b.can_verify){
              row.append(notice('只向已登记账号发送一次验证码。重新申请会使旧验证码和旧验证结果失效；仅验证完成后产生的新预警可发送。'));
              const yes=field('本人要求发送一条企业微信验证码','checkbox');
              row.append(yes.wrap,button(b.account_verified?'重新验证渠道':'申请验证码',()=>this.perform(async()=>{
                if(!yes.input.checked)throw Error('请勾选本人发送要求。');
                const r=await C.api('rehab.wecom_delivery.request_verification',{name:b.name,expected_modified:b.modified,confirmed_send:true});
                await renderBindings(company);this.message.replaceChildren(notice(r.note));
              })));
              if(b.verification_status==='Accepted'&&!b.account_verified){
                const code=field('收到的6位验证码','password');code.input.inputMode='numeric';code.input.maxLength=6;code.input.autocomplete='off';
                row.append(code.wrap,el('p','rc-muted',`有效期至：${when(b.verification_expires_at)}`),button('验证本人渠道',()=>this.perform(async()=>{
                  const value=code.input.value;code.input.value='';
                  const r=await C.api('rehab.wecom_delivery.verify_code',{name:b.name,expected_modified:b.modified,code:value});
                  await renderBindings(company);this.message.replaceChildren(notice(r.verified?'本人渠道验证完成。':`验证码未通过，剩余 ${r.attempts_remaining} 次尝试。`,!r.verified));
                })));
              }
            }
          }
          if(b.status==='Active'&&b.channel==='WeChat Service Account'){
            const oauth={Pending:'等待本人继续微信验证',Queued:'等待后台核对微信身份',Exchanging:'后台正在核对微信身份',Verified:'本人微信已验证',Failed:'微信身份核对未通过',Unknown:'微信身份核对结果不明',Expired:'微信验证已过期',Cancelled:'微信验证已取消','Configuration Changed':'配置已变化，须重新验证'};
            row.append(el('p','',b.account_verified?`本人微信验证时间：${when(b.verified_at)}`:
              (b.channel_ready?`微信验证：${oauth[b.verification_status]||'尚未验证'}`:'微信公众号未启用或配置不可用，当前不发送。')));
            if(b.can_authorize){
              row.append(notice('请在微信内打开本站并登录，在同一登录会话中继续验证。仅核对微信账号，不读取昵称、头像或通讯录。重新发起会使旧验证失效。'));
              const yes=field('本人同意核对当前微信身份','checkbox');
              row.append(yes.wrap,button(b.account_verified?'重新验证本人微信':'发起本人微信验证',()=>this.perform(async()=>{
                if(!yes.input.checked)throw Error('请勾选本人微信身份核对要求。');
                const r=await C.api('rehab.wechat_service_api.begin_verification',{name:b.name,expected_modified:b.modified,confirmed_authorize:true});
                const url=new URL(r.authorization_url);
                if(url.protocol!=='https:'||url.hostname!=='open.weixin.qq.com'||url.pathname!=='/connect/oauth2/authorize')throw Error('微信授权地址无效，请重新读取配置。');
                await renderBindings(company);
                const next=el('a','rc-link','继续验证当前微信身份');next.href=url.href;next.rel='noreferrer';
                this.message.replaceChildren(notice('验证请求已建立。请在当前微信登录会话中继续，5分钟内有效。'),next);
              })));
            }
          }
          if(b.status!=='Revoked'){
            const reason=field('撤回原因','textarea');row.append(reason.wrap,button('撤回绑定',()=>this.perform(async()=>{
              await C.api('rehab.alert_delivery_api.revoke',{name:b.name,expected_modified:b.modified,reason:reason.input.value});await renderBindings(company);
            })));
          }
          list.append(row);
        }
        if(!result.bindings.length)list.append(notice('当前范围没有通知绑定。'));
        if(result.has_more)list.append(notice('仅显示第一页，请缩小机构范围。'));
      };
      renderBindings().catch(e=>this.message.replaceChildren(notice(errorMessage(e),true)));
      if(options.can_register){
        const config=panel('登记已核对的渠道账号','管理员登记实际核对依据；接收人须在自己的账号中确认并验证，登记本身不发送通知。'),
          company=linkField('机构','Company'),recipient=linkField('接收人','User'),
          channel=field('渠道','select','WeCom',options.channels.map(x=>[x.value,x.label])),
          account=field('已核对的渠道账号','password'),evidence=field('账号核对依据','textarea');
        config.body.append(company.wrap,recipient.wrap,channel.wrap,account.wrap,evidence.wrap,button('登记并等待本人同意',()=>this.perform(async()=>{
          await Promise.all([company.ready,recipient.ready]);
          await C.api('rehab.alert_delivery_api.register',{company:company.get(),recipient:recipient.get(),channel_type:channel.input.value,provider_identity:account.input.value,verification_note:evidence.input.value,request_id:'alert_binding_'+crypto.randomUUID().replaceAll('-','')});
          account.input.value='';evidence.input.value='';await renderBindings(company.get());
        }),true),button('查看该机构绑定',()=>this.perform(()=>renderBindings(company.get()))));this.body.append(config.root);
      }
      const queue=panel('我的外部通知记录','平台受理不证明已送达或已读。失败或结果不明均不自动重发；请继续在站内查看处理。');this.body.append(queue.root);
      const status={'Waiting Configuration':'等待派发条件核对',Sending:'发送尝试处理中',Accepted:'平台已受理',Unknown:'结果不明，未自动重发',Failed:'发送未通过',Suppressed:'已停止，未发送'};
      C.api('rehab.alert_delivery_api.get_my_deliveries').then(result=>{
        if(!queue.root.isConnected)return;
        for(const r of result.deliveries){
          const row=el('article','rc-stack');row.dataset.delivery=r.name;row.append(el('strong','',`${r.channel==='WeCom'?'企业微信':'微信公众号'} · ${status[r.status]||r.status}`),el('p','rc-muted',`建立时间：${when(r.created_at)} · 状态时间：${when(r.changed_at)}`));
          const timing=r.dispatch_timing;
          if(timing?.available){
            const seconds=Math.ceil(timing.seconds),waiting=r.status==='Waiting Configuration';
            const text=waiting?(timing.ready?`具备当前派发条件，已排队${seconds}秒。`:`尚未具备当前派发条件，已等待${seconds}秒。`):r.status==='Sending'?`发送尝试处理中，距入队${seconds}秒。`:r.status==='Accepted'?`入队至平台受理耗时${seconds}秒；不表示送达或已读。`:`入队至当前状态耗时${seconds}秒。`;
            row.append(el('p','rc-muted',text));
            if(timing.over_30_seconds&&(timing.ready||r.status==='Accepted'||r.status==='Sending'))row.append(notice('本次排队、发送处理或受理耗时已超过30秒，请核对处理；不会自动重复发送。',true));
            if(waiting&&timing.ready){
              const worker=timing.dispatcher;
              row.append(notice(worker?.available?`最近派发检查：${when(worker.checked_at)}。${worker.state==='Failed'?'派发检查未正常完成，请核对。':worker.state==='Running'?'检查处理中。':worker.state==='Disabled'?'上次检查时未启用，等待新一轮核对。':'检查已运行；最终结果以通知状态为准。'}`:'暂时无法核实近期派发检查，请联系管理人员核对。',!worker?.available||worker.state==='Failed'));
            }
          }else row.append(notice('派发耗时暂不可核对，不推断为及时送达。'));
          if(r.channel==='WeChat Service Account'&&r.status==='Accepted'){
            const p=r.provider_receipt,labels={None:'尚无可关联平台回报',Delivered:'平台回报投递成功',Rejected:'平台回报接收人拒收',Failed:'平台回报投递失败',Unknown:'平台回报状态未知，待核对',Conflict:'平台回报不一致，待核对'};
            row.append(notice(p?.available?`${labels[p.status]||'平台回报待核对'}。平台回报不表示本人已读。`:p?.reason==='too_many_reports'?'回报数量较多，请分页核对；当前不汇总投递结果。':'平台回报暂不可核对；不推断为投递成功或失败。'));
            if(p?.has_history&&(p.available||p.reason==='too_many_reports')){
              const history=el('div');let open=false;
              const load=async(page=1)=>{
                history.replaceChildren(notice('正在核对平台回报…'));
                try{
                  const data=await C.api('rehab.wechat_receipts.get_history',{name:r.name,page});
                  if(!history.isConnected||!open)return;
                  if(data.delivery!==r.name)throw Error('平台回报与当前通知不一致，请刷新。');
                  history.replaceChildren(notice(data.note),table(['平台回报','平台报告时间','系统接收时间'],data.records,e=>[labels[e.status]||'未知状态',when(e.provider_at),when(e.received_at)]));
                  const nav=el('div','rc-actions');if(data.page>1)nav.append(button('上一页回报',()=>this.perform(()=>load(data.page-1))));if(data.has_more)nav.append(button('下一页回报',()=>this.perform(()=>load(data.page+1))));history.append(nav);
                }catch(error){if(history.isConnected)history.replaceChildren(notice(errorMessage(error),true));}
              };
              const toggle=button('查看平台回报',()=>this.perform(async()=>{open=!open;toggle.textContent=open?'收起平台回报':'查看平台回报';if(open)await load();else history.replaceChildren();}));
              row.append(toggle,history);
            }
          }
          queue.body.append(row);
        }
        if(!result.deliveries.length)queue.body.append(notice('当前没有可查看的外部通知记录。'));
        if(result.has_more)queue.body.append(notice('显示最近30条记录。'));
      }).catch(e=>queue.body.append(notice(errorMessage(e),true)));
    }
    inbox(data) {
      this.body.replaceChildren();
      const box=panel('站内预警', '确认表示已经看到提醒；处理说明须另行填写。此处操作不会完成评估、治疗或随访任务。');
      const status=field('状态','select',this.status || '', [['','全部'],['Open','待确认'],['Acknowledged','已确认待处理'],['Resolved','已处理'],['Source Cleared','来源条件已消退']]);
      status.input.addEventListener('change',()=>{this.status=status.input.value;this.pageNumber=1;this.show();}); box.body.append(status.wrap);
      box.body.append(table(['场景','优先级','来源单据','接收人','状态','检测时间','操作'],data.alerts,r=>[this.scene(r.kind),label(r.priority),r.source_name,C.userName(r.recipient),label(r.status),r.detected_at,button('查看',()=>this.go('alert',r.name))]));
      if(!data.alerts.length) box.body.append(notice('当前权限和筛选范围内没有预警。'));
      const nav=el('div','rc-actions'); if(data.page>1) nav.append(button('上一页',()=>{this.pageNumber--;this.show();}));
      if(data.has_more) nav.append(button('下一页',()=>{this.pageNumber++;this.show();})); box.body.append(nav);this.body.append(box.root);
    }
    ruleList(data) {
      this.body.replaceChildren(); const box=panel('可配置预警规则','规则默认是草稿；启用后按规则责任人的当前数据权限扫描，并再次检查接收人的权限。');
      if(data.can_create) box.body.append(button('新增规则',()=>this.ruleEditor()));
      box.body.append(table(['规则','场景','版本','状态','责任人','最近扫描','操作'],data.rules,r=>[r.title,this.scene(r.kind),r.version,label(r.status),C.userName(r.created_by),r.last_scan_at,button('查看规则',()=>this.go('rule',r.name))]));
      if(data.has_more) box.body.append(notice('仅显示最近 100 个版本；更早版本可从规则档案查看。'));
      if(!data.rules.length) box.body.append(notice('尚未配置预警规则。'));
      box.body.append(notice(this.options.wechat.status)); this.body.append(box.root);
    }
    ruleView(data) {
      this.body.replaceChildren(); const r=data.rule, p=data.policy;
      const box=panel(r.title, '启用后的规则版本被冻结。调整阈值或接收人时建立新版本，历史预警保留触发时的规则。');
      box.body.append(pairs([['机构',r.company],['场景',this.scene(r.kind)],['版本',r.version],['状态',label(r.status)],['责任人',C.userName(r.created_by)],['阈值',p.threshold],
        ['未确认升级',p.escalation ? p.escalation.after_minutes+' 分钟后，通知 '+p.escalation.recipients.map(C.userName).join('、') : '未启用'],['回查天数',p.lookback_days],['科室',p.department || '该机构内本人有权查看的科室'],['接收方式',label(p.recipient_mode)],['指定人员',p.recipients.map(C.userName).join('、')],
        ['最近扫描',r.last_scan_at],['本批检查数',r.last_scan_count],['扫描问题',r.last_scan_error],['仍需续扫',r.scan_cursor || r.reconcile_cursor ? '是' : '否']]));
      if(data.can_manage) {
        box.body.append(button('复制为新版本',()=>this.ruleEditor(data)));
        if(r.status==='Draft' || r.status==='Enabled') {
          const reason=field('启停说明','textarea',''); box.body.append(reason.wrap);
          box.body.append(button(r.status==='Draft'?'启用规则':'停用规则',()=>this.perform(async()=>{
            const result=await call('change_rule',{name:r.name,expected_modified:r.modified,action:r.status==='Draft'?'enable':'disable',reason:reason.input.value}); this.ruleView(result);
          })));
        }
        if(r.status==='Enabled') box.body.append(button('立即扫描一批',()=>this.perform(async()=>{
          const result=await call('scan_rule',{name:r.name}); const updated=await call('get_rule',{name:r.name}); this.ruleView(updated);
          this.message.replaceChildren(notice(`本批检查 ${result.checked} 个来源，新建 ${result.created} 条站内预警，升级 ${result.escalated||0} 条。${result.blocked?'规则权限已变化，请查看扫描问题。':''}${result.more_candidates_possible?'还有候选来源需要续扫。':''}`));
        })));
      }
      const monitor=panel('站内预警检测时效','仅按当前可读的已生成预警计算距离触发时间阈值的延迟，不代表客户端展示或外部送达。规则后启用、来源补录及权限变化也可能影响结果。'),today=frappe.datetime.get_today(),from=field('检测开始日期','date',frappe.datetime.add_days(today,-6)),to=field('检测结束日期','date',today),results=el('div');
      monitor.body.append(from.wrap,to.wrap,button('核对检测时效',()=>this.perform(async()=>{const value=await call('detection_monitor',{name:r.name,start:from.input.value,end:to.input.value}),m=value.summary;results.replaceChildren(notice(value.note),pairs([['权限内预警数',m.records],['可计算记录',m.measurable],['不能计算记录',m.unknown],['30秒内生成数',m.within_30_seconds],['中位延迟（秒）',m.p50_seconds],['95分位延迟（秒）',m.p95_seconds],['最大延迟（秒）',m.max_seconds],['最近扫描',value.last_scan_at||'尚无'],['扫描问题',value.last_scan_error||'未记录'],['扫描游标待续',value.scan_incomplete?'是':'否']]));})),results);box.body.append(monitor.root);
      box.body.append(notice('回查范围和分页上限会影响历史数据覆盖与发现时延。站内创建不等于已读；微信及实时性指标尚待接入验收。'));
      this.body.append(box.root);
    }
    ruleEditor(data=null) {
      this.editor=true; this.body.replaceChildren();
      const p=data?.policy || {kind:this.options.scenes.find(s=>s.available)?.kind || '', threshold:0,lookback_days:30,department:'',recipient_mode:'Self',recipients:[],priority:'Normal'};
      const box=panel(data?'建立规则新版本':'新增预警规则','按站点时区计算。日期型逾期在到期日结束后触发；预出院按预计出院日期提前提醒。仅预警，不自动处置患者。');
      const company=linkField('机构','Company',data?.rule.company || ''); const department=linkField('科室（可选）','Medical Department',p.department);
      const title=field('规则名称','text',data?.rule.title || '');
      const kind=field('预警场景','select',p.kind,this.options.scenes.filter(s=>s.available).map(s=>[s.kind,s.label]));
      const threshold=field('阈值','number',p.threshold);threshold.input.min=0;threshold.input.step=1;
      const unit=el('p','rc-muted');const updateUnit=()=>{ const scene=this.options.scenes.find(s=>s.kind===kind.input.value);unit.textContent=(scene?.unit==='days'?'单位：天（日期型规则）':scene?.unit==='event'?'明确事件：阈值必须为 0':'单位：分钟')+(scene?.kind==='QualityCaseSourceStale'?'；分批核对全部可见已核验病例，不以审核日期限制来源变更；接收方式请选本人或指定人员。':scene?.kind==='ScreeningReviewOverdue'?'；按本轮实际匹配事件计时；选择执行人时通知筛查指定收件人。分批扫描全部可见待复核记录，再按事件时间应用回查范围。':scene?.kind==='OrderReviewOverdue'?'；选择执行人时接收者为医嘱指定临床确认人。':['QualityCaseReviewOverdue','QualityReportReviewOverdue','QualityResourceReviewOverdue','QualityDatasetReviewOverdue'].includes(scene?.kind)?'；选择执行人时接收者为指定独立审核人；历史未记录送审时间的单据不会推算超时。'+(scene.kind==='QualityResourceReviewOverdue'?'资源台账属于机构范围，请勿选择科室。':''):scene?.kind==='OrderSignatureOverdue'?'；接收方式请选本人或指定人员，CA 未接入时也可能持续待签章。':'');};updateUnit();kind.input.addEventListener('change',updateUnit);
      const lookback=field('回查范围（天，1–366）','number',p.lookback_days);lookback.input.min=1;lookback.input.max=366;lookback.input.step=1;
      const mode=field('接收方式','select',p.recipient_mode,[['Self','本人'],['Assignee','任务执行人或医嘱确认人'],['Selected','指定人员']]);
      const priority=field('优先级','select',p.priority,[['Normal','普通'],['Urgent','紧急']]);
      const chosen=new Set(p.recipients);const user=field('选择接收人','select','',[['','请选择'],...this.options.users.map(u=>[u.name,u.full_name || C.userName(u.name)])]);
      const chips=el('div','rc-actions');const draw=()=>{chips.replaceChildren();for(const name of chosen) chips.append(button(`${C.userName(name)} ×`,()=>{chosen.delete(name);draw();}));};draw();
      user.input.addEventListener('change',()=>{if(user.input.value){chosen.add(user.input.value);draw();user.input.value='';}});
      const picks=el('div');picks.append(user.wrap,chips); const updateMode=()=>{picks.hidden=mode.input.value!=='Selected';};updateMode();mode.input.addEventListener('change',updateMode);
      const escalation=field('启用未确认升级','checkbox','');escalation.input.checked=!!p.escalation;
      const wait=field('未确认后升级等待分钟数','number',p.escalation?.after_minutes??'');wait.input.min=1;wait.input.max=43200;wait.input.step=1;
      const escalationUsers=new Set(p.escalation?.recipients||[]),escalationUser=field('选择升级接收人','select','',[['','请选择'],...this.options.users.map(u=>[u.name,u.full_name||C.userName(u.name)])]),escalationChips=el('div','rc-actions');
      const drawEscalation=()=>{escalationChips.replaceChildren();for(const name of escalationUsers)escalationChips.append(button(`${C.userName(name)} ×`,()=>{escalationUsers.delete(name);drawEscalation();}));};drawEscalation();
      escalationUser.input.addEventListener('change',()=>{if(escalationUser.input.value){escalationUsers.add(escalationUser.input.value);drawEscalation();escalationUser.input.value='';}});
      const escalationBox=el('div');escalationBox.append(wait.wrap,escalationUser.wrap,escalationChips,notice('仅原预警持续待确认、来源仍匹配且接收人具有当前来源权限时升级；无需重复选择已有原始接收人。'));const updateEscalation=()=>{escalationBox.hidden=!escalation.input.checked;};escalation.input.addEventListener('change',updateEscalation);updateEscalation();
      const values=()=>({kind:kind.input.value,threshold:threshold.input.value===''?null:Number(threshold.input.value),lookback_days:lookback.input.value===''?null:Number(lookback.input.value),department:department.get(),recipient_mode:mode.input.value,recipients:mode.input.value==='Selected'?[...chosen]:[],priority:priority.input.value,...(escalation.input.checked?{escalation:{after_minutes:wait.input.value===''?null:Number(wait.input.value),recipients:[...escalationUsers]}}:{})});
      const preview=el('div');box.body.append(title.wrap,company.wrap,kind.wrap,threshold.wrap,unit,lookback.wrap,department.wrap,mode.wrap,picks,priority.wrap,escalation.wrap,escalationBox);
      const ready=Promise.all([company.ready,department.ready]);
      box.body.append(button('预览一批（不保存）',()=>this.perform(async()=>{
        await ready;const result=await call('preview',{company:company.get(),rules:values()});
        preview.replaceChildren(notice(`检查 ${result.checked} 个来源，匹配 ${result.hits.length} 个。${result.more_candidates_possible?'候选来源可能还有更多。':''}本次未创建预警。`),
          table(['来源','患者编号','可接收人员'],result.hits,r=>[r.source_name,r.patient || '机构或科室质控，不关联单个患者',r.recipients.map(C.userName).join('、') || '无人同时具备所需权限']));
      })));
      const request=crypto.randomUUID().replaceAll('-','');
      box.body.append(button('保存草稿',()=>this.perform(async()=>{
        await ready;const result=await call('create_rule',{company:company.get(),title:title.input.value,rules:values(),request_id:request,copy_from:data?.rule.name || null});
        this.editor=null;frappe.set_route('rehab-alerts','rule',result.rule.name); this.ruleView(result);
      })),preview,notice(this.options.wechat.status));this.body.append(box.root);
    }
    alertView(data) {
      this.body.replaceChildren();const a=data.alert; const box=panel(this.scene(a.kind),'预警依据是明确状态和配置阈值。处理预警不修改来源业务记录，也不证明临床问题已经解决。');
      if(data.facts.escalation)box.body.append(notice('升级提醒：原预警在 '+data.facts.unconfirmed_after_minutes+' 分钟内未确认。确认或处理此提醒不会自动处理原预警或临床任务。'));
      if(a.kind==='QualityCaseSourceStale')box.body.append(notice('此提醒表示当前可核对的病例来源与冻结依据不一致；来源发生变化的确切时间未知，请进入病例复核。'));
      box.body.append(pairs([['状态',label(a.status)],['优先级',label(a.priority)],['患者编号',a.patient || '机构或科室质控，不关联单个患者'],['机构',a.company],['接收人',C.userName(a.recipient)],['检测时间',a.detected_at],
        ['触发时来源状态',label(data.facts.status)],['触发时日期/时间',data.facts.source_time],['已处理说明',a.resolution_note]]));
      box.body.append(button('查看来源单据',()=>a.source_doctype==='Rehab Screening Case'?frappe.set_route('rehab-screening','case',a.source_name):a.source_doctype==='Rehab Quality Case'?frappe.set_route('rehab-quality-cases','case',a.source_name):a.source_doctype==='Rehab Quality Report'?frappe.set_route('rehab-analysis','report',a.source_name):a.source_doctype==='Rehab Quality Resource Ledger'?frappe.set_route('rehab-quality-data','resource',a.source_name):a.source_doctype==='Rehab Quality Dataset'?frappe.set_route('rehab-quality-data','dataset',a.source_name):frappe.set_route('Form',a.source_doctype,a.source_name)));
      if(data.can_acknowledge || data.can_resolve) {
        const note=field('处理说明','textarea','');box.body.append(note.wrap);
        for(const [action,text,allowed] of [['acknowledge','确认收到',data.can_acknowledge],['resolve','记录处理结果',data.can_resolve]]) if(allowed) box.body.append(button(text,()=>this.perform(async()=>{
          const result=await call('handle_alert',{name:a.name,expected_modified:a.modified,action,note:note.input.value});this.alertView(result);
        })));
      }
      box.body.append(table(['操作','人员','时间','说明'],data.history,r=>[label(r.action),C.userName(r.actor),r.event_time,r.note]));this.body.append(box.root);
    }
  }
  window.RehabAlerts=RehabAlerts;
})();
