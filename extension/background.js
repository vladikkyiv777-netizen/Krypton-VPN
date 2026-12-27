// Увесь стан лежить у chrome.storage.local: service worker може зупинятися будь-коли.
const load = async () => {
  const s = await chrome.storage.local.get({servers: [], remote: [], selected: '', on: false, bypass: []});
  s.servers = [...s.remote, ...s.servers]; // з адмінки та додані вручну
  return s;
};
const tried = new Set();

async function apply() {
  const s = await load(), server = s.servers.find(x => x.id === s.selected);
  if (!s.on || !server) {
    await chrome.proxy.settings.clear({scope: 'regular'});
    await chrome.privacy.network.webRTCIPHandlingPolicy.clear({});
    await chrome.action.setBadgeText({text: ''});
    return;
  }
  await chrome.proxy.settings.set({scope: 'regular', value: {mode: 'fixed_servers', rules: {
    singleProxy: {scheme: server.scheme || 'https', host: server.host, port: server.port},
    bypassList: ['<local>', ...s.bypass]}}});
  // Без цього WebRTC може показати справжню IP-адресу в обхід проксі.
  await chrome.privacy.network.webRTCIPHandlingPolicy.set({value: 'disable_non_proxied_udp'});
  await chrome.action.setBadgeBackgroundColor({color: '#7c3aed'});
  await chrome.action.setBadgeText({text: 'ON'});
}

async function connect() {
  const {levelOfControl} = await chrome.proxy.settings.get({});
  if (levelOfControl === 'controlled_by_other_extensions' || levelOfControl === 'not_controllable') return {error: 'busy'};
  tried.clear();
  await chrome.storage.local.set({on: true});
  await apply();
  try {
    const reply = await fetch('https://api.ipify.org?format=json', {cache: 'no-store', signal: AbortSignal.timeout(8000)});
    return {ip: (await reply.json()).ip};
  } catch (e) {
    await chrome.storage.local.set({on: false});
    await apply();
    return {error: 'down'};
  }
}

chrome.runtime.onMessage.addListener((message, sender, reply) => {
  if (sender.id !== chrome.runtime.id) return;
  if (message === 'connect') connect().then(reply);
  else if (message === 'apply') apply().then(() => reply({}));
  else return;
  return true;
});

// Логін і пароль віддаються тільки вибраному проксі, ніколи сайтам.
chrome.webRequest.onAuthRequired.addListener((details, done) => {
  load().then(s => {
    const server = s.servers.find(x => x.id === s.selected);
    const ours = details.isProxy && s.on && server &&
      details.challenger.host === server.host && details.challenger.port === server.port;
    if (!ours) return done({});
    if (tried.has(details.requestId)) return done({cancel: true}); // неправильний пароль
    tried.add(details.requestId);
    done({authCredentials: {username: server.user, password: server.password}});
  });
}, {urls: ['<all_urls>']}, ['asyncBlocking']);

const forget = d => tried.delete(d.requestId);
chrome.webRequest.onCompleted.addListener(forget, {urls: ['<all_urls>']});
chrome.webRequest.onErrorOccurred.addListener(forget, {urls: ['<all_urls>']});
chrome.runtime.onStartup.addListener(apply);
chrome.runtime.onInstalled.addListener(apply);
