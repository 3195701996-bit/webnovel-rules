(() => {
    const panel = document.getElementById('licensed-reading');
    const button = panel.querySelector('button');
    const status = panel.querySelector('[role=status]');
    panel.addEventListener('toggle', async () => {
        if (!panel.open || !button.hidden) return;
        try {
            const response = await fetch('/api/licensed-reading', {cache: 'no-store'});
            const data = await response.json();
            button.hidden = !data.available;
            status.textContent = data.available ? '文件留在本机。阅读进度保存在 Thorium 书库。' : data.guidance;
        } catch {
            status.textContent = '请在本机授权阅读器中导入本地 EPUB。';
        }
    });
    button.addEventListener('click', async () => {
        button.disabled = true;
        status.textContent = '请在系统文件选择框中选择本人获许可的 EPUB。';
        try {
            const response = await fetch('/api/licensed-reading', {
                method: 'POST', headers: {'X-Local-Book': 'choose'}
            });
            status.textContent = (await response.json()).message;
        } catch {
            status.textContent = '无法连接本机书架，请重试。';
        } finally {
            button.disabled = false;
        }
    });
})();
