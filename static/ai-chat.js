(() => {
  const STORE = 'trantu_ai_conversations_v1';
  const form = document.getElementById('ai-form');
  const input = document.getElementById('ai-input');
  const sendButton = document.getElementById('ai-send');
  const messagesEl = document.getElementById('ai-messages');
  const welcome = document.getElementById('ai-welcome');
  const historyEl = document.getElementById('ai-history');
  const newChatButton = document.getElementById('ai-new-chat');
  let conversations = loadStore();
  let activeId = null;
  let busy = false;

  function loadStore() {
    try {
      const value = JSON.parse(localStorage.getItem(STORE) || '[]');
      return Array.isArray(value) ? value : [];
    } catch (_) { return []; }
  }
  function saveStore() {
    try { localStorage.setItem(STORE, JSON.stringify(conversations.slice(0, 35))); } catch (_) {}
  }
  function makeId() { return Date.now().toString(36) + Math.random().toString(36).slice(2, 8); }
  function current() { return conversations.find(item => item.id === activeId); }
  function escapeHtml(value) {
    return String(value).replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
  }
  function markdown(value) {
    let source = escapeHtml(value);
    const blocks = [];
    source = source.replace(/```([\w+#.-]*)\n([\s\S]*?)```/g, (_, lang, code) => {
      const token = '%%CODE' + blocks.length + '%%';
      blocks.push('<pre><code>' + code.replace(/\n$/, '') + '</code></pre>');
      return token;
    });
    source = source.replace(/\`([^\`]+)\`/g, '<code>$1</code>');
    source = source.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
    source = source.replace(/^### (.+)$/gm, '<h3>$1</h3>').replace(/^## (.+)$/gm, '<h2>$1</h2>');
    source = source.replace(/^[-*] (.+)$/gm, '• $1');
    source = source.replace(/\n/g, '<br>');
    source = source.replace(/%%CODE(\d+)%%/g, (_, i) => blocks[Number(i)]);
    return source;
  }
  function renderHistory() {
    historyEl.innerHTML = '';
    conversations.forEach(item => {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'ai-history-item' + (item.id === activeId ? ' active' : '');
      button.textContent = item.title || 'Cuộc trò chuyện mới';
      button.title = button.textContent;
      button.addEventListener('click', () => openChat(item.id));
      historyEl.appendChild(button);
    });
  }
  function typesetMath() {
    if (window.MathJax && window.MathJax.typesetPromise) {
      window.MathJax.typesetPromise([messagesEl]).catch(() => {});
    }
  }
  window.addEventListener('load', typesetMath);

  function renderMessages() {
    const chat = current();
    messagesEl.innerHTML = '';
    const hasMessages = !!(chat && chat.messages.length);
    welcome.hidden = hasMessages;
    if (!hasMessages) return;
    chat.messages.forEach(message => addMessage(message.role, message.content));
    typesetMath();
    scrollBottom();
  }
  function addMessage(role, content) {
    const row = document.createElement('article');
    row.className = 'ai-message ' + role;
    const avatar = document.createElement('div');
    avatar.className = 'ai-avatar';
    avatar.textContent = role === 'user' ? 'Bạn' : 'λ';
    const body = document.createElement('div');
    body.className = 'ai-message-body';
    const name = document.createElement('div');
    name.className = 'ai-message-name';
    name.textContent = role === 'user' ? 'Bạn' : 'TranTu AI';
    const text = document.createElement('div');
    text.className = 'ai-message-content';
    text.innerHTML = markdown(content);
    body.append(name, text);
    row.append(avatar, body);
    messagesEl.appendChild(row);
  }
  function scrollBottom() {
    const scroller = document.getElementById('ai-conversation');
    requestAnimationFrame(() => { scroller.scrollTop = scroller.scrollHeight; });
  }
  function openChat(id) {
    activeId = id;
    renderHistory();
    renderMessages();
  }
  function newChat() {
    const chat = {id: makeId(), title: 'Cuộc trò chuyện mới', messages: [], updated: Date.now()};
    conversations.unshift(chat);
    activeId = chat.id;
    saveStore();
    renderHistory();
    renderMessages();
    input.focus();
  }
  function setBusy(value) {
    busy = value;
    sendButton.disabled = value;
    input.disabled = value;
    sendButton.innerHTML = value ? '<span class="ai-typing">···</span>' : '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 19V5M6 11l6-6 6 6"/></svg>';
  }
  async function sendMessage(text) {
    const value = text.trim();
    if (!value || busy) return;
    if (!activeId || !current()) newChat();
    const chat = current();
    chat.messages.push({role: 'user', content: value});
    if (chat.messages.length === 1) chat.title = value.length > 34 ? value.slice(0, 34) + '…' : value;
    chat.updated = Date.now();
    saveStore();
    renderHistory();
    renderMessages();
    input.value = '';
    input.style.height = 'auto';
    const typing = document.createElement('article');
    typing.className = 'ai-message assistant';
    typing.innerHTML = '<div class="ai-avatar">λ</div><div class="ai-message-body"><div class="ai-message-name">TranTu AI</div><div class="ai-typing">Đang suy nghĩ</div></div>';
    messagesEl.appendChild(typing);
    scrollBottom();
    setBusy(true);
    try {
      const response = await fetch('/api/ai/chat', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        credentials: 'same-origin',
        body: JSON.stringify({messages: chat.messages})
      });
      const data = await response.json().catch(() => ({}));
      typing.remove();
      if (!response.ok) throw new Error(data.error || 'Không gửi được tin nhắn.');
      chat.messages.push({role: 'assistant', content: data.reply});
      chat.updated = Date.now();
      saveStore();
      renderMessages();
      renderHistory();
    } catch (error) {
      typing.remove();
      const errorBox = document.createElement('div');
      errorBox.className = 'ai-error';
      errorBox.textContent = error.message || 'Đã xảy ra lỗi.';
      messagesEl.appendChild(errorBox);
      scrollBottom();
    } finally {
      setBusy(false);
      input.focus();
    }
  }

  form.addEventListener('submit', event => {
    event.preventDefault();
    sendMessage(input.value);
  });
  input.addEventListener('keydown', event => {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      form.requestSubmit();
    }
  });
  input.addEventListener('input', () => {
    input.style.height = 'auto';
    input.style.height = Math.min(input.scrollHeight, 180) + 'px';
  });
  newChatButton.addEventListener('click', newChat);
  document.querySelectorAll('[data-prompt]').forEach(button => {
    button.addEventListener('click', () => {
      input.value = button.dataset.prompt;
      input.focus();
      input.dispatchEvent(new Event('input'));
    });
  });
  if (conversations.length) {
    conversations.sort((a,b) => (b.updated || 0) - (a.updated || 0));
    openChat(conversations[0].id);
  } else {
    activeId = null;
    renderHistory();
  }
})();