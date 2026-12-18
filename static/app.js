const state = {
  token: localStorage.getItem("silab_token") || "",
  user: null,
  labs: [],
  items: [],
  loans: [],
  activePage: "dashboard",
};

const PAGE_META = {
  dashboard: {
    title: "Dashboard Ringkasan",
    subtitle: "Monitoring peminjaman ruang dan inventaris laboratorium secara real-time.",
  },
  labs: {
    title: "Manajemen Ruang Laboratorium",
    subtitle: "Daftar ruangan praktikum, kapasitas, fasilitas, dan status ketersediaan.",
  },
  items: {
    title: "Inventaris Alat Laboratorium",
    subtitle: "Stok total, unit sedang dipinjam, sisa tersedia, dan kondisi peralatan.",
  },
  loans: {
    title: "Pengajuan & Persetujuan Peminjaman",
    subtitle: "Deteksi bentrok jadwal otomatis, persetujuan admin, dan catatan pengembalian.",
  },
};

function esc(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function showToast(message, type = "success") {
  const container = document.getElementById("toast-container");
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = message;
  container.appendChild(el);
  setTimeout(() => el.remove(), 3800);
}

async function api(path, options = {}) {
  const headers = { "Content-Type": "application/json", ...(options.headers || {}) };
  if (state.token) {
    headers.Authorization = `Bearer ${state.token}`;
  }
  const res = await fetch(path, { ...options, headers });
  const text = await res.text();
  let data = {};
  try {
    data = text ? JSON.parse(text) : {};
  } catch {
    data = {};
  }
  if (!res.ok) {
    throw new Error(data.error || `Permintaan gagal (${res.status})`);
  }
  return data;
}

function statusBadge(status) {
  const map = {
    Tersedia: "badge-ok",
    Baik: "badge-ok",
    Disetujui: "badge-ok",
    Dikembalikan: "badge-info",
    Menunggu: "badge-warn",
    "Rusak Ringan": "badge-warn",
    Pemeliharaan: "badge-danger",
    "Perlu Servis": "badge-danger",
    Ditolak: "badge-danger",
    Dibatalkan: "badge-neutral",
  };
  return `<span class="badge ${map[status] || "badge-neutral"}">${esc(status)}</span>`;
}

function openModal(title, htmlContent) {
  document.getElementById("modal-title").textContent = title;
  document.getElementById("modal-body").innerHTML = htmlContent;
  document.getElementById("modal-backdrop").classList.remove("hidden");
}

function closeModal() {
  document.getElementById("modal-backdrop").classList.add("hidden");
  document.getElementById("modal-body").innerHTML = "";
}

async function bootstrapSession() {
  if (!state.token) {
    showAuthView();
    return;
  }
  try {
    const res = await api("/api/auth/me");
    state.user = res.user;
    await showAppView();
  } catch {
    state.token = "";
    localStorage.removeItem("silab_token");
    showAuthView();
  }
}

function showAuthView() {
  document.getElementById("auth-view").classList.remove("hidden");
  document.getElementById("app-view").classList.add("hidden");
}

async function showAppView() {
  document.getElementById("auth-view").classList.add("hidden");
  document.getElementById("app-view").classList.remove("hidden");

  document.getElementById("user-name").textContent = state.user.name;
  document.getElementById("user-meta").textContent = `${state.user.nim_nip} • ${state.user.prodi}`;
  document.getElementById("user-role-badge").textContent =
    state.user.role === "admin" ? "Admin / Laboran" : "Peminjam";

  document.querySelectorAll(".admin-only").forEach((el) => {
    el.classList.toggle("hidden", state.user.role !== "admin");
  });

  await refreshAllData();
  switchPage(state.activePage);
}

function switchPage(page) {
  state.activePage = page;
  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.page === page);
  });
  document.querySelectorAll(".page-section").forEach((sec) => {
    sec.classList.toggle("hidden", sec.id !== `page-${page}`);
  });
  document.getElementById("page-title").textContent = PAGE_META[page].title;
  document.getElementById("page-subtitle").textContent = PAGE_META[page].subtitle;
}

async function refreshAllData() {
  const [dash, labsRes, itemsRes, loansRes] = await Promise.all([
    api("/api/dashboard"),
    api(`/api/labs?q=${encodeURIComponent(document.getElementById("lab-search").value)}&status=${encodeURIComponent(document.getElementById("lab-status-filter").value)}`),
    api(`/api/items?q=${encodeURIComponent(document.getElementById("item-search").value)}&category=${encodeURIComponent(document.getElementById("item-category-filter").value)}`),
    api(`/api/loans?q=${encodeURIComponent(document.getElementById("loan-search").value)}&status=${encodeURIComponent(document.getElementById("loan-status-filter").value)}`),
  ]);
  state.labs = labsRes.items;
  state.items = itemsRes.items;
  state.loans = loansRes.items;
  renderDashboard(dash);
  renderLabs();
  renderItems();
  renderLoans();
}

function renderDashboard(dash) {
  document.getElementById("kpi-labs").textContent = dash.available_labs;
  document.getElementById("kpi-labs-sub").textContent = `dari ${dash.total_labs} laboratorium`;
  document.getElementById("kpi-items").textContent = dash.total_item_units;
  document.getElementById("kpi-pending").textContent = dash.pending_loans;
  document.getElementById("kpi-approved").textContent = dash.approved_loans;
  document.getElementById("kpi-returned-sub").textContent = `${dash.returned_loans} selesai dikembalikan`;

  const maxUsage = Math.max(1, ...dash.lab_usage.map((x) => x.total_loans));
  document.getElementById("lab-usage-chart").innerHTML = dash.lab_usage
    .map((lab) => {
      const pct = Math.round((lab.total_loans / maxUsage) * 100);
      return `
        <div>
          <div class="chart-row-label">
            <span>${esc(lab.code)} — ${esc(lab.name)}</span>
            <span>${lab.total_loans} peminjaman</span>
          </div>
          <div class="chart-track">
            <div class="chart-fill" style="width: ${pct}%"></div>
          </div>
        </div>
      `;
    })
    .join("");

  const recent = state.loans.slice(0, 5);
  document.getElementById("recent-loans-body").innerHTML = recent.length
    ? recent
        .map(
          (ln) => `
      <tr>
        <td><strong>${esc(ln.loan_code)}</strong></td>
        <td>${esc(ln.user_name)}<span class="small-note">${esc(ln.user_nim)}</span></td>
        <td>${esc(ln.lab_name !== "-" ? ln.lab_name : ln.item_name)}</td>
        <td>${esc(ln.loan_date)}<span class="small-note">${esc(ln.start_time)}–${esc(ln.end_time)}</span></td>
        <td>${statusBadge(ln.status)}</td>
      </tr>`
        )
        .join("")
    : `<tr><td colspan="5">Belum ada data peminjaman.</td></tr>`;
}

function renderLabs() {
  const isAdmin = state.user.role === "admin";
  document.getElementById("labs-body").innerHTML = state.labs.length
    ? state.labs
        .map(
          (lab) => `
      <tr>
        <td><strong>${esc(lab.code)}</strong></td>
        <td>${esc(lab.name)}</td>
        <td>${esc(lab.location)}</td>
        <td>${lab.capacity} org</td>
        <td>${esc(lab.facilities)}</td>
        <td>${statusBadge(lab.status)}</td>
        <td>
          <div class="action-group">
            ${
              lab.status === "Tersedia"
                ? `<button class="btn btn-outline btn-sm" onclick="openLoanModal(${lab.id}, null)">Pinjam</button>`
                : ""
            }
            ${
              isAdmin
                ? `<button class="btn btn-outline btn-sm" onclick="openLabModal(${lab.id})">Edit</button>
                   <button class="btn btn-danger btn-sm" onclick="removeLab(${lab.id})">Hapus</button>`
                : ""
            }
          </div>
        </td>
      </tr>`
        )
        .join("")
    : `<tr><td colspan="7">Tidak ada laboratorium sesuai filter.</td></tr>`;
}

function renderItems() {
  const isAdmin = state.user.role === "admin";
  document.getElementById("items-body").innerHTML = state.items.length
    ? state.items
        .map(
          (item) => `
      <tr>
        <td><strong>${esc(item.code)}</strong></td>
        <td>${esc(item.name)}</td>
        <td>${esc(item.category)}</td>
        <td>${esc(item.lab_name)}</td>
        <td><strong>${item.available_stock}</strong> / ${item.total_stock} unit</td>
        <td>${statusBadge(item.condition)}</td>
        <td>
          <div class="action-group">
            ${
              item.condition !== "Perlu Servis" && item.available_stock > 0
                ? `<button class="btn btn-outline btn-sm" onclick="openLoanModal(null, ${item.id})">Pinjam</button>`
                : ""
            }
            ${
              isAdmin
                ? `<button class="btn btn-outline btn-sm" onclick="openItemModal(${item.id})">Edit</button>
                   <button class="btn btn-danger btn-sm" onclick="removeItem(${item.id})">Hapus</button>`
                : ""
            }
          </div>
        </td>
      </tr>`
        )
        .join("")
    : `<tr><td colspan="7">Tidak ada peralatan sesuai filter.</td></tr>`;
}

function renderLoans() {
  const isAdmin = state.user.role === "admin";
  document.getElementById("loans-body").innerHTML = state.loans.length
    ? state.loans
        .map((ln) => {
          const targetParts = [];
          if (ln.lab_name !== "-") targetParts.push(`Ruang: ${esc(ln.lab_name)}`);
          if (ln.item_name !== "-") targetParts.push(`Alat: ${esc(ln.item_name)} (${ln.item_qty} unit)`);
          const notes = [];
          if (ln.admin_note) notes.push(`Catatan: ${esc(ln.admin_note)}`);
          if (ln.return_condition) notes.push(`Kembali: ${esc(ln.return_condition)}`);

          let actions = "";
          if (isAdmin && ln.status === "Menunggu") {
            actions += `
              <button class="btn btn-success btn-sm" onclick="processLoan(${ln.id}, 'approve')">Setujui</button>
              <button class="btn btn-danger btn-sm" onclick="openLoanActionModal(${ln.id}, 'reject')">Tolak</button>
            `;
          } else if (isAdmin && ln.status === "Disetujui") {
            actions += `<button class="btn btn-primary btn-sm" onclick="openLoanActionModal(${ln.id}, 'return')">Tandai Kembali</button>`;
          } else if (ln.status === "Menunggu") {
            actions += `<button class="btn btn-outline btn-sm" onclick="processLoan(${ln.id}, 'cancel')">Batalkan</button>`;
          } else {
            actions = `<span class="small-note">Selesai diproses</span>`;
          }

          return `
            <tr>
              <td><strong>${esc(ln.loan_code)}</strong></td>
              <td>${esc(ln.user_name)}<span class="small-note">${esc(ln.user_nim)} • ${esc(ln.user_prodi)}</span></td>
              <td>${targetParts.join("<br>")}</td>
              <td>${esc(ln.loan_date)}<span class="small-note">${esc(ln.start_time)}–${esc(ln.end_time)}</span></td>
              <td>${esc(ln.purpose)}${notes.length ? `<span class="small-note">${notes.join(" | ")}</span>` : ""}</td>
              <td>${statusBadge(ln.status)}</td>
              <td><div class="action-group">${actions}</div></td>
            </tr>
          `;
        })
        .join("")
    : `<tr><td colspan="7">Belum ada data peminjaman yang cocok.</td></tr>`;
}

function openLoanModal(preLabId = null, preItemId = null) {
  const today = new Date().toISOString().slice(0, 10);
  const labOpts = state.labs
    .map(
      (l) =>
        `<option value="${l.id}" ${l.id === preLabId ? "selected" : ""}>${esc(l.code)} — ${esc(l.name)} (${esc(l.status)})</option>`
    )
    .join("");
  const itemOpts = state.items
    .map(
      (i) =>
        `<option value="${i.id}" ${i.id === preItemId ? "selected" : ""}>${esc(i.code)} — ${esc(i.name)} (Tersedia: ${i.available_stock})</option>`
    )
    .join("");

  openModal(
    "Ajukan Peminjaman Ruang / Alat",
    `
    <form id="loan-form">
      <div class="form-group">
        <label for="loan-lab">Ruang Laboratorium (Opsional jika pinjam alat saja)</label>
        <select id="loan-lab">
          <option value="">-- Tidak meminjam ruang --</option>
          ${labOpts}
        </select>
      </div>
      <div class="form-grid-2">
        <div class="form-group">
          <label for="loan-item">Alat Laboratorium (Opsional)</label>
          <select id="loan-item">
            <option value="">-- Tidak meminjam alat --</option>
            ${itemOpts}
          </select>
        </div>
        <div class="form-group">
          <label for="loan-qty">Jumlah Unit Alat</label>
          <input id="loan-qty" type="number" min="0" value="${preItemId ? 1 : 0}" />
        </div>
      </div>
      <div class="form-grid-2">
        <div class="form-group">
          <label for="loan-date">Tanggal Peminjaman</label>
          <input id="loan-date" type="date" required value="${today}" />
        </div>
        <div class="form-grid-2">
          <div class="form-group">
            <label for="loan-start">Jam Mulai</label>
            <input id="loan-start" type="time" required value="09:00" />
          </div>
          <div class="form-group">
            <label for="loan-end">Jam Selesai</label>
            <input id="loan-end" type="time" required value="11:00" />
          </div>
        </div>
      </div>
      <div class="form-group">
        <label for="loan-purpose">Keperluan / Kegiatan</label>
        <textarea id="loan-purpose" rows="3" required placeholder="Contoh: Praktikum Workshop Perangkat Lunak / Pengujian Tugas Akhir"></textarea>
      </div>
      <div class="modal-actions">
        <button type="button" class="btn btn-outline" onclick="closeModal()">Batal</button>
        <button type="submit" class="btn btn-primary">Kirim Pengajuan</button>
      </div>
    </form>
  `
  );

  document.getElementById("loan-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("/api/loans", {
        method: "POST",
        body: JSON.stringify({
          lab_id: document.getElementById("loan-lab").value || null,
          item_id: document.getElementById("loan-item").value || null,
          item_qty: Number(document.getElementById("loan-qty").value || 0),
          loan_date: document.getElementById("loan-date").value,
          start_time: document.getElementById("loan-start").value,
          end_time: document.getElementById("loan-end").value,
          purpose: document.getElementById("loan-purpose").value,
        }),
      });
      closeModal();
      showToast("Pengajuan peminjaman berhasil dikirim!");
      await refreshAllData();
      switchPage("loans");
    } catch (err) {
      showToast(err.message, "error");
    }
  });
}

function openLabModal(labId = null) {
  const lab = state.labs.find((l) => l.id === labId) || {
    code: "",
    name: "",
    location: "",
    capacity: 30,
    facilities: "",
    status: "Tersedia",
  };
  openModal(
    labId ? "Edit Ruang Laboratorium" : "Tambah Ruang Laboratorium",
    `
    <form id="lab-form">
      <div class="form-grid-2">
        <div class="form-group">
          <label>Kode Lab</label>
          <input id="lab-code" required value="${esc(lab.code)}" placeholder="LAB-IOT" />
        </div>
        <div class="form-group">
          <label>Kapasitas (Orang)</label>
          <input id="lab-capacity" type="number" min="1" required value="${lab.capacity}" />
        </div>
      </div>
      <div class="form-group">
        <label>Nama Laboratorium</label>
        <input id="lab-name" required value="${esc(lab.name)}" placeholder="Laboratorium ..." />
      </div>
      <div class="form-grid-2">
        <div class="form-group">
          <label>Lokasi Gedung</label>
          <input id="lab-location" required value="${esc(lab.location)}" placeholder="Gedung Teknik Lt. 2" />
        </div>
        <div class="form-group">
          <label>Status</label>
          <select id="lab-status">
            <option value="Tersedia" ${lab.status === "Tersedia" ? "selected" : ""}>Tersedia</option>
            <option value="Pemeliharaan" ${lab.status === "Pemeliharaan" ? "selected" : ""}>Pemeliharaan</option>
          </select>
        </div>
      </div>
      <div class="form-group">
        <label>Fasilitas Utama</label>
        <textarea id="lab-facilities" rows="2">${esc(lab.facilities)}</textarea>
      </div>
      <div class="modal-actions">
        <button type="button" class="btn btn-outline" onclick="closeModal()">Batal</button>
        <button type="submit" class="btn btn-primary">Simpan</button>
      </div>
    </form>
  `
  );

  document.getElementById("lab-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api(labId ? `/api/labs/${labId}` : "/api/labs", {
        method: labId ? "PUT" : "POST",
        body: JSON.stringify({
          code: document.getElementById("lab-code").value,
          name: document.getElementById("lab-name").value,
          location: document.getElementById("lab-location").value,
          capacity: Number(document.getElementById("lab-capacity").value),
          facilities: document.getElementById("lab-facilities").value,
          status: document.getElementById("lab-status").value,
        }),
      });
      closeModal();
      showToast("Data laboratorium berhasil disimpan.");
      await refreshAllData();
    } catch (err) {
      showToast(err.message, "error");
    }
  });
}

function openItemModal(itemId = null) {
  const item = state.items.find((i) => i.id === itemId) || {
    code: "",
    name: "",
    category: "Presentasi",
    lab_id: "",
    total_stock: 1,
    condition: "Baik",
  };
  const labOpts = state.labs
    .map((l) => `<option value="${l.id}" ${l.id === item.lab_id ? "selected" : ""}>${esc(l.name)}</option>`)
    .join("");
  openModal(
    itemId ? "Edit Inventaris Alat" : "Tambah Inventaris Alat",
    `
    <form id="item-form">
      <div class="form-grid-2">
        <div class="form-group">
          <label>Kode Alat</label>
          <input id="item-code" required value="${esc(item.code)}" placeholder="ALT-007" />
        </div>
        <div class="form-group">
          <label>Total Stok</label>
          <input id="item-stock" type="number" min="0" required value="${item.total_stock}" />
        </div>
      </div>
      <div class="form-group">
        <label>Nama Alat</label>
        <input id="item-name" required value="${esc(item.name)}" placeholder="Oscilloscope Digital" />
      </div>
      <div class="form-grid-2">
        <div class="form-group">
          <label>Kategori</label>
          <input id="item-category" required value="${esc(item.category)}" />
        </div>
        <div class="form-group">
          <label>Kondisi</label>
          <select id="item-condition">
            <option value="Baik" ${item.condition === "Baik" ? "selected" : ""}>Baik</option>
            <option value="Rusak Ringan" ${item.condition === "Rusak Ringan" ? "selected" : ""}>Rusak Ringan</option>
            <option value="Perlu Servis" ${item.condition === "Perlu Servis" ? "selected" : ""}>Perlu Servis</option>
          </select>
        </div>
      </div>
      <div class="form-group">
        <label>Penempatan Lab</label>
        <select id="item-lab">
          <option value="">-- Gudang Terpusat --</option>
          ${labOpts}
        </select>
      </div>
      <div class="modal-actions">
        <button type="button" class="btn btn-outline" onclick="closeModal()">Batal</button>
        <button type="submit" class="btn btn-primary">Simpan</button>
      </div>
    </form>
  `
  );

  document.getElementById("item-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api(itemId ? `/api/items/${itemId}` : "/api/items", {
        method: itemId ? "PUT" : "POST",
        body: JSON.stringify({
          code: document.getElementById("item-code").value,
          name: document.getElementById("item-name").value,
          category: document.getElementById("item-category").value,
          total_stock: Number(document.getElementById("item-stock").value),
          condition: document.getElementById("item-condition").value,
          lab_id: document.getElementById("item-lab").value || null,
        }),
      });
      closeModal();
      showToast("Data inventaris alat berhasil disimpan.");
      await refreshAllData();
    } catch (err) {
      showToast(err.message, "error");
    }
  });
}

function openLoanActionModal(loanId, action) {
  const isReject = action === "reject";
  openModal(
    isReject ? "Tolak Pengajuan Peminjaman" : "Konfirmasi Pengembalian",
    `
    <form id="loan-action-form">
      <div class="form-group">
        <label>${isReject ? "Alasan Penolakan (Wajib)" : "Catatan Kondisi Pengembalian"}</label>
        <textarea id="action-note" rows="3" required placeholder="${
          isReject ? "Contoh: Jadwal berbenturan dengan ujian praktikum." : "Contoh: Semua unit lengkap dan kondisi baik."
        }"></textarea>
      </div>
      <div class="modal-actions">
        <button type="button" class="btn btn-outline" onclick="closeModal()">Batal</button>
        <button type="submit" class="btn ${isReject ? "btn-danger" : "btn-primary"}">Konfirmasi</button>
      </div>
    </form>
  `
  );

  document.getElementById("loan-action-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const note = document.getElementById("action-note").value;
    const payload = isReject ? { admin_note: note } : { return_condition: note };
    await processLoan(loanId, action, payload);
    closeModal();
  });
}

async function processLoan(loanId, action, payload = {}) {
  try {
    await api(`/api/loans/${loanId}/${action}`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
    showToast("Status peminjaman berhasil diperbarui.");
    await refreshAllData();
  } catch (err) {
    showToast(err.message, "error");
  }
}

async function removeLab(id) {
  try {
    await api(`/api/labs/${id}`, { method: "DELETE" });
    showToast("Laboratorium berhasil dihapus.");
    await refreshAllData();
  } catch (err) {
    showToast(err.message, "error");
  }
}

async function removeItem(id) {
  try {
    await api(`/api/items/${id}`, { method: "DELETE" });
    showToast("Alat berhasil dihapus.");
    await refreshAllData();
  } catch (err) {
    showToast(err.message, "error");
  }
}

document.addEventListener("DOMContentLoaded", () => {
  document.getElementById("tab-login").addEventListener("click", () => {
    document.getElementById("tab-login").classList.add("active");
    document.getElementById("tab-register").classList.remove("active");
    document.getElementById("login-form").classList.remove("hidden");
    document.getElementById("register-form").classList.add("hidden");
  });

  document.getElementById("tab-register").addEventListener("click", () => {
    document.getElementById("tab-register").classList.add("active");
    document.getElementById("tab-login").classList.remove("active");
    document.getElementById("register-form").classList.remove("hidden");
    document.getElementById("login-form").classList.add("hidden");
  });

  document.getElementById("fill-admin").addEventListener("click", () => {
    document.getElementById("login-email").value = "admin@kampus.ac.id";
    document.getElementById("login-password").value = "admin123";
  });

  document.getElementById("fill-mhs").addEventListener("click", () => {
    document.getElementById("login-email").value = "budi@mhs.kampus.ac.id";
    document.getElementById("login-password").value = "mhs123";
  });

  document.getElementById("login-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const res = await api("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({
          email: document.getElementById("login-email").value,
          password: document.getElementById("login-password").value,
        }),
      });
      state.token = res.token;
      state.user = res.user;
      localStorage.setItem("silab_token", res.token);
      showToast(`Selamat datang, ${res.user.name}!`);
      await showAppView();
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  document.getElementById("register-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("/api/auth/register", {
        method: "POST",
        body: JSON.stringify({
          nim_nip: document.getElementById("reg-nim").value,
          prodi: document.getElementById("reg-prodi").value,
          name: document.getElementById("reg-name").value,
          email: document.getElementById("reg-email").value,
          password: document.getElementById("reg-password").value,
        }),
      });
      showToast("Akun berhasil dibuat! Silakan masuk.");
      document.getElementById("tab-login").click();
      document.getElementById("login-email").value = document.getElementById("reg-email").value;
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  document.getElementById("btn-logout").addEventListener("click", async () => {
    try {
      await api("/api/auth/logout", { method: "POST" });
    } catch {
      // Ignore network errors on logout
    }
    state.token = "";
    state.user = null;
    localStorage.removeItem("silab_token");
    showAuthView();
  });

  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => switchPage(btn.dataset.page));
  });

  document.getElementById("btn-open-loan").addEventListener("click", () => openLoanModal());
  document.getElementById("btn-add-lab").addEventListener("click", () => openLabModal());
  document.getElementById("btn-add-item").addEventListener("click", () => openItemModal());
  document.getElementById("modal-close").addEventListener("click", closeModal);

  document.getElementById("btn-export-csv").addEventListener("click", () => {
    window.open(`/api/loans/export.csv?token=${encodeURIComponent(state.token)}`, "_blank");
  });

  ["lab-search", "lab-status-filter", "item-search", "item-category-filter", "loan-search", "loan-status-filter"].forEach(
    (id) => {
      document.getElementById(id).addEventListener("input", () => refreshAllData());
      document.getElementById(id).addEventListener("change", () => refreshAllData());
    }
  );

  bootstrapSession();
});
