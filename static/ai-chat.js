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
  let historyConsented = false;
  let pendingImage = null;
  let pendingImageName = '';
  let webSearchEnabled = false;
  const uploadTrigger = document.getElementById('ai-upload-trigger');
  const uploadInput = document.getElementById('ai-upload-image');
  const webSearchButton = document.getElementById('ai-web-search');
  uploadTrigger.addEventListener('click', () => uploadInput.click());
  uploadInput.addEventListener('change', () => {
    const file = uploadInput.files && uploadInput.files[0];
    if (!file) return;
    if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type) || file.size > 5 * 1024 * 1024) {
      alert('Chỉ hỗ trợ ảnh JPG, PNG hoặc WEBP tối đa 5 MB.');
      uploadInput.value = '';
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      pendingImage = String(reader.result || '');
      pendingImageName = file.name;
      uploadTrigger.textContent = '▧ ' + file.name + ' (đã chọn)';
      input.placeholder = 'Nhập câu hỏi về ảnh hoặc nhấn Gửi để AI tự phân tích...';
      input.focus();
    };
    reader.onerror = () => alert('Không đọc được tệp ảnh. Hãy thử lại.');
    reader.readAsDataURL(file);
  });
  webSearchButton.addEventListener('click', () => {
    webSearchEnabled = !webSearchEnabled;
    webSearchButton.setAttribute('aria-pressed', String(webSearchEnabled));
    webSearchButton.textContent = webSearchEnabled ? '⌕ Tìm dẫn chứng: Bật' : '⌕ Tìm dẫn chứng: Tắt';
    webSearchButton.classList.toggle('active', webSearchEnabled);
  });
  const notice = document.getElementById('ai-history-notice');
  const consentButton = document.getElementById('ai-history-consent');
  const sendServerHistory = async chat => {
    if (!historyConsented || !chat || !chat.messages.length) return;
    const response = await fetch('/api/ai/history', {
      method: 'POST', credentials: 'same-origin',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({id: chat.id, title: chat.title || 'Cuộc trò chuyện mới', messages: chat.messages})
    });
    if (!response.ok) {
      const data = await response.json().catch(() => ({}));
      throw new Error(data.error || 'Không lưu được lịch sử trò chuyện.');
    }
  };
  async function initializeServerHistory() {
    try {
      const response = await fetch('/api/ai/history', {credentials: 'same-origin', cache: 'no-store'});
      if (!response.ok) throw new Error('Không tải được trạng thái lưu lịch sử.');
      const data = await response.json();
      historyConsented = !!data.consented;
      if (historyConsented) {
        notice.hidden = true;
        const serverChats = Array.isArray(data.conversations) ? data.conversations : [];
        // Never migrate browser-local legacy chats: localStorage is shared across
        // accounts in one browser and could otherwise expose another user's data.
        conversations = serverChats;
        saveStore();
        if (conversations.length) openChat(conversations[0].id);
        else { activeId = null; renderHistory(); }
      } else {
        notice.hidden = false;
        sendButton.disabled = true;
        newChatButton.disabled = true;
        input.disabled = true;
        renderHistory();
      }
    } catch (error) {
      notice.hidden = false;
      sendButton.disabled = true;
      newChatButton.disabled = true;
      input.disabled = true;
      notice.firstChild.textContent = 'Không thể xác minh trạng thái lưu lịch sử. Hãy tải lại trang để thử lại. ';
    }
  }
  consentButton.addEventListener('click', async () => {
    consentButton.disabled = true;
    try {
      const response = await fetch('/api/ai/history/consent', {method:'POST', credentials:'same-origin'});
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.error || 'Không lưu được xác nhận.');
      historyConsented = true;
      notice.hidden = true;
      sendButton.disabled = false;
      newChatButton.disabled = false;
      input.disabled = false;
      await initializeServerHistory();
      input.focus();
    } catch (error) {
      consentButton.disabled = false;
      alert(error.message);
    }
  });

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
    // Reuse the current empty draft instead of creating duplicate blank chats.
    const activeChat = current();
    if (activeChat && activeChat.messages.length === 0) {
      input.focus();
      return;
    }
    // If there is already an empty draft in history, switch back to it.
    const emptyDraft = conversations.find(item => item.messages.length === 0);
    if (emptyDraft) {
      openChat(emptyDraft.id);
      input.focus();
      return;
    }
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
  function addImageAttachmentPreview(dataUrl, filename) {
    const userBodies = messagesEl.querySelectorAll('.ai-message.user .ai-message-body');
    const lastUserMessage = userBodies[userBodies.length - 1];
    if (!lastUserMessage || !dataUrl) return;
    const image = document.createElement('img');
    image.src = dataUrl;
    image.alt = 'Ảnh đính kèm: ' + (filename || 'ảnh tải lên');
    image.className = 'ai-upload-preview';
    image.loading = 'lazy';
    lastUserMessage.appendChild(image);
  }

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
    const imageForRequest = pendingImage;
    const value = text.trim() || (imageForRequest ? 'Hãy phân tích nội dung trong ảnh này, đọc rõ đề bài và hướng dẫn tôi.' : '');
    if ((!value && !imageForRequest) || busy) return;
    // Detect natural-language image requests typed directly into the main chat.
    const imageRequest = /^(?:hãy\s+)?(?:tạo|vẽ|generate)\s+(?:cho\s+tôi\s+)?(?:một\s+)?(?:bức\s+)?(?:ảnh|hình|image|picture)\b/i.test(value);
    if (!activeId || !current()) newChat();
    const chat = current();
    chat.messages.push({role: 'user', content: value});
    if (chat.messages.length === 1) chat.title = value.length > 34 ? value.slice(0, 34) + '…' : value;
    chat.updated = Date.now();
    saveStore();
    if (historyConsented) sendServerHistory(chat).catch(error => console.warn(error));
    renderHistory();
    renderMessages();
    if (imageForRequest) addImageAttachmentPreview(imageForRequest, pendingImageName);
    input.value = '';
    input.style.height = 'auto';
    const typing = document.createElement('article');
    typing.className = 'ai-message assistant';
    typing.innerHTML = '<div class="ai-avatar">λ</div><div class="ai-message-body"><div class="ai-message-name">TranTu AI</div><div class="ai-typing">Đang suy nghĩ</div></div>';
    messagesEl.appendChild(typing);
    scrollBottom();
    setBusy(true);
    try {
      if (imageRequest && !imageForRequest) {
        typing.remove();
        await generateImage(value.replace(/^(?:hãy\s+)?(?:tạo|vẽ|generate)\s+(?:cho\s+tôi\s+)?(?:một\s+)?(?:bức\s+)?(?:ảnh|hình|image|picture)\s*/i, '').trim() || value);
        chat.messages.push({role: 'assistant', content: 'Đã tạo ảnh theo mô tả của bạn.'});
        chat.updated = Date.now();
        saveStore();
        if (historyConsented) sendServerHistory(chat).catch(error => console.warn(error));
        renderHistory();
        return;
      }
      const response = await fetch('/api/ai/chat', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        credentials: 'same-origin',
        body: JSON.stringify({messages: chat.messages, image: imageForRequest || null, web_search: webSearchEnabled})
      });
      const data = await response.json().catch(() => ({}));
      typing.remove();
      if (!response.ok) throw new Error(data.error || 'Không gửi được tin nhắn.');
      chat.messages.push({role: 'assistant', content: data.reply});
      if (imageForRequest && pendingImage === imageForRequest) {
        pendingImage = null; pendingImageName = ''; uploadInput.value = '';
        uploadTrigger.textContent = '▧ Đọc ảnh';
        input.placeholder = 'Nhắn tin cho TranTu AI...';
      }
      chat.updated = Date.now();
      saveStore();
      if (historyConsented) await sendServerHistory(chat);
      renderMessages();
      if (imageForRequest) addImageAttachmentPreview(imageForRequest, pendingImageName);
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
  const imagePanel = document.getElementById('ai-image-panel');
  const openImageButton = document.getElementById('ai-open-image');
  function closeToolPanels() { imagePanel.hidden = true; }
  openImageButton.addEventListener('click', () => {
    const show = imagePanel.hidden;
    closeToolPanels();
    imagePanel.hidden = !show;
    if (show) imagePrompt.focus();
  });
  document.querySelectorAll('[data-close-tools]').forEach(button => button.addEventListener('click', closeToolPanels));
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
  activeId = null;
  renderHistory();
  initializeServerHistory();
})();