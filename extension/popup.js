const L10N = {
  keys: ['off','on','wait','down','busy','servers','none','add','name','host','port','user','pass','save','cancel','del','account','login','register','logout','panel','consent','bypass','bad','scope','offline','refresh'],
  uk: ['Не захищено','Захищено','Підключення…','Проксі не відповідає. Перевірте дані сервера.','Проксі керує інше розширення або політика.','Сервери','Додайте свій сервер.','Додати сервер','Назва','Домен сервера','Порт','Логін','Пароль','Зберегти','Скасувати','Видалити','Обліковий запис','Увійти','Зареєструватися','Вийти','Адреса адмінки (https://…)','Пошта й пароль надсилаються лише на вказану вами адмінку.','Сайти без VPN (по одному в рядку)','Перевірте введені дані.','Захищає лише трафік Chrome, не весь компʼютер.','Адмінка недоступна.','Оновити список'],
  ru: ['Не защищено','Защищено','Подключение…','Прокси не отвечает. Проверьте данные сервера.','Прокси управляет другое расширение или политика.','Серверы','Добавьте свой сервер.','Добавить сервер','Название','Домен сервера','Порт','Логин','Пароль','Сохранить','Отмена','Удалить','Аккаунт','Войти','Зарегистрироваться','Выйти','Адрес админки (https://…)','Почта и пароль отправляются только на указанную вами админку.','Сайты без VPN (по одному в строке)','Проверьте введённые данные.','Защищает только трафик Chrome, не весь компьютер.','Админка недоступна.','Обновить список'],
  en: ['Not protected','Protected','Connecting…','Proxy is not responding. Check the server details.','Another extension or a policy controls the proxy.','Servers','Add your server.','Add server','Name','Server domain','Port','Username','Password','Save','Cancel','Delete','Account','Log in','Sign up','Log out','Admin panel address (https://…)','Email and password are sent only to the admin panel you enter.','Sites without VPN (one per line)','Check what you entered.','Protects Chrome traffic only, not the whole computer.','Admin panel is unreachable.','Refresh list'],
  pl: ['Brak ochrony','Chronione','Łączenie…','Proxy nie odpowiada. Sprawdź dane serwera.','Proxy kontroluje inne rozszerzenie lub zasada.','Serwery','Dodaj swój serwer.','Dodaj serwer','Nazwa','Domena serwera','Port','Login','Hasło','Zapisz','Anuluj','Usuń','Konto','Zaloguj','Zarejestruj','Wyloguj','Adres panelu (https://…)','E-mail i hasło trafiają tylko do podanego panelu.','Strony bez VPN (po jednej w wierszu)','Sprawdź wpisane dane.','Chroni tylko ruch Chrome, nie cały komputer.','Panel jest niedostępny.','Odśwież listę'],
  de: ['Nicht geschützt','Geschützt','Verbinden…','Proxy antwortet nicht. Serverdaten prüfen.','Eine andere Erweiterung oder Richtlinie steuert den Proxy.','Server','Fügen Sie Ihren Server hinzu.','Server hinzufügen','Name','Serverdomain','Port','Benutzername','Passwort','Speichern','Abbrechen','Löschen','Konto','Anmelden','Registrieren','Abmelden','Adresse des Admin-Panels (https://…)','E-Mail und Passwort gehen nur an das angegebene Panel.','Websites ohne VPN (eine pro Zeile)','Eingaben prüfen.','Schützt nur den Chrome-Verkehr, nicht den ganzen Computer.','Admin-Panel nicht erreichbar.','Liste aktualisieren'],
  es: ['Sin protección','Protegido','Conectando…','El proxy no responde. Revisa los datos del servidor.','Otra extensión o una política controla el proxy.','Servidores','Añade tu servidor.','Añadir servidor','Nombre','Dominio del servidor','Puerto','Usuario','Contraseña','Guardar','Cancelar','Eliminar','Cuenta','Entrar','Registrarse','Salir','Dirección del panel (https://…)','El correo y la contraseña solo se envían al panel indicado.','Sitios sin VPN (uno por línea)','Revisa los datos.','Protege solo el tráfico de Chrome, no todo el equipo.','El panel no está disponible.','Actualizar lista']
};
// Коли буде домен адмінки, впишіть його сюди: користувачам нічого не доведеться вводити.
const DEFAULT_PANEL = '';
let S, view = 'home', error = '', busy = false, ip = '';
const $ = s => document.querySelector(s);
const esc = v => String(v).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const T = k => L10N[S.lang][L10N.keys.indexOf(k)] || k;
const set = async patch => { Object.assign(S, patch); await chrome.storage.local.set(patch); };
const field = (id, key, type = 'text', value = '') => `<input id="${id}" type="${type}" placeholder="${esc(T(key))}" value="${esc(value)}">`;

const all = () => [...S.remote, ...S.servers];
const flag = c => c ? String.fromCodePoint(...[...c].map(x => 127397 + x.charCodeAt())) + ' ' : '';

// Список серверів з адмінки. Plus-сервери вона віддає лише акаунту з Plus.
async function refresh() {
  if (!S.panel) return;
  try {
    const headers = S.token ? {Authorization: 'Bearer ' + S.token} : {};
    const reply = await fetch(S.panel + '/api/chrome', {headers, cache: 'no-store', redirect: 'error', signal: AbortSignal.timeout(8000)});
    if (!reply.ok) throw new Error();
    const remote = (await reply.json()).map(r => {
      const u = new URL(r.link);
      return {id: 'r' + r.id, country: r.country.toUpperCase(), name: r.name, host: u.hostname, port: Number(u.port || 443),
        user: decodeURIComponent(u.username), password: decodeURIComponent(u.password)};
    });
    await set({remote});
    const list = all(), known = list.some(x => x.id === S.selected);
    if (!known) {
      await set({selected: list[0]?.id || '', on: false});
      await chrome.runtime.sendMessage('apply');
    }
    error = '';
  } catch (e) { error = T('offline'); }
  render();
}

function render() {
  const server = all().find(x => x.id === S.selected);
  const head = `<header><span><img src="icons/48.png" alt="">Krypton VPN</span><select id="lang">${['uk','ru','en','pl','de','es'].map(l => `<option ${l === S.lang ? 'selected' : ''} value="${l}">🌐 ${l.toUpperCase()}</option>`).join('')}</select></header>`;
  let body;
  if (view === 'add') body = `<h3>${T('add')}</h3>${field('name','name')}${field('host','host')}${field('port','port','number','8444')}${field('user','user')}${field('pass','pass','password')}<button class="wide" data-a="save">${T('save')}</button><button class="wide ghost" data-a="home">${T('cancel')}</button>`;
  else if (view === 'account') body = `<h3>${T('account')}</h3>${S.email ? `<div class="card">${esc(S.email)} · ${S.plus ? 'Plus' : 'Free'}</div><button class="wide" data-a="logout">${T('logout')}</button>` :
    `${field('panel','panel','url',S.panel)}${field('mail','Email','email')}${field('pass','pass','password')}<button class="wide" data-a="panel">${T('save')}</button><p class="mut">${T('consent')}</p><button class="wide" data-a="login">${T('login')}</button><button class="wide ghost" data-a="register">${T('register')}</button>`}<button class="wide ghost" data-a="home">←</button>`;
  else body = `<button class="power ${S.on ? 'on' : ''}" data-a="toggle" aria-label="VPN" ${busy || !server ? 'disabled' : ''}>⏻</button>
<div class="status"><b>${T(busy ? 'wait' : S.on ? 'on' : 'off')}</b><div class="mut">${S.on && ip ? 'IP ' + esc(ip) : server ? esc(server.name) : ''}</div></div>
<div class="card"><b>${T('servers')}</b>${all().map(x => `<div class="row"><input type="radio" name="s" id="r${x.id}" data-id="${x.id}" ${x.id === S.selected ? 'checked' : ''}><label for="r${x.id}">${flag(x.country)}${esc(x.name)}<div class="mut">${x.country ? '' : esc(x.host) + ':' + x.port}</div></label>${x.country ? '' : `<button class="ghost" data-a="del" data-v="${x.id}" title="${T('del')}">✕</button>`}</div>`).join('') || `<p class="mut">${T('none')}</p>`}${S.panel ? `<button class="wide" data-a="refresh">${T('refresh')}</button>` : ''}<button class="wide ghost" data-a="add">${T('add')}</button></div>
<div class="card"><span class="mut">${T('bypass')}</span><textarea id="bypass" rows="2">${esc(S.bypass.join('\n'))}</textarea></div>
<button class="wide ghost" data-a="account">${T('account')}${S.email ? ': ' + esc(S.email) : ''}</button><p class="mut">${T('scope')}</p>`;
  $('#app').innerHTML = head + (error ? `<p class="err">${esc(error)}</p>` : '') + body;
}

const address = () => $('#panel').value.trim().replace(/\/+$/, '').replace(/\/(admin|api\/servers|api\/chrome)$/, '');

async function sign(action) {
  const panel = address();
  if (!panel.startsWith('https://')) { error = T('bad'); return render(); }
  const email = $('#mail').value.trim(), password = $('#pass').value;
  try {
    const reply = await fetch(`${panel}/api/${action}`, {method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({email, password}), redirect: 'error', signal: AbortSignal.timeout(8000)});
    const data = await reply.json();
    if (!reply.ok) { error = data.error || T('bad'); return render(); }
    await set({panel, email: data.email, token: data.token, plus: data.plus});
    error = ''; view = 'home';
    render();
    return refresh();
  } catch (e) { error = T('offline'); }
  render();
}

document.addEventListener('click', async e => {
  const button = e.target.closest('button[data-a]');
  if (!button) return;
  const a = button.dataset.a, v = button.dataset.v;
  if (a === 'home' || a === 'add' || a === 'account') { view = a; error = ''; }
  else if (a === 'login' || a === 'register') return sign(a);
  else if (a === 'logout') { await set({email: '', token: '', plus: false}); await refresh(); }
  else if (a === 'refresh') return refresh();
  else if (a === 'panel') {
    const panel = address();
    if (panel && !panel.startsWith('https://')) { error = T('bad'); return render(); }
    await set({panel, ...(panel ? {} : {remote: []})});
    view = 'home'; error = ''; render();
    return refresh();
  }
  else if (a === 'save') {
    const name = $('#name').value.trim(), host = $('#host').value.trim().toLowerCase(), port = Number($('#port').value);
    const user = $('#user').value, password = $('#pass').value;
    if (!/^[a-z0-9.-]{3,253}$/.test(host) || !(port > 0 && port < 65536) || !user || !password) { error = T('bad'); }
    else {
      const id = 's' + Date.now();
      await set({servers: [...S.servers, {id, name: name || host, host, port, user, password}], selected: S.on ? S.selected : id});
      view = 'home'; error = '';
      return render();
    }
    // форму не перемальовуємо, щоб не стерти введене
    return alert(error);
  }
  else if (a === 'del') {
    const active = v === S.selected;
    await set({servers: S.servers.filter(x => x.id !== v), ...(active ? {selected: '', on: false} : {})});
    if (active) await chrome.runtime.sendMessage('apply');
  }
  else if (a === 'toggle') {
    error = '';
    if (S.on) { await set({on: false}); await chrome.runtime.sendMessage('apply'); }
    else {
      busy = true; render();
      const result = await chrome.runtime.sendMessage('connect');
      busy = false; ip = result.ip || ''; S.on = !result.error;
      if (result.error) error = T(result.error);
    }
  }
  render();
});

document.addEventListener('change', async e => {
  if (e.target.id === 'lang') { await set({lang: e.target.value}); return render(); }
  if (e.target.id === 'bypass') await set({bypass: e.target.value.split(/\s+/).map(x => x.replace(/^https?:\/\//, '').split('/')[0]).filter(Boolean)});
  else if (e.target.dataset.id) await set({selected: e.target.dataset.id});
  else return;
  if (S.on) await chrome.runtime.sendMessage('apply');
  render();
});

(async () => {
  const own = chrome.i18n.getUILanguage().slice(0, 2);
  S = await chrome.storage.local.get({servers: [], remote: [], selected: '', on: false, bypass: [], panel: DEFAULT_PANEL, email: '', token: '', plus: false, lang: L10N[own] ? own : 'en'});
  render();
  await refresh();
})();
