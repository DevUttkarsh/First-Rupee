document.addEventListener("DOMContentLoaded", () => {
  // Mobile navigation toggle
  const navToggle = document.getElementById("navToggle");
  const navLinks = document.getElementById("navLinks");
  if (navToggle && navLinks) {
    navToggle.addEventListener("click", () => {
      navLinks.classList.toggle("open");
    });
  }

  // Show/hide password toggles
  document.querySelectorAll(".toggle-pw").forEach((btn) => {
    btn.addEventListener("click", () => {
      const targetId = btn.getAttribute("data-target");
      const input = document.getElementById(targetId);
      if (!input) return;
      if (input.type === "password") {
        input.type = "text";
        btn.textContent = "Hide";
      } else {
        input.type = "password";
        btn.textContent = "Show";
      }
    });
  });

  // Cascading location dropdowns (State -> District -> Block/City -> Municipality/Panchayat)
  const stateSelect = document.getElementById("state_id");
  const districtSelect = document.getElementById("district_id");
  const blockSelect = document.getElementById("block_city_id");
  const localSelect = document.getElementById("local_body_id");

  async function loadChildren(parentId, targetSelect, placeholder) {
    if (!targetSelect) return;
    targetSelect.innerHTML = `<option value="">${placeholder}</option>`;
    if (!parentId) return;
    try {
      const res = await fetch(`/api/locations?parent_id=${encodeURIComponent(parentId)}`);
      const items = await res.json();
      items.forEach((item) => {
        const opt = document.createElement("option");
        opt.value = item.id;
        opt.textContent = item.name;
        targetSelect.appendChild(opt);
      });
    } catch (err) {
      console.error("Failed to load locations:", err);
    }
  }

  if (stateSelect && districtSelect && stateSelect.dataset.cascade === "true") {
    stateSelect.addEventListener("change", () => {
      loadChildren(stateSelect.value, districtSelect, "-- Select District --");
      if (blockSelect) blockSelect.innerHTML = `<option value="">-- Select Block / City --</option>`;
      if (localSelect) localSelect.innerHTML = `<option value="">-- Select Municipality / Panchayat --</option>`;
    });
  }
  if (districtSelect && blockSelect && districtSelect.dataset.cascade === "true") {
    districtSelect.addEventListener("change", () => {
      loadChildren(districtSelect.value, blockSelect, "-- Select Block / City --");
      if (localSelect) localSelect.innerHTML = `<option value="">-- Select Municipality / Panchayat --</option>`;
    });
  }
  if (blockSelect && localSelect && blockSelect.dataset.cascade === "true") {
    blockSelect.addEventListener("change", () => {
      loadChildren(blockSelect.value, localSelect, "-- Select Municipality / Panchayat --");
    });
  }
});
