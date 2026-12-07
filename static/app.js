// --- 1. NAVIGATION & TAB SWITCHING ---
function switchTab(tab) {
    document.querySelectorAll('.tab-section').forEach(el => el.classList.add('hidden'));
    document.querySelectorAll('.nav-btn').forEach(el => {
        el.classList.remove('bg-blue-600', 'text-white');
        el.classList.add('text-slate-300');
    });

    const targetTab = document.getElementById('tab-' + tab);
    if (targetTab) targetTab.classList.remove('hidden');

    const activeBtn = document.getElementById('btn-' + tab);
    if (activeBtn) {
        activeBtn.classList.add('bg-blue-600', 'text-white');
        activeBtn.classList.remove('text-slate-300');
    }

    if (tab === 'logs') loadLogs();
    if (tab === 'cameras') loadCameras();
    if (tab === 'users') loadUsers();
}

// --- 2. CAMERA TYPE PLACEHOLDER TOGGLE ---
function toggleSourcePlaceholder() {
    const type = document.getElementById('camTypeSelect').value;
    const input = document.getElementById('sourceUrlInput');
    if (type === 'WEBCAM') {
        input.placeholder = "0 (for default webcam) or 1";
        input.value = "0";
    } else {
        input.placeholder = "http://192.168.18 or rtsp://...";
        input.value = "";
    }
}

// --- 3. REGISTRATION IMAGE PREVIEW ---
function previewPhotos(event) {
    const container = document.getElementById('previewContainer');
    container.innerHTML = '';
    const files = Array.from(event.target.files);

    files.forEach(file => {
        const img = document.createElement('img');
        img.src = URL.createObjectURL(file);
        img.className = "w-20 h-20 object-cover rounded-lg border border-slate-700 shadow";
        container.appendChild(img);
    });
}

// --- 4. LOAD LOGS & DASHBOARD STATS ---
async function loadLogs() {
    try {
        const [attRes, guestRes, camRes, userRes] = await Promise.all([
            fetch('/api/logs/attendance'),
            fetch('/api/logs/guests'),
            fetch('/api/cameras'),
            fetch('/api/users')
        ]);

        const attendance = await attRes.json();
        const guests = await guestRes.json();
        const cams = await camRes.json();
        const users = await userRes.json();

        document.getElementById('stat-users').innerText = users.length;
        document.getElementById('stat-cams').innerText = cams.length;
        document.getElementById('stat-guests').innerText = guests.length;

        // Render Employee Attendance Table
        const attBody = document.getElementById('attendance-tbody');
        attBody.innerHTML = attendance.length ? attendance.map(row => `
            <tr class="hover:bg-slate-800/40 transition">
                <td class="p-4 font-mono text-blue-400">${row.employee_code}</td>
                <td class="p-4 font-medium text-white">${row.full_name}</td>
                <td class="p-4 text-slate-400">${row.department || '-'}</td>
                <td class="p-4">
                    <span class="px-2.5 py-1 rounded text-xs font-bold ${row.event_type === 'IN' ? 'bg-emerald-500/20 text-emerald-400' : 'bg-amber-500/20 text-amber-400'}">
                        CHECK-${row.event_type}
                    </span>
                </td>
                <td class="p-4 text-slate-300">${row.camera_id}</td>
                <td class="p-4 text-slate-400">${(row.confidence * 100).toFixed(1)}%</td>
                <td class="p-4 text-slate-400">${row.logged_at}</td>
            </tr>
        `).join('') : `<tr><td colspan="7" class="p-6 text-center text-slate-500">No attendance records yet.</td></tr>`;

        // Render Guest Visitors Table
        const guestBody = document.getElementById('guest-tbody');
        guestBody.innerHTML = guests.length ? guests.map(g => `
            <tr class="hover:bg-slate-800/40 transition">
                <td class="p-4">
                    <img src="/${g.snapshot_path}" onerror="this.style.display='none'" class="w-12 h-12 rounded-lg object-cover border border-slate-700">
                </td>
                <td class="p-4 font-mono text-amber-300">${g.guest_code}</td>
                <td class="p-4 font-semibold">${g.event_type}</td>
                <td class="p-4 text-slate-300">${g.camera_id}</td>
                <td class="p-4 text-slate-400">${g.logged_at}</td>
            </tr>
        `).join('') : `<tr><td colspan="5" class="p-6 text-center text-slate-500">No guest entries recorded yet.</td></tr>`;

    } catch (err) {
        console.error("Error loading logs:", err);
    }
}

// --- 5. CAMERA MANAGEMENT ---
async function loadCameras() {
    try {
        const res = await fetch('/api/cameras');
        const cams = await res.json();
        const camBody = document.getElementById('cameras-tbody');

        camBody.innerHTML = cams.length ? cams.map(c => `
            <tr class="hover:bg-slate-800/40 transition">
                <td class="p-4 font-semibold text-white">${c.camera_name}</td>
                <td class="p-4"><span class="bg-slate-800 px-2.5 py-1 rounded text-xs">${c.camera_type}</span></td>
                <td class="p-4 font-bold ${c.role === 'IN' ? 'text-emerald-400' : (c.role === 'OUT' ? 'text-amber-400' : 'text-purple-400')}">${c.role}</td>
                <td class="p-4 font-mono text-xs text-slate-400">${c.source_url}</td>
                <td class="p-4 text-xs text-blue-400">${c.live_status}</td>
                <td class="p-4">
                    <button onclick="deleteCamera(${c.id})" class="text-rose-400 hover:text-rose-300 hover:underline text-xs font-medium">Delete</button>
                </td>
            </tr>
        `).join('') : `<tr><td colspan="6" class="p-6 text-center text-slate-500">No cameras configured. Add one above!</td></tr>`;
    } catch (err) {
        console.error("Error loading cameras:", err);
    }
}

async function deleteCamera(id) {
    if (!confirm("Are you sure you want to stop and delete this camera?")) return;
    await fetch('/api/cameras/' + id, { method: 'DELETE' });
    loadCameras();
}

// --- 6. REGISTERED USERS LIST ---
async function loadUsers() {
    try {
        const res = await fetch('/api/users');
        const users = await res.json();
        const userBody = document.getElementById('users-tbody');

        userBody.innerHTML = users.length ? users.map(u => `
            <tr class="hover:bg-slate-800/40 transition">
                <td class="p-4 text-slate-400">#${u.id}</td>
                <td class="p-4 font-mono text-blue-400">${u.employee_code}</td>
                <td class="p-4 font-medium text-white">${u.full_name}</td>
            </tr>
        `).join('') : `<tr><td colspan="3" class="p-6 text-center text-slate-500">No employees registered yet.</td></tr>`;
    } catch (err) {
        console.error("Error loading users:", err);
    }
}

// --- 7. CLEAR REDIS CACHE ---
async function clearRedisCache() {
    const statusEl = document.getElementById('cache-status');
    statusEl.innerText = "Clearing...";
    try {
        const res = await fetch('/api/cache/clear?cache_type=all', { method: 'POST' });
        const data = await res.json();
        statusEl.innerText = 'Cleared ' + data.deleted_keys + ' keys!';
    } catch (err) {
        statusEl.innerText = "Error clearing cache";
    }
    setTimeout(() => { statusEl.innerText = ''; }, 3000);
}

// --- 8. FORM SUBMISSIONS & AUTO-REFRESH INITIALIZATION ---
document.addEventListener("DOMContentLoaded", () => {
    // Camera Add Form
    const camForm = document.getElementById('camForm');
    if (camForm) {
        camForm.onsubmit = async (e) => {
            e.preventDefault();
            const msg = document.getElementById('camMsg');
            msg.className = "ml-3 text-sm text-blue-400";
            msg.innerText = "Starting camera...";

            const formData = new FormData(e.target);
            const res = await fetch('/api/cameras', { method: 'POST', body: formData });
            const data = await res.json();

            if (res.ok) {
                msg.className = "ml-3 text-sm text-emerald-400";
                msg.innerText = "Camera added & started!";
                e.target.reset();
                loadCameras();
            } else {
                msg.className = "ml-3 text-sm text-rose-400";
                msg.innerText = data.detail || "Error adding camera";
            }
        };
    }

    // Employee Registration Form
    const regForm = document.getElementById('regForm');
    if (regForm) {
        regForm.onsubmit = async (e) => {
            e.preventDefault();
            const msg = document.getElementById('regMsg');
            msg.classList.remove('hidden');
            msg.className = "mt-4 p-3 rounded-lg text-sm bg-blue-500/20 text-blue-300";
            msg.innerText = "Validating face clarity & same-person consistency...";

            const formData = new FormData(e.target);
            const res = await fetch('/api/register', { method: 'POST', body: formData });
            const data = await res.json();

            if (res.ok && data.success) {
                msg.className = "mt-4 p-3 rounded-lg text-sm bg-emerald-500/20 text-emerald-300";
                msg.innerText = data.message + ' (User ID: ' + data.user.id + ')';
                e.target.reset();
                document.getElementById('previewContainer').innerHTML = '';
            } else {
                msg.className = "mt-4 p-3 rounded-lg text-sm bg-rose-500/20 text-rose-300";
                msg.innerText = data.detail || data.error;
            }
        };
    }

    // Initial Load & 5-second Auto-Refresh for Logs Tab
    loadLogs();
    setInterval(() => {
        const logsTab = document.getElementById('tab-logs');
        if (logsTab && !logsTab.classList.contains('hidden')) {
            loadLogs();
        }
    }, 5000);
});
