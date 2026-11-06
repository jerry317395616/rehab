(() => {
  if (window.location.pathname.replace(/\/$/, '') !== '/login') return;
  const mount = () => {
    if (document.getElementById('rehab-auth-help')) return;
    const parent = document.querySelector('.for-login .page-card') || document.querySelector('.for-login');
    if (!parent) return;
    const line = document.createElement('p');
    line.id = 'rehab-auth-help';
    line.style.cssText = 'text-align:center;margin:18px 0 0;font-size:13px';
    const link = document.createElement('a');
    link.href = '/rehab-login-help';
    link.textContent = '医院账号登录异常 · 查看核实指引';
    line.append(link);
    parent.append(line);
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', mount);
  else mount();
})();
