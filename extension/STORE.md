# Публикация в Chrome Web Store

0. Впишите адрес админки в `DEFAULT_PANEL` в `popup.js`, чтобы страны появлялись сразу.
1. Аккаунт разработчика: https://chrome.google.com/webstore/devconsole (разовый регистрационный сбор,
   нужна двухэтапная проверка Google-аккаунта).
2. Впишите свою почту в PRIVACY.md. Ссылка на политику:
   https://github.com/vladikkyiv777-netizen/Krypton-VPN/blob/main/extension/PRIVACY.md
3. Загрузите zip (manifest.json в корне). Нужны хотя бы один скриншот 1280×800 или 640×400 и промо-картинка 440×280.
4. Single purpose: "Route Chrome traffic through a proxy server chosen by the user."
5. Обоснования разрешений:
   - proxy: направляет трафик Chrome через выбранный сервер.
   - storage: хранит серверы и настройки на устройстве.
   - privacy: не даёт WebRTC раскрыть IP мимо прокси.
   - webRequest, webRequestAuthProvider: передают прокси логин и пароль.
   - <all_urls>: нужен для авторизации прокси на любых сайтах.
6. Remote code: No.
7. Data usage: Personally identifiable information (email), Authentication information.
   Отметьте три обязательных заверения о Limited Use.
8. Тестовому проверяющему дайте рабочий сервер (домен, порт, логин, пароль), иначе расширение отклонят.

В описании пишите прямо: это прокси только для трафика Chrome, нужен свой сервер.
