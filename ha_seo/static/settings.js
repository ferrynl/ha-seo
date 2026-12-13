"use strict";

const oauthForm = byId("oauth-form");
const oauthLogin = byId("oauth-login");
const oauthPrepare = byId("oauth-prepare");
const oauthStatus = byId("oauth-status");
const oauthConnected = byId("oauth-connected");
const oauthSecret = byId("oauth-secret");
let oauthClient;
let oauthPending = false;

byId("oauth-origin").textContent = location.origin;

function googleStatus(message, failed = false) {
  oauthStatus.textContent = message;
  oauthStatus.hidden = !message;
  oauthStatus.classList.toggle("error", failed);
}

async function refreshGoogleSettings() {
  if (oauthPending) return;
  try {
    const {connected} = await api("search-console");
    oauthConnected.hidden = !connected;
    oauthForm.hidden = connected;
    googleStatus(connected ? "Google-account gekoppeld met leestoegang." : "");
  } catch (error) {
    googleStatus(error.message, true);
  }
}

function loadGoogleIdentity() {
  if (globalThis.google?.accounts?.oauth2) return Promise.resolve(globalThis.google.accounts.oauth2);
  return new Promise((resolve, reject) => {
    const script = el("script", "");
    script.src = "https://accounts.google.com/gsi/client";
    function fail() {
      script.remove();
      reject(new Error("Google-aanmelding kon niet laden. Open Home Assistant in je browser en probeer opnieuw."));
    }
    script.onload = () => {
      clearTimeout(timer);
      if (globalThis.google?.accounts?.oauth2) resolve(globalThis.google.accounts.oauth2);
      else fail();
    };
    script.onerror = () => { clearTimeout(timer); fail(); };
    const timer = setTimeout(fail, 15000);
    document.head.append(script);
  });
}

function setOAuthBusy(busy) {
  oauthPending = busy;
  oauthPrepare.disabled = oauthLogin.disabled = byId("gsc-disconnect").disabled = busy;
  byId("oauth-id").disabled = oauthSecret.disabled = busy;
}

function resetOAuth() {
  oauthClient = null;
  oauthLogin.hidden = true;
}

oauthForm.onsubmit = async (event) => {
  event.preventDefault();
  if (oauthPending) return;
  if (location.protocol !== "https:" && !["localhost", "127.0.0.1"].includes(location.hostname)) {
    googleStatus("Open Home Assistant via je HTTPS-domein om Google veilig te koppelen.", true);
    return;
  }
  resetOAuth();
  setOAuthBusy(true);
  googleStatus("Google-aanmelding voorbereiden.");
  try {
    const clientId = byId("oauth-id").value.trim();
    const {nonce, scope} = await api("search-console", {
      action: "prepare_oauth", client_id: clientId, client_secret: oauthSecret.value.trim(),
    });
    oauthSecret.value = "";
    const identity = await loadGoogleIdentity();
    oauthClient = identity.initCodeClient({
      client_id: clientId,
      scope,
      ux_mode: "popup",
      select_account: true,
      include_granted_scopes: false,
      callback: async ({code, error}) => {
        if (error || !code) {
          googleStatus("Google heeft de toegang niet verleend. Probeer opnieuw.", true);
          setOAuthBusy(false);
          return;
        }
        try {
          await api("search-console", {action: "finish_oauth", nonce, code});
          resetOAuth();
          setOAuthBusy(false);
          await refreshGoogleSettings();
          if (!byId("search-console-panel").hidden) refreshSearchConsole();
        } catch (failure) {
          resetOAuth();
          googleStatus(failure.message, true);
        } finally {
          setOAuthBusy(false);
        }
      },
      error_callback: () => {
        setOAuthBusy(false);
        googleStatus("De Google-aanmelding is gesloten of geblokkeerd. Probeer opnieuw in je browser.", true);
      },
    });
    oauthLogin.hidden = false;
    oauthLogin.focus();
    googleStatus("Log in bij Google om leestoegang te geven.");
  } catch (error) {
    googleStatus(error.message, true);
  } finally {
    setOAuthBusy(false);
  }
};

oauthForm.oninput = resetOAuth;
oauthLogin.onclick = () => {
  if (!oauthClient || oauthPending) return;
  setOAuthBusy(true);
  try {
    oauthClient.requestCode();
  } catch {
    setOAuthBusy(false);
    googleStatus("Het Google-inlogvenster kon niet openen. Probeer opnieuw.", true);
  }
};

byId("oauth-reconnect").onclick = () => {
  oauthForm.hidden = false;
  byId("oauth-id").focus();
};

byId("gsc-disconnect").onclick = async () => {
  if (oauthPending || !window.confirm("Dit verwijdert de Google-koppeling en de opgeslagen Search Console-rapporten uit HA SEO. Doorgaan?")) return;
  setOAuthBusy(true);
  try {
    await api("search-console", {action: "disconnect"});
    resetOAuth();
    setOAuthBusy(false);
    await refreshGoogleSettings();
  } catch (error) {
    googleStatus(error.message, true);
  } finally {
    setOAuthBusy(false);
  }
};

const backlinkProviderForm = byId("backlink-provider-form");
const backlinkProviderStatus = byId("backlink-provider-status");
const backlinkDisconnect = byId("backlink-disconnect");

async function refreshBacklinkSettings() {
  try {
    const {configured} = await api("backlinks");
    backlinkDisconnect.hidden = !configured;
    backlinkProviderStatus.textContent = configured ? "API-gegevens opgeslagen." : "";
  } catch (error) {
    backlinkProviderStatus.textContent = error.message;
  }
}

async function changeBacklinkSettings(data) {
  const buttons = backlinkProviderForm.querySelectorAll("button");
  for (const button of buttons) button.disabled = true;
  try {
    await api("backlinks", data);
    backlinkProviderForm.reset();
    await refreshBacklinkSettings();
  } catch (error) {
    backlinkProviderStatus.textContent = error.message;
  } finally {
    for (const button of buttons) button.disabled = false;
  }
}

backlinkProviderForm.onsubmit = (event) => {
  event.preventDefault();
  changeBacklinkSettings({action: "configure", login: byId("backlink-login").value,
    password: byId("backlink-password").value});
};
backlinkDisconnect.onclick = () => changeBacklinkSettings({action: "disconnect"});
