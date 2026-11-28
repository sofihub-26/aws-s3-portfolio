(function () {
  "use strict";

  var menuButton = document.getElementById("menuToggle");
  var sidebar = document.getElementById("sidebar");
  if (menuButton && sidebar) {
    menuButton.addEventListener("click", function () {
      var isOpen = sidebar.classList.toggle("open");
      menuButton.setAttribute("aria-expanded", String(isOpen));
    });
    document.addEventListener("click", function (event) {
      if (window.innerWidth <= 760 && sidebar.classList.contains("open") &&
          !sidebar.contains(event.target) && !menuButton.contains(event.target)) {
        sidebar.classList.remove("open");
        menuButton.setAttribute("aria-expanded", "false");
      }
    });
  }

  document.querySelectorAll(".flash-close").forEach(function (button) {
    button.addEventListener("click", function () {
      button.closest(".flash").remove();
    });
  });

  document.querySelectorAll("form[data-confirm]").forEach(function (form) {
    form.addEventListener("submit", function (event) {
      if (!window.confirm(form.getAttribute("data-confirm"))) {
        event.preventDefault();
      }
    });
  });

  var toastRegion = document.getElementById("toastRegion");
  function showToast(message) {
    if (!toastRegion) return;
    var toast = document.createElement("div");
    toast.className = "toast";
    toast.textContent = message;
    toastRegion.appendChild(toast);
    window.setTimeout(function () { toast.remove(); }, 4200);
  }

  var uploadForm = document.getElementById("uploadForm");
  if (uploadForm && window.XMLHttpRequest) {
    uploadForm.addEventListener("submit", function (event) {
      var input = document.getElementById("filesInput");
      if (!input || !input.files || input.files.length === 0) return;
      event.preventDefault();
      var progress = document.getElementById("uploadProgress");
      var progressBar = document.getElementById("progressBar");
      var progressPercent = document.getElementById("progressPercent");
      var progressLabel = document.getElementById("progressLabel");
      var uploadButton = document.getElementById("uploadButton");
      var token = document.querySelector('meta[name="csrf-token"]');
      var xhr = new XMLHttpRequest();
      xhr.open("POST", uploadForm.action, true);
      xhr.setRequestHeader("X-Requested-With", "XMLHttpRequest");
      if (token) xhr.setRequestHeader("X-CSRFToken", token.content);
      progress.hidden = false;
      uploadButton.disabled = true;
      uploadButton.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i>Uploading…';
      xhr.upload.addEventListener("progress", function (progressEvent) {
        if (!progressEvent.lengthComputable) return;
        var percent = Math.round(progressEvent.loaded * 100 / progressEvent.total);
        progressBar.value = percent;
        progressPercent.textContent = percent + "%";
      });
      xhr.addEventListener("load", function () {
        var result;
        try {
          result = JSON.parse(xhr.responseText);
        } catch (_error) {
          result = { ok: false, message: "The server returned an unexpected response. Check the page and server log." };
        }
        if (xhr.status >= 200 && xhr.status < 300 && result.ok) {
          progressBar.value = 100;
          progressPercent.textContent = "100%";
          progressLabel.textContent = "Upload complete";
          showToast(result.message);
          window.setTimeout(function () { window.location.reload(); }, 700);
        } else {
          progressLabel.textContent = "Upload failed";
          showToast(result.message || "Upload failed. Check AWS permissions and try again.");
          uploadButton.disabled = false;
          uploadButton.innerHTML = '<i class="fa-solid fa-cloud-arrow-up"></i>Upload to S3';
        }
      });
      xhr.addEventListener("error", function () {
        progressLabel.textContent = "Upload failed";
        showToast("Network error while uploading. Check the connection and try again.");
        uploadButton.disabled = false;
        uploadButton.innerHTML = '<i class="fa-solid fa-cloud-arrow-up"></i>Upload to S3';
      });
      xhr.send(new FormData(uploadForm));
    });
  }

  if (window.dashboardCharts && window.Chart) {
    Chart.defaults.color = "#92a3bb";
    Chart.defaults.font.family = '"DM Sans", "Segoe UI", sans-serif';
    var colors = ["#5794ff", "#51d1e8", "#a68cff", "#38d49a", "#ffc96a", "#ff8e9b", "#6db9ff", "#d48bff", "#71dbbd", "#f0a563"];
    var objectCanvas = document.getElementById("objectChart");
    if (objectCanvas) {
      new Chart(objectCanvas, {
        type: "bar",
        data: {
          labels: window.dashboardCharts.objects.map(function (item) { return item.name; }),
          datasets: [{
            label: "Bytes",
            data: window.dashboardCharts.objects.map(function (item) { return item.size; }),
            backgroundColor: "#5794ffbb",
            borderColor: "#5794ff",
            borderWidth: 1,
            borderRadius: 5
          }]
        },
        options: {
          indexAxis: "y",
          maintainAspectRatio: false,
          plugins: { legend: { display: false }, tooltip: { callbacks: { label: function (context) { return context.raw.toLocaleString() + " bytes"; } } } },
          scales: {
            x: { beginAtZero: true, grid: { color: "#ffffff0b" }, ticks: { callback: function (value) { return Number(value).toLocaleString(); } } },
            y: { grid: { display: false }, ticks: { color: "#a6b5ca" } }
          }
        }
      });
    }
    [["typesChart", window.dashboardCharts.fileTypes, "Objects"], ["classesChart", window.dashboardCharts.storageClasses, "Objects"]].forEach(function (config) {
      var canvas = document.getElementById(config[0]);
      var labels = Object.keys(config[1] || {});
      if (!canvas || !labels.length) return;
      new Chart(canvas, {
        type: "doughnut",
        data: { labels: labels, datasets: [{ data: labels.map(function (label) { return config[1][label]; }), backgroundColor: colors, borderColor: "#111a2d", borderWidth: 3, hoverOffset: 5 }] },
        options: {
          maintainAspectRatio: false,
          cutout: "66%",
          plugins: { legend: { position: "right", labels: { boxWidth: 9, boxHeight: 9, padding: 12, usePointStyle: true, pointStyle: "circle" } } }
        }
      });
    });
  }
})();
