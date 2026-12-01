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
  const md = window.markdownit ? window.markdownit({
    html: false, linkify: true, breaks: true, typographer: false, tables: true
  }) : null;

  function markdown(value) {
    // Normalize literal HTML line breaks sometimes emitted inside Markdown tables.
    const normalized = String(value).replace(/<br\s*\/?\s*>/gi, "  \n");
    const rendered = md ? md.render(normalized) : escapeHtml(normalized).replace(/\n/g, "<br>");
    return window.DOMPurify
      ? window.DOMPurify.sanitize(rendered, {USE_PROFILES: {html: true}})
      : rendered;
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
  async function generateImage(prompt) {
    const response = await fetch('/api/ai/image', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      credentials: 'same-origin',
      body: JSON.stringify({prompt})
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.error || 'Không tạo được ảnh.');
    addGeneratedImage(data.image, prompt);
  }

  async function sendMessage(text) {
    const value = text.trim();
    if (!value || busy) return;
    // Detect natural-language image requests typed directly into the main chat.
    const imageRequest = /^(?:hãy\s+)?(?:tạo|vẽ|generate)\s+(?:cho\s+tôi\s+)?(?:một\s+)?(?:bức\s+)?(?:ảnh|hình|image|picture)\b/i.test(value);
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
      if (imageRequest) {
        await generateImage(value.replace(/^(?:hãy\s+)?(?:tạo|vẽ|generate)\s+(?:cho\s+tôi\s+)?(?:một\s+)?(?:bức\s+)?(?:ảnh|hình|image|picture)\s*/i, '').trim() || value);
        chat.messages.push({role: 'assistant', content: 'Đã tạo ảnh theo mô tả của bạn.'});
        chat.updated = Date.now();
        saveStore();
        renderHistory();
        return;
      }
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

  const imagePrompt = document.getElementById('ai-image-prompt');
  const imageButton = document.getElementById('ai-image-generate');
  const videoPrompt = document.getElementById('ai-video-prompt');
  const videoMode = document.getElementById('ai-video-mode');
  const videoImageUrl = document.getElementById('ai-video-image-url');
  const videoSeconds = document.getElementById('ai-video-seconds');
  const videoButton = document.getElementById('ai-video-generate');
  const imagePanel = document.getElementById('ai-image-panel');
  const videoPanel = document.getElementById('ai-video-panel');
  const openImageButton = document.getElementById('ai-open-image');
  const openVideoButton = document.getElementById('ai-open-video');
  function closeToolPanels() { imagePanel.hidden = true; videoPanel.hidden = true; }
  openImageButton.addEventListener('click', () => { const show = imagePanel.hidden; closeToolPanels(); imagePanel.hidden = !show; if (show) imagePrompt.focus(); });
  openVideoButton.addEventListener('click', () => { const show = videoPanel.hidden; closeToolPanels(); videoPanel.hidden = !show; if (show) videoPrompt.focus(); });
  document.querySelectorAll('[data-close-tools]').forEach(button => button.addEventListener('click', closeToolPanels));

  function addGeneratedImage(dataUrl, prompt) {
    const row = document.createElement('article');
    row.className = 'ai-message assistant';
    const avatar = document.createElement('div');
    avatar.className = 'ai-avatar';
    avatar.textContent = 'λ';
    const body = document.createElement('div');
    body.className = 'ai-message-body';
    const name = document.createElement('div');
    name.className = 'ai-message-name';
    name.textContent = 'TranTu AI · Ảnh được tạo';
    const caption = document.createElement('p');
    caption.className = 'ai-image-caption';
    caption.textContent = prompt;
    const image = document.createElement('img');
    image.className = 'ai-generated-image';
    image.alt = prompt;
    image.loading = 'lazy';
    image.src = dataUrl;
    body.append(name, caption, image);
    row.append(avatar, body);
    messagesEl.appendChild(row);
    scrollBottom();
  }

  imageButton.addEventListener('click', async () => {
    const prompt = imagePrompt.value.trim();
    if (!prompt || busy) {
      if (!prompt) imagePrompt.focus();
      return;
    }
    const originalLabel = imageButton.textContent;
    imageButton.disabled = true;
    imageButton.textContent = 'Đang tạo ảnh…';
    const status = document.createElement('div');
    status.className = 'ai-image-status';
    status.textContent = 'TranTu AI đang tạo ảnh, có thể mất một lúc…';
    messagesEl.appendChild(status);
    scrollBottom();
    try {
      await generateImage(prompt);
      status.remove();
      imagePrompt.value = '';
      closeToolPanels();
    } catch (error) {
      status.textContent = error.message || 'Đã xảy ra lỗi khi tạo ảnh.';
      status.classList.add('ai-error');
    } finally {
      imageButton.disabled = false;
      imageButton.textContent = originalLabel;
    }
  });


  function addGeneratedVideo(url, prompt) {
    const row = document.createElement('article');
    row.className = 'ai-message assistant';
    const avatar = document.createElement('div');
    avatar.className = 'ai-avatar';
    avatar.textContent = 'λ';
    const body = document.createElement('div');
    body.className = 'ai-message-body';
    const name = document.createElement('div');
    name.className = 'ai-message-name';
    name.textContent = 'TranTu AI · Video được tạo';
    const caption = document.createElement('p');
    caption.className = 'ai-image-caption';
    caption.textContent = prompt;
    const video = document.createElement('video');
    video.className = 'ai-generated-video';
    video.controls = true;
    video.preload = 'metadata';
    video.src = url;
    body.append(name, caption, video);
    row.append(avatar, body);
    messagesEl.appendChild(row);
    scrollBottom();
  }

  videoMode.addEventListener('change', () => {
    videoImageUrl.hidden = videoMode.value !== 'keyframe';
    videoImageUrl.required = videoMode.value === 'keyframe';
  });
  videoButton.addEventListener('click', async () => {
    const prompt = videoPrompt.value.trim();
    const mode = videoMode.value;
    const imageUrl = videoImageUrl.value.trim();
    if (!prompt || busy) {
      if (!prompt) videoPrompt.focus();
      return;
    }
    if (mode === 'keyframe' && !imageUrl) {
      videoImageUrl.focus();
      return;
    }
    const originalLabel = videoButton.textContent;
    videoButton.disabled = true;
    videoButton.textContent = 'Đang gửi…';
    const statusBox = document.createElement('div');
    statusBox.className = 'ai-image-status';
    statusBox.textContent = 'Đang gửi yêu cầu tạo video…';
    messagesEl.appendChild(statusBox);
    scrollBottom();
    try {
      const createResponse = await fetch('/api/ai/video', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        credentials: 'same-origin',
        body: JSON.stringify({
          prompt, mode, image_url: imageUrl,
          seconds: videoSeconds.value,
          aspect_ratio: '16:9'
        })
      });
      const created = await createResponse.json().catch(() => ({}));
      if (!createResponse.ok) throw new Error(created.error || 'Không gửi được yêu cầu tạo video.');
      const videoId = created.task_id || created.video_id;
      let completedUrl = null;
      const deadline = Date.now() + 16 * 60 * 1000;
      while (Date.now() < deadline) {
        await new Promise(resolve => setTimeout(resolve, 3000));
        const statusResponse = await fetch('/api/ai/video/status?video_id=' + encodeURIComponent(videoId), {
          credentials: 'same-origin'
        });
        const status = await statusResponse.json().catch(() => ({}));
        if (!statusResponse.ok) throw new Error(status.error || 'Không kiểm tra được tiến độ video.');
        if (status.status === 'queued') {
          const attemptText = status.queue_attempt
            ? ' (lần thử ' + status.queue_attempt + '/' + (status.queue_max_attempts || 6) + ')'
            : '';
          statusBox.textContent = (status.message || 'Đang chờ Agnes nhận yêu cầu…') + attemptText;
          continue;
        }
        statusBox.textContent = 'Đang tạo video… ' + Math.max(0, Math.min(100, Number(status.progress) || 0)) + '%';
        if (status.status === 'completed' && status.url) {
          completedUrl = status.url;
          break;
        }
        if (status.status === 'failed') throw new Error(status.error || 'Agnes không tạo được video này.');
      }
      if (!completedUrl) throw new Error('Yêu cầu vẫn đang chờ xử lý. Hãy mở lại sau ít phút; không cần gửi yêu cầu mới ngay.');
      statusBox.remove();
      addGeneratedVideo(completedUrl, prompt);
      videoPrompt.value = '';
      closeToolPanels();
      videoImageUrl.value = '';
    } catch (error) {
      statusBox.textContent = error.message || 'Đã xảy ra lỗi khi tạo video.';
      statusBox.classList.add('ai-error');
    } finally {
      videoButton.disabled = false;
      videoButton.textContent = originalLabel;
    }
  });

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