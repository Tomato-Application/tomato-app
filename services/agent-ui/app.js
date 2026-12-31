const COGNITO_DOMAIN = "https://us-east-1nyqk3xkbc.auth.us-east-1.amazoncognito.com";
const CLIENT_ID = "70i98b1livtbqacffbfodvf4ml";
const REDIRECT_URI = "https://agent.yuvaraj.lol/callback";
const SCOPES = "openid email profile";

const form = document.querySelector("#chat-form");
const promptInput = document.querySelector("#prompt");
const sendButton = document.querySelector("#send");
const notice = document.querySelector("#notice");
const conversation = document.querySelector("#conversation");
const authButton = document.querySelector("#auth-button");

function base64Url(bytes) {
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
}

function randomString(length = 64) {
  const bytes = new Uint8Array(length);
  crypto.getRandomValues(bytes);
  return base64Url(bytes);
}

async function sha256(value) {
  return new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(value)));
}

function setAuthState() {
  const token = sessionStorage.getItem("tomato_id_token");
  authButton.textContent = token ? "Sign out" : "Sign in with IAM Identity Center";
  sendButton.disabled = !token;
  notice.textContent = token
    ? "Authenticated with IAM Identity Center. Read-only diagnostics are available."
    : "Sign in with IAM Identity Center to use the Agent Gateway.";
}

async function signIn() {
  const verifier = randomString(64);
  const state = randomString(24);
  sessionStorage.setItem("tomato_pkce_verifier", verifier);
  sessionStorage.setItem("tomato_oidc_state", state);
  const challenge = base64Url(await sha256(verifier));
  const params = new URLSearchParams({
    response_type: "code",
    client_id: CLIENT_ID,
    redirect_uri: REDIRECT_URI,
    scope: SCOPES,
    identity_provider: "TomatoIdentityCenter",
    code_challenge_method: "S256",
    code_challenge: challenge,
    state
  });
  window.location.assign(`${COGNITO_DOMAIN}/oauth2/authorize?${params.toString()}`);
}

async function handleCallback() {
  const url = new URL(window.location.href);
  const code = url.searchParams.get("code");
  if (!code) return;
  const state = url.searchParams.get("state");
  const expectedState = sessionStorage.getItem("tomato_oidc_state");
  const verifier = sessionStorage.getItem("tomato_pkce_verifier");
  if (!state || !expectedState || state !== expectedState || !verifier) {
    throw new Error("Sign-in state validation failed. Please sign in again.");
  }
  const body = new URLSearchParams({
    grant_type: "authorization_code",
    client_id: CLIENT_ID,
    code,
    redirect_uri: REDIRECT_URI,
    code_verifier: verifier
  });
  const response = await fetch(`${COGNITO_DOMAIN}/oauth2/token`, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body
  });
  if (!response.ok) throw new Error("Unable to complete IAM Identity Center sign-in.");
  const tokens = await response.json();
  if (typeof tokens.id_token !== "string") throw new Error("Identity provider did not return an ID token.");
  sessionStorage.setItem("tomato_id_token", tokens.id_token);
  sessionStorage.removeItem("tomato_pkce_verifier");
  sessionStorage.removeItem("tomato_oidc_state");
  history.replaceState({}, document.title, "/");
}

function addMessage(role, content) {
  const wrapper = document.createElement("div");
  wrapper.className = role === "user" ? "assistant-message user-message" : "assistant-message";
  const avatar = document.createElement("div");
  avatar.className = "message-avatar";
  avatar.textContent = role === "user" ? "Y" : "T";
  const body = document.createElement("div");
  const heading = document.createElement("strong");
  heading.textContent = role === "user" ? "You" : "Tomato assistant";
  const text = document.createElement("p");
  text.textContent = content;
  body.append(heading, text);
  wrapper.append(avatar, body);
  conversation.append(wrapper);
}

authButton.addEventListener("click", async () => {
  if (sessionStorage.getItem("tomato_id_token")) {
    sessionStorage.removeItem("tomato_id_token");
    setAuthState();
    return;
  }
  try {
    await signIn();
  } catch (error) {
    notice.className = "notice error";
    notice.textContent = error.message;
  }
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const prompt = promptInput.value.trim();
  const token = sessionStorage.getItem("tomato_id_token");
  if (!prompt || !token) return;
  addMessage("user", prompt);
  promptInput.value = "";
  sendButton.disabled = true;
  notice.className = "notice";
  notice.textContent = "Contacting the authenticated Agent Gateway…";
  try {
    const response = await fetch("/api/v1/chat/completions", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Authorization": `Bearer ${token}`
      },
      credentials: "same-origin",
      body: JSON.stringify({
        model: "tomato-troubleshooter",
        messages: [{ role: "user", content: prompt }],
        stream: false
      })
    });
    if (response.status === 401 || response.status === 403) {
      sessionStorage.removeItem("tomato_id_token");
      setAuthState();
      throw new Error("Your administrator session is no longer valid. Sign in again.");
    }
    if (!response.ok) throw new Error(`Gateway returned HTTP ${response.status}`);
    const payload = await response.json();
    const answer = payload?.choices?.[0]?.message?.content;
    if (typeof answer !== "string" || !answer.trim()) {
      throw new Error("Gateway response did not match the documented chat contract");
    }
    addMessage("assistant", answer);
    notice.className = "notice success";
    notice.textContent = "Response received.";
  } catch (error) {
    notice.className = "notice error";
    notice.textContent = error.message;
  } finally {
    sendButton.disabled = !sessionStorage.getItem("tomato_id_token");
    promptInput.focus();
  }
});

(async () => {
  try {
    await handleCallback();
  } catch (error) {
    notice.className = "notice error";
    notice.textContent = error.message;
  }
  setAuthState();
})();
