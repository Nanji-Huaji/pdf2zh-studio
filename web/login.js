"use strict";
const form = document.getElementById("login-form");
const password = document.getElementById("password");
const visibility = document.getElementById("show-password");
const message = document.getElementById("login-error");
visibility.onclick = () => {
  const show = password.type === "password";
  password.type = show ? "text" : "password";
  visibility.textContent = show ? "隐藏" : "显示";
  visibility.setAttribute("aria-pressed", String(show));
};
form.addEventListener("submit", async event => {
  event.preventDefault();
  const button = form.querySelector("[type=submit]");
  if (button.disabled) return;
  button.disabled = true;
  button.textContent = "正在登录…";
  message.hidden = true;
  try {
    const response = await fetch("/api/auth/login", {method:"POST", headers:{"X-Studio-Request":"1"}, body:new FormData(form)});
    const body = await response.json();
    if (!response.ok) throw new Error(typeof body.detail === "string" ? body.detail : "登录失败，请重试。");
    password.value = "";
    const hash = ["#settings", "#history", "#workspace"].includes(location.hash) ? location.hash : "#workspace";
    location.replace("/" + hash);
  } catch (err) {
    message.textContent = err instanceof TypeError ? "无法连接工作台，请检查 SSH 连接后重试。" : err.message;
    message.hidden = false;
    password.focus();
    button.disabled = false;
    button.textContent = "登录";
  }
});
