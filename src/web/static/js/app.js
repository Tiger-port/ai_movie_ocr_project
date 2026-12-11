// 全局 Toast 提示
function showToast(message, type = "info") {
    const container = document.getElementById("toast-container");
    if (!container) return;

    const toast = document.createElement("div");
    toast.className = `toast ${type}`;
    toast.innerText = message;
    container.appendChild(toast);

    setTimeout(() => {
        toast.remove();
    }, 3000);
}

// HTML 转义防止 XSS
function escapeHtml(str) {
    if (!str && str !== 0) return "";
    return String(str)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#039;");
}

// 项目切换逻辑
function switchProject(name) {
    if (!name) return;
    fetch("/api/projects/switch", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: name })
    })
    .then(r => r.json())
    .then(data => {
        if (data.success) {
            showToast(`已切换至项目: ${data.project}`, "success");
            setTimeout(() => {
                window.location.reload();
            }, 500);
        } else {
            showToast(data.error || "切换失败", "error");
        }
    })
    .catch(err => showToast("请求失败: " + err, "error"));
}

// 新建项目模态框
function openNewProjectModal() {
    const m = document.getElementById("modal-new-project");
    if (m) m.style.display = "flex";
}

function closeNewProjectModal() {
    const m = document.getElementById("modal-new-project");
    if (m) m.style.display = "none";
}

function submitCreateProject() {
    const nameInput = document.getElementById("new-proj-name");
    const name = nameInput ? nameInput.value.trim() : "";

    fetch("/api/projects/create", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: name })
    })
    .then(r => r.json())
    .then(data => {
        if (data.success) {
            showToast(`成功创建并进入项目: ${data.project}`, "success");
            closeNewProjectModal();
            setTimeout(() => {
                window.location.reload();
            }, 600);
        } else {
            showToast(data.error || "创建失败", "error");
        }
    })
    .catch(err => showToast("请求失败: " + err, "error"));
}

