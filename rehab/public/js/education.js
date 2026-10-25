/* Public projection includes no patient or internal editorial metadata. */
(() => {
  const {el,render}=window.RehabKnowledgeView,host=document.getElementById('rehab-education-content');
  if(!host)return;let seq=0,page=1,query='';
  const api=async(name,args={})=>{const params=new URLSearchParams(args);const response=await fetch('/api/method/rehab.knowledge_api.'+name+'?'+params,{cache:'no-store',credentials:'same-origin'});if(!response.ok)throw Error('资料暂不可用、已撤回或已到复审日期。');const data=await response.json();if(!data.message)throw Error('暂时无法读取资料。');return data.message;};
  const button=(label,fn)=>{const n=el('button','',label);n.type='button';n.addEventListener('click',fn);return n;};
  async function show(){const current=++seq;host.replaceChildren(el('p','rk-public-status','正在读取宣教资料…'));try{
    const name=new URLSearchParams(location.search).get('article');
    if(name){const data=await api('public_article_detail',{name});if(current!==seq)return;host.replaceChildren();
      host.append(button('返回宣教目录',()=>{history.pushState(null,'',location.pathname);show();}),el('h2','',data.article.title),
        el('p','rk-public-status',`${data.review_status} · 版本 ${data.article.version} · 复审日期 ${data.article.review_due_on}`));render(host,data.content,data.media,data.references);
    }else{const data=await api('public_catalog',{page,search:query});if(current!==seq)return;host.replaceChildren();
      const form=el('form','rk-toolbar'),input=el('input');input.type='search';input.placeholder='搜索训练、护理或疾病预防知识';input.value=query;input.setAttribute('aria-label','搜索宣教');
      const submit=el('button','','搜索');submit.type='submit';form.append(input,submit);form.addEventListener('submit',e=>{e.preventDefault();query=input.value;page=1;show();});host.append(form);
      const cards=el('div','rk-cards');for(const article of data.articles){const card=el('article','rk-card');card.append(el('h2','',article.title),el('p','rk-public-status',article.category+' · 复审日期 '+article.review_due_on),button('阅读宣教',()=>{history.pushState(null,'',location.pathname+'?article='+encodeURIComponent(article.name));show();}));cards.append(card);}host.append(cards);
      if(!data.articles.length)host.append(el('p','rk-public-status','当前没有已审核且在有效期内的公开宣教资料。'));
      const nav=el('div','rk-toolbar');if(page>1)nav.append(button('上一页',()=>{page--;show();}));if(data.has_more)nav.append(button('下一页',()=>{page++;show();}));host.append(nav);
    }
  }catch(error){if(current===seq){const n=el('p','',error.message);n.setAttribute('role','alert');host.replaceChildren(n);}}}
  window.addEventListener('popstate',show);show();
})();
