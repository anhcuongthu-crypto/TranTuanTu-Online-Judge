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
  let pendingImage = null;
  let pendingImageName = '';
  let pendingDocumentText = '';
  let pendingDocumentName = '';
  let webSearchEnabled = false;
  const uploadTrigger = document.getElementById('ai-upload-trigger');
  const uploadInput = document.getElementById('ai-upload-image');
  const documentTrigger = document.getElementById('ai-document-trigger');
  const documentInput = document.getElementById('ai-upload-document');
  documentTrigger.addEventListener('click', () => documentInput.click());
  documentInput.addEventListener('change', async () => {
    const file = documentInput.files && documentInput.files[0];
    if (!file) return;
    if (file.size > 8 * 1024 * 1024) {
      alert('Tài liệu tối đa 8 MB.');
      documentInput.value = '';
      return;
    }
    const originalLabel = documentTrigger.textContent;
    documentTrigger.disabled = true;
    documentTrigger.textContent = 'Đang đọc tài liệu…';
    try {
      const formData = new FormData();
      formData.append('file', file);
      const response = await fetch('/api/ai/document', {
        method: 'POST', credentials: 'same-origin', body: formData
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.error || 'Không đọc được tài liệu.');
      pendingDocumentText = data.text || '';
      pendingDocumentName = data.filename || file.name;
      documentTrigger.textContent = '▤ ' + pendingDocumentName + ' (đã đọc)';
      input.placeholder = 'Đặt câu hỏi về tài liệu hoặc nhấn Gửi để AI phân tích...';
      input.focus();
    } catch (error) {
      alert(error.message || 'Không đọc được tài liệu.');
      documentInput.value = '';
      documentTrigger.textContent = originalLabel;
    } finally {
      documentTrigger.disabled = false;
    }
  });
  const webSearchButton = document.getElementById('ai-web-search');
  const modeSelect = document.getElementById('ai-mode');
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
  const sendServerHistory = async chat => {
    if (!chat || !chat.messages.length) return;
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
      if (!response.ok) throw new Error('Không tải được lịch sử trò chuyện.');
      const data = await response.json();
      // Keep history scoped to the signed-in account; never migrate browser-local
      // legacy chats because localStorage may be shared across accounts.
      conversations = Array.isArray(data.conversations) ? data.conversations : [];
      saveStore();
      if (conversations.length) openChat(conversations[0].id);
      else { activeId = null; renderHistory(); renderMessages(); }
    } catch (error) {
      console.warn('Không tải được lịch sử TranTu AI:', error);
      renderHistory();
    }
  }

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
      const wrap = document.createElement('div');
      wrap.className = 'ai-history-row' + (item.id === activeId ? ' active' : '');
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'ai-history-item';
      button.textContent = item.title || 'Cuộc trò chuyện mới';
      button.title = button.textContent;
      button.addEventListener('click', () => openChat(item.id));
      const actions = document.createElement('div');
      actions.className = 'ai-history-actions';
      const rename = document.createElement('button');
      rename.type = 'button'; rename.title = 'Đổi tên'; rename.textContent = '✎';
      rename.addEventListener('click', async event => {
        event.stopPropagation();
        const title = window.prompt('Đặt tên cuộc trò chuyện:', item.title || '');
        if (title === null || !title.trim()) return;
        item.title = title.trim().slice(0, 80);
        item.updated = Date.now();
        saveStore(); renderHistory();
        try { await sendServerHistory(item); } catch (error) { alert(error.message); }
      });
      const remove = document.createElement('button');
      remove.type = 'button'; remove.title = 'Xóa cuộc trò chuyện'; remove.textContent = '×';
      remove.addEventListener('click', async event => {
        event.stopPropagation();
        if (!window.confirm('Xóa cuộc trò chuyện này? Không thể hoàn tác.')) return;
        try {
          const response = await fetch('/api/ai/history/' + encodeURIComponent(item.id), {method:'DELETE', credentials:'same-origin'});
          const data = await response.json().catch(() => ({}));
          if (!response.ok) throw new Error(data.error || 'Không xóa được cuộc trò chuyện.');
          conversations = conversations.filter(chat => chat.id !== item.id);
          if (activeId === item.id) activeId = conversations[0] ? conversations[0].id : null;
          saveStore(); renderHistory(); renderMessages();
        } catch (error) { alert(error.message); }
      });
      actions.append(rename, remove);
      wrap.append(button, actions);
      historyEl.appendChild(wrap);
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
    chat.messages.forEach((message, index) => addMessage(message.role, message.content, index));
    typesetMath();
    scrollBottom();
  }
  function addMessage(role, content, messageIndex) {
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
    const actions = document.createElement('div');
    actions.className = 'ai-message-actions';
    const copy = document.createElement('button');
    copy.type = 'button'; copy.textContent = 'Sao chép'; copy.title = 'Sao chép nội dung';
    copy.addEventListener('click', async () => {
      try { await navigator.clipboard.writeText(content); copy.textContent = 'Đã sao chép'; }
      catch (_) { copy.textContent = 'Không sao chép được'; }
      setTimeout(() => { copy.textContent = 'Sao chép'; }, 1400);
    });
    actions.appendChild(copy);
    const chat = current();
    const safeMessageIndex = Number.isInteger(messageIndex) ? messageIndex : -1;
    if (role === 'user') {
      const edit = document.createElement('button');
      edit.type = 'button'; edit.textContent = 'Chỉnh sửa';
      edit.addEventListener('click', () => {
        const target = current();
        if (!target || safeMessageIndex < 0) return;
        target.messages = target.messages.slice(0, safeMessageIndex);
        saveStore(); renderMessages(); renderHistory();
        input.value = content;
        input.focus(); input.dispatchEvent(new Event('input'));
      });
      actions.appendChild(edit);
    } else if (role === 'assistant' && chat && safeMessageIndex === chat.messages.length - 1) {
      const retry = document.createElement('button');
      retry.type = 'button'; retry.textContent = 'Tạo lại';
      retry.addEventListener('click', () => {
        const target = current();
        if (!target || busy) return;
        target.messages.pop();
        const lastUser = target.messages[target.messages.length - 1];
        if (!lastUser || lastUser.role !== 'user') return;
        target.messages.pop();
        saveStore(); renderMessages();
        sendMessage(lastUser.content);
      });
      actions.appendChild(retry);
    }
    body.append(name, text, actions);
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
    const actions = document.createElement('div');
    actions.className = 'ai-message-actions ai-image-actions';
    const save = document.createElement('a');
    save.className = 'ai-image-save';
    save.href = dataUrl;
    save.download = 'trantu-ai-' + new Date().toISOString().replace(/[:.]/g, '-') + '.png';
    save.textContent = '↓ Lưu ảnh';
    save.setAttribute('aria-label', 'Lưu ảnh đã tạo về thiết bị');
    actions.appendChild(save);
    body.append(name, caption, image, actions);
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
    const documentForRequest = pendingDocumentText;
    const documentNameForRequest = pendingDocumentName;
    const baseValue = text.trim() || (imageForRequest ? 'Hãy phân tích nội dung trong ảnh này, đọc rõ đề bài và hướng dẫn tôi.' : (documentForRequest ? 'Hãy phân tích tài liệu tôi gửi.' : ''));
    const value = documentForRequest
      ? baseValue + '\n\n[Tài liệu: ' + documentNameForRequest + ']\n' + documentForRequest
      : baseValue;
    if ((!value && !imageForRequest) || busy) return;
    // Detect natural-language image requests typed directly into the main chat.
    const imageRequest = /^(?:hãy\s+)?(?:tạo|vẽ|generate)\s+(?:cho\s+tôi\s+)?(?:một\s+)?(?:bức\s+)?(?:ảnh|hình|image|picture)\b/i.test(value);
    if (!activeId || !current()) newChat();
    const chat = current();
    chat.messages.push({role: 'user', content: value});
    if (chat.messages.length === 1) chat.title = value.length > 34 ? value.slice(0, 34) + '…' : value;
    chat.updated = Date.now();
    saveStore();
    sendServerHistory(chat).catch(error => console.warn(error));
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
        sendServerHistory(chat).catch(error => console.warn(error));
        renderHistory();
        return;
      }
      const response = await fetch('/api/ai/chat', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        credentials: 'same-origin',
        body: JSON.stringify({messages: chat.messages, image: imageForRequest || null, web_search: webSearchEnabled, mode: modeSelect ? modeSelect.value : 'general'})
      });
      const data = await response.json().catch(() => ({}));
      typing.remove();
      if (!response.ok) throw new Error(data.error || 'Không gửi được tin nhắn.');
      chat.messages.push({role: 'assistant', content: data.reply});
      if (imageForRequest && pendingImage === imageForRequest) {
        pendingImage = null; pendingImageName = ''; uploadInput.value = '';
        uploadTrigger.textContent = '▧ Đọc ảnh';
      }
      if (documentForRequest && pendingDocumentText === documentForRequest) {
        pendingDocumentText = ''; pendingDocumentName = ''; documentInput.value = '';
        documentTrigger.textContent = '▤ Đọc tài liệu';
      }
      if (!pendingImage && !pendingDocumentText) input.placeholder = 'Nhắn tin cho TranTu AI...';
      chat.updated = Date.now();
      saveStore();
      await sendServerHistory(chat);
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

  const problemQuery = document.getElementById('ai-problem-query');
  const problemSolveButton = document.getElementById('ai-problem-solve');
  const problemStatus = document.getElementById('ai-problem-status');
  if (problemSolveButton && problemQuery) {
    async function findAndSolveProblem() {
      const query = problemQuery.value.trim();
      if (!query || busy) { problemQuery.focus(); return; }
      const original = problemSolveButton.textContent;
      problemSolveButton.disabled = true;
      problemSolveButton.textContent = 'Đang tìm bài…';
      problemStatus.textContent = 'Đang tìm trong thư viện TranTu OJ…';
      problemStatus.classList.remove('ai-error');
      try {
        if (/^https:\/\//i.test(query)) {
          problemStatus.textContent = 'Đang đọc nội dung đề từ ClueOJ…';
          const fetchResponse = await fetch('/api/ai/problem-fetch', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            credentials: 'same-origin',
            body: JSON.stringify({url: query})
          });
          const fetched = await fetchResponse.json().catch(() => ({}));
          if (!fetchResponse.ok) throw new Error(fetched.error || 'Không đọc được link đề.');
          const prompt = [
            'Hãy giải hoàn chỉnh bài lập trình được trích xuất từ trang ClueOJ dưới đây bằng C++17.',
            'Tên bài: ' + (fetched.title || 'Đề bài ClueOJ'),
            'Link nguồn: ' + fetched.url,
            'NỘI DUNG TRANG ĐỀ (bao gồm mô tả, input/output, giới hạn và ví dụ nếu trang có cung cấp):',
            fetched.statement,
            'Yêu cầu: phân biệt mô tả, Input, Output, Constraints, Scoring/Subtasks và ví dụ. Phân tích từng ràng buộc; chọn thuật toán đủ nhanh; giải thích ý tưởng; chứng minh tính đúng; nêu độ phức tạp; viết code C++17 hoàn chỉnh có đọc stdin và ghi stdout. Nếu trang thiếu dữ liệu hoặc nội dung bị cắt, hãy nói rõ và không tự bịa ràng buộc hay ví dụ.'
          ].join('\n\n');
          if (modeSelect) modeSelect.value = 'oj';
          // A fetched ClueOJ statement is already available locally; do not invoke
          // Gemini Google Search for this solve request, even if search was toggled on.
          webSearchEnabled = false;
          if (webSearchButton) {
            webSearchButton.setAttribute('aria-pressed', 'false');
            webSearchButton.textContent = '⌕ Tìm dẫn chứng: Tắt';
            webSearchButton.classList.remove('active');
          }
          problemStatus.textContent = 'Đã đọc được ' + (fetched.title || 'đề bài') + '. Đang gửi nội dung cho AI giải (không dùng tìm kiếm web)…';
          await sendMessage(prompt);
          problemStatus.textContent = 'Đã gửi đề từ link ClueOJ cho TranTu AI.';
          return;
        }

        const response = await fetch('/api/ai/problem-search', {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          credentials: 'same-origin',
          body: JSON.stringify({query})
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(data.error || 'Không tìm được bài.');
        if (data.found && data.problem) {
          const p = data.problem;
          const subtaskText = (p.subtasks || []).map(s =>
            '- ' + s.name + (s.score != null ? ' (' + s.score + ' điểm)' : '') +
            (s.constraints ? ': ' + s.constraints : '')
          ).join('\n');
          const prompt = [
            'Hãy giải hoàn chỉnh bài lập trình sau bằng C++17.',
            'Nguồn: thư viện TranTu OJ. Mã bài: ' + p.id + '. Tên bài: ' + p.title + '.',
            'ĐỀ BÀI:\n' + (p.statement || '(Không có nội dung đề trong dữ liệu thư viện.)'),
            'INPUT:\n' + (p.input_format || 'Không có mô tả riêng.'),
            'OUTPUT:\n' + (p.output_format || 'Không có mô tả riêng.'),
            'Giới hạn thời gian: ' + (p.time_limit || 'không rõ') + '; bộ nhớ: ' + (p.memory_limit || 'không rõ') + '.',
            'SUBTASKS:\n' + (subtaskText || 'Không có dữ liệu subtasks.'),
            'Yêu cầu: phân tích constraints; chọn thuật toán đủ nhanh; chứng minh ngắn gọn; nêu độ phức tạp; viết code C++17 hoàn chỉnh có đọc stdin và ghi stdout. Không bịa test ẩn hay khẳng định đã chạy nếu chưa chạy.'
          ].join('\n\n');
          problemStatus.textContent = 'Đã tìm thấy ' + p.title + ' (' + p.id + '). Đang gửi đề cho AI phân tích…';
          if (modeSelect) modeSelect.value = 'oj';
          await sendMessage(prompt);
          problemStatus.textContent = 'Đã gửi đề ' + p.id + ' cho TranTu AI.';
        } else {
          problemStatus.textContent = 'Không thấy trong thư viện TranTu OJ. Đang chuyển sang tra cứu các OJ công khai…';
          webSearchEnabled = true;
          if (webSearchButton) {
            webSearchButton.setAttribute('aria-pressed', 'true');
            webSearchButton.textContent = '⌕ Tìm dẫn chứng: Bật';
            webSearchButton.classList.add('active');
          }
          if (modeSelect) modeSelect.value = 'oj';
          await sendMessage('Hãy tìm bài lập trình có tên hoặc mã "' + query + '" trên các website Online Judge công khai (ưu tiên trang đề gốc như ClueOJ, VNOI, Codeforces, AtCoder, CSES và các OJ Việt Nam). Xác minh đúng bài, đưa link nguồn, đọc đề và constraints nếu truy cập được, sau đó phân tích và viết lời giải C++17 hoàn chỉnh. Nếu có nhiều bài trùng tên, hỏi tôi chọn đúng bài; không được tự bịa nội dung đề.');
          problemStatus.textContent = 'Đã gửi yêu cầu tra cứu web. Nếu không có kết quả, hãy kiểm tra Gemini Search đã được cấu hình trên Render.';
        }
      } catch (error) {
        problemStatus.textContent = error.message || 'Có lỗi khi tìm và giải bài.';
        problemStatus.classList.add('ai-error');
      } finally {
        problemSolveButton.disabled = false;
        problemSolveButton.textContent = original;
      }
    }
    problemSolveButton.addEventListener('click', findAndSolveProblem);
    problemQuery.addEventListener('keydown', event => {
      if (event.key === 'Enter') { event.preventDefault(); findAndSolveProblem(); }
    });
  }

  const imagePrompt = document.getElementById('ai-image-prompt');
  const imageButton = document.getElementById('ai-image-generate');
  const imagePanel = document.getElementById('ai-image-panel');
  const openImageButton = document.getElementById('ai-open-image');
  const pptxPanel = document.getElementById('ai-pptx-panel');
  const pptxOpenButton = document.getElementById('ai-open-pptx');
  const pptxPrompt = document.getElementById('ai-pptx-prompt');
  const pptxSlides = document.getElementById('ai-pptx-slides');
  const pptxGenerate = document.getElementById('ai-pptx-generate');
  const pptxStatus = document.getElementById('ai-pptx-status');
  function closeToolPanels() { imagePanel.hidden = true; pptxPanel.hidden = true; }
  pptxOpenButton.addEventListener('click', () => {
    const show = pptxPanel.hidden;
    closeToolPanels();
    pptxPanel.hidden = !show;
    if (show) pptxPrompt.focus();
  });
  pptxGenerate.addEventListener('click', async () => {
    const prompt = pptxPrompt.value.trim();
    if (!prompt) { pptxPrompt.focus(); return; }
    if (busy) return;
    const original = pptxGenerate.textContent;
    pptxGenerate.disabled = true;
    pptxGenerate.textContent = 'Đang thiết kế…';
    pptxStatus.textContent = 'TranTu AI đang soạn nội dung và dựng các slide. Quá trình có thể mất khoảng một phút.';
    pptxStatus.classList.remove('ai-error');
    try {
      const response = await fetch('/api/ai/presentation', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        credentials: 'same-origin',
        body: JSON.stringify({prompt, slides: Number(pptxSlides.value || 10)})
      });
      if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        throw new Error(data.error || 'Không tạo được PowerPoint.');
      }
      const blob = await response.blob();
      const disposition = response.headers.get('Content-Disposition') || '';
      const match = disposition.match(/filename="?([^";]+)"?/i);
      const filename = match ? match[1] : 'TranTu_AI_Presentation.pptx';
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = filename;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
      pptxStatus.textContent = 'Đã tạo xong PowerPoint (' + Math.round(blob.size / 1024) + ' KB). File đã được tải xuống.';
    } catch (error) {
      pptxStatus.textContent = error.message || 'Có lỗi khi tạo PowerPoint.';
      pptxStatus.classList.add('ai-error');
    } finally {
      pptxGenerate.disabled = false;
      pptxGenerate.textContent = original;
    }
  });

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