document.addEventListener("DOMContentLoaded", () => {
  const form = document.getElementById("submissionForm");
  if (!form) return;

  const fileInput = document.getElementById("supporting_documents");
  const fileListEl = document.getElementById("selectedFilesList");
  const reviewBtn = document.getElementById("reviewBeforeSubmitBtn");
  const reviewModal = document.getElementById("reviewModal");
  const reviewContent = document.getElementById("reviewSummaryContent");
  const closeModalBtn = document.getElementById("closeReviewModal");
  const confirmSubmitBtn = document.getElementById("confirmModalSubmit");
  const progressWrap = document.getElementById("uploadProgressWrap");
  const progressBar = document.getElementById("uploadProgressBar");

  // Display selected filenames and sizes
  if (fileInput && fileListEl) {
    fileInput.addEventListener("change", () => {
      fileListEl.innerHTML = "";
      if (!fileInput.files.length) return;
      Array.from(fileInput.files).forEach((file) => {
        const li = document.createElement("li");
        const kb = (file.size / 1024).toFixed(1);
        li.textContent = `${file.name} (${kb} KB)`;
        fileListEl.appendChild(li);
      });
    });
  }

  // Review before submit modal
  if (reviewBtn && reviewModal && reviewContent) {
    reviewBtn.addEventListener("click", () => {
      if (!form.checkValidity()) {
        form.reportValidity();
        return;
      }
      const getVal = (id) => {
        const el = document.getElementById(id);
        if (!el) return "—";
        if (el.tagName === "SELECT") {
          return el.options[el.selectedIndex]?.text || "—";
        }
        return el.value || "—";
      };

      const files = fileInput && fileInput.files.length
        ? Array.from(fileInput.files).map((f) => f.name).join(", ")
        : "Existing / None newly selected";

      reviewContent.innerHTML = `
        <table class="review-table">
          <tr><th>Project ID</th><td>${getVal("project_code")}</td></tr>
          <tr><th>Project Name</th><td>${getVal("project_name")}</td></tr>
          <tr><th>Department</th><td>${getVal("department_id")}</td></tr>
          <tr><th>Scheme</th><td>${getVal("scheme_id")}</td></tr>
          <tr><th>Location</th><td>${getVal("state_id")} / ${getVal("district_id")}</td></tr>
          <tr><th>Status</th><td>${getVal("project_status")}</td></tr>
          <tr><th>Timeline</th><td>${getVal("start_date")} to ${getVal("expected_completion_date")}</td></tr>
          <tr><th>Financial Year / Period</th><td>${getVal("financial_year")} (${getVal("reporting_period")})</td></tr>
          <tr><th>Allocated (₹)</th><td>${getVal("allocated_amount")}</td></tr>
          <tr><th>Sanctioned (₹)</th><td>${getVal("sanctioned_amount")}</td></tr>
          <tr><th>Released (₹)</th><td>${getVal("released_amount")}</td></tr>
          <tr><th>Expenditure (₹)</th><td>${getVal("expenditure_amount")}</td></tr>
          <tr><th>Source Reference</th><td>${getVal("source_reference")}</td></tr>
          <tr><th>Supporting Documents</th><td>${files}</td></tr>
        </table>
      `;
      reviewModal.classList.add("open");
    });
  }

  if (closeModalBtn && reviewModal) {
    closeModalBtn.addEventListener("click", () => reviewModal.classList.remove("open"));
  }

  if (confirmSubmitBtn) {
    confirmSubmitBtn.addEventListener("click", () => {
      reviewModal.classList.remove("open");
      const actionInput = document.getElementById("submissionActionInput");
      if (actionInput) actionInput.value = "submit";
      if (progressWrap && progressBar) {
        progressWrap.style.display = "block";
        progressBar.style.width = "65%";
      }
      form.submit();
    });
  }
});
