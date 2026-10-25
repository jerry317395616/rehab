/* Shared renderer: literal text nodes, first-party media, and explicit source links. */
(() => {
  if(window.RehabKnowledgeView)return;
  const el=(tag,cls='',text=null)=>{const n=document.createElement(tag);n.className=cls;if(text!==null)n.textContent=String(text);return n;};
  const mediaUrl=name=>'/api/method/rehab.knowledge_api.media?name='+encodeURIComponent(name);
  const render=(host,content,medias=[],references=[])=>{
    const byName=new Map(medias.map(m=>[m.name,m]));
    const root=el('div','rk-document');root.append(el('p','rk-summary',content.summary));
    for(const block of content.blocks){
      if(block.kind==='Heading')root.append(el('h3','',block.text));
      if(block.kind==='Paragraph')root.append(el('p','rk-paragraph',block.text));
      if(block.kind==='Bullets'){const list=el('ul');for(const item of block.items)list.append(el('li','',item));root.append(list);}
      if(block.kind==='Media'){
        const m=byName.get(block.media);if(!m)continue;const figure=el('figure','rk-media');
        if(m.media_kind==='Image'){const img=el('img');img.src=mediaUrl(m.name);img.alt=block.caption;img.loading='lazy';figure.append(img);}
        else if(m.media_kind==='Video'){const video=el('video');video.src=mediaUrl(m.name);video.controls=true;video.preload='metadata';video.playsInline=true;video.setAttribute('aria-label',block.caption);figure.append(video);
          const unavailable=el('p','rk-public-status','此视频暂时无法播放，可尝试下载或使用支持该格式的浏览器。');unavailable.hidden=true;video.addEventListener('error',()=>{unavailable.hidden=false;});figure.append(unavailable);
          const download=el('a','rk-download','下载视频');download.href=mediaUrl(m.name);download.download=m.name;download.rel='noopener noreferrer';figure.append(download);
        }
        else {const link=el('a','rk-download','下载附件：'+m.title);link.href=mediaUrl(m.name);link.rel='noopener noreferrer';figure.append(link);}
        figure.append(el('figcaption','',block.caption));root.append(figure);
      }
    }
    if(references.length){root.append(el('h3','','资料来源'));const list=el('ol');for(const ref of references){
      const li=el('li');try{const u=new URL(ref.url);if(u.protocol!=='https:')continue;const a=el('a','',ref.title);a.href=u.href;a.target='_blank';a.rel='noopener noreferrer';li.append(a);}catch(_){continue;}
      if(ref.note)li.append(el('span','rk-reference-note',' · '+ref.note));list.append(li);
    }root.append(list);}
    host.append(root);return root;
  };
  window.RehabKnowledgeView={el,render,mediaUrl};
})();
