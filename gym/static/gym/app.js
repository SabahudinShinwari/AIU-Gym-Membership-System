/* AIU Gym 3.0: accessible theme, passwords, receipts and local conversational assistant. */
(() => {
  const root = document.documentElement;
  const theme = document.querySelector('#theme-toggle');
  function applyTheme(t) {
    root.dataset.theme = t === 'dark' ? 'dark' : 'light';
    if (theme) theme.setAttribute('aria-checked', String(root.dataset.theme === 'dark'));
  }
  try { applyTheme(localStorage.getItem('gym-theme') || 'light'); } catch (_) { applyTheme('light'); }
  theme?.addEventListener('click', () => {
    applyTheme(root.dataset.theme === 'dark' ? 'light' : 'dark');
    try { localStorage.setItem('gym-theme', root.dataset.theme); } catch (_) {}
  });
  const eye = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/></svg>';
  const eyeOff = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><path d="M3 3l18 18M10.6 5.2A12 12 0 0 1 12 5c6.5 0 10 7 10 7a20 20 0 0 1-3.4 4.2M6.1 6.1C3.4 8.5 2 12 2 12s3.5 7 10 7c1.7 0 3.1-.5 4.4-1.2"/></svg>';
  document.querySelectorAll('input[type=password]').forEach(input => {
    const wrap = document.createElement('span'); wrap.className = 'password-wrap-v3';
    input.before(wrap); wrap.append(input);
    const b = document.createElement('button'); b.type = 'button'; b.className = 'password-eye-v3';
    function sync() { const visible = input.type === 'text'; b.innerHTML = visible ? eyeOff : eye; b.setAttribute('aria-label', visible ? 'Hide password' : 'Show password'); b.setAttribute('aria-pressed', String(visible)); }
    sync(); wrap.append(b); b.addEventListener('click', () => { input.type = input.type === 'password' ? 'text' : 'password'; sync(); });
  });
  const receipt = document.querySelector('#receipt');
  receipt?.addEventListener('change', () => { const f = receipt.files[0], out = document.querySelector('#receipt-preview'); if (out) out.textContent = f ? `${f.name} (${Math.ceil(f.size / 1024)} KB)` : ''; });
  const radios = document.querySelectorAll('input[type=radio][name=payment_method]');
  function syncRadios() { radios.forEach(r => r.closest('label')?.classList.toggle('selected', r.checked)); }
  radios.forEach(r => r.addEventListener('change', syncRadios)); syncRadios();
  const log = document.querySelector('#assistant-log'), form = document.querySelector('#assistant-form'), input = document.querySelector('#assistant-input');
  if (!log || !form || !input) return;
  const statusUrl = document.querySelector('[data-answer=status]')?.dataset.url;
  const faq = {
    receipt: 'Upload a fictional PDF, PNG or JPEG receipt (maximum 2 MB) on the payment page. Finance reviews the evidence. Do not upload real banking documents.',
    correction: 'When Finance returns your application for correction, select Edit Application, update your name or student ID, and resubmit. You do not pay again if the payment is approved.',
    fee: `The demonstration monthly membership is RM${log.closest('.assistant')?.dataset.fee || '10'}. No real money is charged.`,
    apply: 'Create a student account with fictional information, log in, select Apply Now, submit the application and proceed to the demo payment.',
    payment: 'Select Online Banking, Debit/Credit Card or E-Wallet, upload a sample receipt and submit. If Finance rejects payment, submit a new demo payment. If already approved, do not pay again.',
    finance: 'Finance checks the payment evidence. After payment approval, Student Affairs reviews the application.',
    affairs: 'Student Affairs reviews student information. If rejected, Finance decides whether to return it for correction or send it back for review.',
    card: 'After final approval, open your dashboard, choose View Card or Download Card (PDF). The QR code checks the current membership status. Demo cards are not valid for gym entry.',
    expiry: 'The membership is monthly. View the exact start and expiry dates under Membership Details. When it expires, select Renew Membership on your dashboard.',
    login: 'Use your registered username and password. If you forgot your password, select “Forgot your password?” on the login page and the gym administrator will give you a new one. Never send your password to the assistant.',
  };
  let busy = false;
  function bubble(text, who) { const p = document.createElement('p'); p.className = who === 'user' ? 'assistant-message assistant-user' : 'assistant-message'; p.textContent = text; log.append(p); while (log.children.length > 30) log.firstElementChild.remove(); log.scrollTop = log.scrollHeight; }
  function classify(q) {
    q = q.toLowerCase();
    if (/password|log.?in|sign.?in|account access/.test(q)) return 'login';
    if (/\b(my|current)\b.*\b(status|membership|application|payment)\b|^status$|\b(am i|was i|is mine)\b/.test(q)) return 'status';
    if (/correct|edit|student id|wrong name|pay again|resubmit application/.test(q)) return 'correction';
    if (/receipt|upload|file|jpeg|png/.test(q)) return 'receipt';
    if (/fee|price|cost|how much|rm10/.test(q)) return 'fee';
    if (/expir|valid|duration|how long/.test(q)) return 'expiry';
    if (/qr|card|download/.test(q)) return 'card';
    if (/student affairs|\bsa\b/.test(q)) return 'affairs';
    if (/finance|verification/.test(q)) return 'finance';
    if (/pay|reject|resubmit/.test(q)) return 'payment';
    if (/apply|register|join|application|sign up/.test(q)) return 'apply';
    return '';
  }
  async function answer(q, kind) {
    if (busy) return;
    // Do not echo potentially sensitive free-text data or send it over the network.
    const personal = /\b\S+@\S+\b|\bAIU\d+\b|\b\d{8,}\b/i.test(q);
    bubble(personal ? '[Question containing personal information hidden]' : q, 'user');
    if (personal) { bubble('Please ask without student IDs, emails, account numbers or other personal information.'); return; }
    kind = kind || classify(q);
    if (kind === 'status') {
      busy = true; form.querySelector('button').disabled = true;
      try { const r = await fetch(statusUrl, {cache:'no-store', credentials:'same-origin'}); if (!r.ok) throw Error(); bubble((await r.json()).answer); }
      catch (_) { bubble('Status unavailable. Please open your dashboard.'); }
      finally { busy = false; form.querySelector('button').disabled = false; }
    } else { bubble(faq[kind] || 'I can help with membership fees, applications, payment receipts, Finance, Student Affairs, corrections, membership cards and your status. Please ask about one of those topics.'); }
  }
  form.addEventListener('submit', e => { e.preventDefault(); const q = input.value.trim(); if (q && !busy) { input.value = ''; answer(q); } });
  document.querySelectorAll('[data-answer]').forEach(b => b.addEventListener('click', () => answer(b.textContent.trim(), b.dataset.answer)));
})();
