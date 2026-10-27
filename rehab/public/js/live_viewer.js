/* Approved course projection only; no clinical context, browser storage or external embeds. */
(() => {
  'use strict';
  const el=window.RehabLiveElement,host=document.getElementById('rehab-live-content');if(!host)return;
  let player,sequence=0,page=1;
  const button=(text,fn)=>{const b=el('button',text);b.type='button';b.onclick=fn;return b;};
  const states={Approved:'即将开课',Live:'正在直播',Ended:'课程已结束'};
  async function show(){
    const current=++sequence;player?.destroy();player=null;host.replaceChildren(el('p','正在读取课程…','rl-status'));
    const name=new URLSearchParams(location.search).get('course');
    if(name){
      const back=button('返回课程目录',()=>{history.pushState(null,'',location.pathname);show();});
      const details=el('div','','rl-course-details'),video=el('div'),retry=button('刷新课程',show);
      host.replaceChildren(back,details,video,retry);
      player=new RehabLivePlayer(video,name,{onCourse:d=>{
        if(current!==sequence)return;
        details.replaceChildren(el('h2',d.title),el('p',`${d.presenter} · ${states[d.status]||d.status}`,'rl-kicker'),
          el('p',`${d.starts_at} 至 ${d.ends_at}（${d.timezone}）`,'rl-status'),el('p',d.summary,'rl-prose'));
      },onDenied:()=>{if(current===sequence)details.replaceChildren(el('h2','课程观看'),el('p','请使用获授权的账号登录，并确认课程仍在发布有效期内。','rl-status'));}});
      return;
    }
    try{
      const r=await fetch('/api/method/rehab.live_public.catalog?'+new URLSearchParams({page_number:page}),{credentials:'same-origin',cache:'no-store'});
      if(!r.ok)throw Error();const {message:d}=await r.json();if(current!==sequence)return;if(!d)throw Error();
      host.replaceChildren();const grid=el('div','','rl-grid');
      for(const c of d.rows){const card=el('article','','rl-card');card.append(el('p',(c.audience==='Public'?'公开课程':'受邀课程')+' · '+(states[c.status]||c.status),'rl-kicker'),
        el('h2',c.title),el('p',c.presenter),el('p',`${c.starts_at}（${c.timezone}）`,'rl-status'),
        button(c.replay_available?'观看回放':'进入课程',()=>{history.pushState(null,'',location.pathname+'?course='+encodeURIComponent(c.name));show();}));grid.append(card);}
      host.append(grid);if(!d.rows.length)host.append(el('p','当前没有可观看的课程。受邀课程请使用获授权账号登录查看。','rl-status'));
      const nav=el('nav','','rl-actions');nav.setAttribute('aria-label','课程分页');if(page>1)nav.append(button('上一页',()=>{page--;show();}));if(d.has_more)nav.append(button('下一页',()=>{page++;show();}));host.append(nav,button('刷新目录',show));
    }catch(_){if(current===sequence)host.replaceChildren(el('p','课程暂时无法读取，请稍后刷新。','rl-status'),button('重新读取',show));}
  }
  window.addEventListener('popstate',show);window.addEventListener('pageshow',e=>{if(e.persisted)show();});
  const logout=document.getElementById('rl-logout');if(logout)logout.onclick=async()=>{
    player?.destroy();host.replaceChildren();
    try{const r=await fetch('/api/method/logout',{method:'POST',credentials:'same-origin',headers:{'X-Frappe-CSRF-Token':document.querySelector('meta[name=csrf-token]').content}});if(!r.ok)throw Error();location.replace('/rehab-live');}
    catch(_){host.replaceChildren(el('p','退出尚未完成，请重试。','rl-status'));}
  };
  show();
})();
