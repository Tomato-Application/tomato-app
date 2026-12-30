const form = document.querySelector("#chat-form");
const promptInput = document.querySelector("#prompt");
const sendButton = document.querySelector("#send");
const notice = document.querySelector("#notice");
const conversation = document.querySelector("#conversation");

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

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const prompt = promptInput.value.trim();
  if (!prompt) return;

  addMessage("user", prompt);
  promptInput.value = "";
  sendButton.disabled = true;
  notice.className = "notice";
  notice.textContent = "Contacting the Agent Gateway…";

  try {
    const response = await fetch("/api/v1/chat/completions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
      body: JSON.stringify({
        model: "tomato-troubleshooter",
        messages: [{ role: "user", content: prompt }],
        stream: false
      })
    });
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
    addMessage("assistant", "I could not reach the Agent Gateway. The backend is not deployed or the request failed. No cluster diagnostic was run.");
    notice.className = "notice error";
    notice.textContent = error.message;
  } finally {
    sendButton.disabled = false;
    promptInput.focus();
  }
});
