# Krypton VPN for Chrome: privacy policy

Last updated: 27 December 2026. Contact: REPLACE_WITH_YOUR_EMAIL

Krypton VPN sends Chrome traffic through a proxy server that you add yourself.

**Stored on your computer** (chrome.storage.local): proxy server addresses, usernames and passwords,
your list of sites that skip the proxy, language, and, if you log in, your email, session token and plan.
Removing the extension deletes this data.

**Sent over the network:**
- If an admin panel address is set, opening the extension downloads the server list from it over HTTPS
  (with your session token if you are logged in).
- Your browsing traffic goes to the proxy server you choose. Its operator can see which sites you visit.
- The proxy username and password are sent only to that server, over TLS.
- If you register or log in, your email and password are sent over HTTPS to the admin panel address you enter.
  The panel stores your email and a salted hash of your password.
- When you press connect, the extension requests api.ipify.org to check the connection and show your IP address.

The extension has no analytics or advertising. It does not record your browsing history, and it does not
sell user data or use it for any purpose other than providing the VPN connection. The use of information
received complies with the Chrome Web Store User Data Policy, including the Limited Use requirements.

To delete your account, ask the operator of the admin panel.
