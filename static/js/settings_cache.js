// ═══ 缓存清理 ═══
function fmtSize(n) {
  if (n >= 1073741824) return (n / 1073741824).toFixed(2) + ' GB';
  if (n >= 1048576) return (n / 1048576).toFixed(1) + ' MB';
  return Math.round(n / 1024) + ' KB';
}
document.getElementById('nav-clean').addEventListener('click', async (e) => {
  e.preventDefault();
  if (!confirm('清理缓存？将删除漫画图片缓存、搜索/目录缓存与日志，释放磁盘空间（不影响已下载书籍）。')) return;
  try {
    const r = await fetch('/api/cache/clean', {method: 'POST',
      headers: {'Content-Type': 'application/json'}, body: JSON.stringify({scope: 'cache'})});
    const d = await r.json();
    if (!d.ok) throw new Error(d.error || '清理失败');
    const items = (d.cleaned || []).map(i => i.name + '（' + fmtSize(i.size) + '）').join('、');
    toast('✓ 已释放 ' + fmtSize(d.freed) + (items ? '：' + items : ''), 'ok');
  } catch (err) {
    toast('⚠ 清理失败: ' + (err.message || err), 'error');
  }
});
